import http.server
import imaplib
import json
import threading
import unittest
from unittest import mock

from accounts.services import SERVICES, base, gmail, meta
from tests.helpers import fake


def response(code: int, body: object = None) -> base.Response:
    return base.Response(code, json.dumps(body if body is not None else {}).encode())


class SimpleKey(unittest.TestCase):
    """Services checked with an HTTP call: 2xx the key works, 401 refused, the rest concludes nothing."""

    CASES = {
        "zernio": ({}, "api_key", "zernio.com"),
        "elevenlabs": ({}, "api_key", "api.elevenlabs.io"),
        "fal": ({}, "api_key", "api.fal.ai"),
        "anthropic": ({}, "api_key", "api.anthropic.com"),
        "raindrop": ({}, "token", "api.raindrop.io"),
        "bluesky": ({"handle": "test.invalid"}, "app_password", "bsky.social"),
    }

    def test_ok_refused_error(self) -> None:
        for name, (fields, secret, host) in self.CASES.items():
            value = fake()
            for code, expected in ((200, base.OK), (401, base.REFUSED), (500, base.ERROR), (429, base.ERROR)):
                with self.subTest(service=name, code=code), mock.patch.object(base, "call", return_value=response(code)) as call:
                    result = SERVICES[name].check(fields, {secret: value})
                    self.assertEqual(result.state, expected)
                    self.assertNotIn(value, result.detail)
                    self.assertIn(f"https://{host}/", call.call_args.args[0])
                    self.assertIn(value, json.dumps([list(call.call_args.args), call.call_args.kwargs]))  # the key is really sent

    def test_zernio_says_which_networks_are_connected(self) -> None:
        listed = {"accounts": [{"platform": "tiktok"}, {"platform": "instagram"}, {"platform": "tiktok"}]}
        with mock.patch.object(base, "call", return_value=response(200, listed)):
            self.assertEqual(SERVICES["zernio"].check({}, {"api_key": fake()}).can, ("instagram", "tiktok"))

    def test_elevenlabs_restricted_key(self) -> None:
        with mock.patch.object(base, "call", return_value=response(401, {"detail": {"status": "missing_permissions"}})):
            self.assertEqual(SERVICES["elevenlabs"].check({}, {"api_key": fake()}).state, base.OK)
        with mock.patch.object(base, "call", return_value=response(401, {"detail": {"status": "invalid_api_key"}})):
            self.assertEqual(SERVICES["elevenlabs"].check({}, {"api_key": fake()}).state, base.REFUSED)

    def test_slack(self) -> None:
        address = "https://hooks.slack.com/" + "services/" + fake(20)
        for code, expected in ((400, base.OK), (403, base.REFUSED), (404, base.REFUSED), (500, base.ERROR)):
            with self.subTest(code=code), mock.patch.object(base, "call", return_value=response(code)) as call:
                self.assertEqual(SERVICES["slack"].check({}, {"webhook_url": address}).state, expected)
                self.assertEqual(call.call_args.kwargs["body"], {})  # a body without text: no message is sent

    def test_slack_calls_no_other_address(self) -> None:
        with mock.patch.object(base, "call") as call:
            self.assertEqual(SERVICES["slack"].check({}, {"webhook_url": "https://elsewhere.invalid/x"}).state, base.REFUSED)
        call.assert_not_called()

    def test_google_is_declared_without_a_check(self) -> None:
        self.assertIsNone(SERVICES["google"].check)
        self.assertEqual(SERVICES["google"].env, {})

    def test_no_variable_is_shared_by_two_services(self) -> None:
        variables = [v for service in SERVICES.values() for v in service.env]
        self.assertEqual(len(variables), len(set(variables)))


class Meta(unittest.TestCase):
    """The token is inspected with the app token, then the Instagram accounts are read. Nothing is published."""

    APP = "1234567890"
    PUBLISH = ["instagram_basic", "instagram_content_publish"]

    def setUp(self) -> None:
        self.secrets = {"app_secret": fake(32), "token": "EAA" + fake(60)}
        self.fields = {"app_id": self.APP, "instagram": "test.invalid", "permissions": list(self.PUBLISH)}
        self.calls: list[tuple[str, dict]] = []

    def run_check(self, inspection: base.Response | None = None, accounts: base.Response | None = None, **data) -> base.Result:
        """`data`: what the inspection answers, on top of a valid token that can publish."""
        seen = {"app_id": self.APP, "is_valid": True, "expires_at": 0, "data_access_expires_at": 0,
              "scopes": [*self.PUBLISH, "public_profile"], **data}

        def fake_call(url, headers=None, body=None):
            self.calls.append((url, headers))
            self.assertTrue(url.startswith("https://graph.facebook.com/"), url)
            self.assertIsNone(body)  # reads only
            if "/debug_token?" in url:
                return inspection or response(200, {"data": seen})
            return accounts or response(200, {"data": [{"id": "1", "username": "test.invalid"}]})

        with mock.patch.object(base, "call", fake_call):
            result = meta.check(self.fields, self.secrets)
        for value in self.secrets.values():
            self.assertNotIn(value, result.detail)
        return result

    def test_ok_with_the_app_token(self) -> None:
        result = self.run_check()
        self.assertEqual((result.state, result.can, result.expires, result.detail), (base.OK, ("publish",), "never", ""))
        (inspection, headers), (listed, listed_headers) = self.calls
        self.assertIn(f"input_token={self.secrets['token']}", inspection)
        self.assertEqual(headers, {"Authorization": f"Bearer {self.APP}|{self.secrets['app_secret']}"})
        self.assertIn("me/assigned_instagram_accounts", listed)
        self.assertEqual(listed_headers, {"Authorization": f"Bearer {self.secrets['token']}"})

    def test_statistics_expiry_and_extra_permissions(self) -> None:
        result = self.run_check(scopes=[*self.PUBLISH, "instagram_manage_insights", "ads_read", "public_profile"],
                                expires_at=1900000000, data_access_expires_at=1800000000)
        self.assertEqual((result.state, result.can), (base.OK, ("publish", "statistics")))
        self.assertEqual(result.expires, "2027-01-15")  # the nearest of the two dates
        self.assertEqual(result.detail, "also granted: ads_read, instagram_manage_insights")

    def test_without_declared_permissions_nothing_is_extra(self) -> None:
        del self.fields["permissions"]
        result = self.run_check(scopes=["ads_read"])
        self.assertEqual((result.state, result.can, result.detail), (base.OK, (), "no Instagram permission"))

    def test_a_declared_permission_that_is_absent_is_a_refusal(self) -> None:
        self.fields["permissions"].append("instagram_manage_insights")
        result = self.run_check()
        self.assertEqual(result.state, base.REFUSED)
        self.assertIn("the token lacks: instagram_manage_insights", result.detail)
        self.assertEqual(len(self.calls), 1)

    def test_refused_token(self) -> None:
        for error, expected in (({"code": 190}, "not valid"), ({"code": 190, "subcode": 463}, "expired")):
            self.calls.clear()
            result = self.run_check(response(200, {"data": {"is_valid": False, "scopes": [], "error": error}}))
            self.assertEqual((result.state, result.detail), (base.REFUSED, f"token refused: {expected}"))
            self.assertEqual(len(self.calls), 1)  # a refused token is not sent any further

    def test_refused_app_secret_and_another_app(self) -> None:
        result = self.run_check(response(401, {"error": {"type": "OAuthException", "code": 190}}))
        self.assertEqual((result.state, result.detail), (base.REFUSED, "app_id or app_secret refused"))
        result = self.run_check(app_id="999")
        self.assertEqual((result.state, result.detail), (base.REFUSED, "the token belongs to another app"))

    def test_what_concludes_nothing(self) -> None:
        self.assertEqual(self.run_check(response(500)).state, base.ERROR)
        self.assertEqual(self.run_check(response(400, {"error": {"code": 100}})).state, base.ERROR)
        self.assertEqual(self.run_check(response(200, {"unexpected": 1})).state, base.ERROR)
        self.assertEqual(self.run_check(accounts=response(500)).state, base.ERROR)

    def test_instagram_account(self) -> None:
        result = self.run_check(accounts=response(200, {"data": [{"username": "another.one"}]}))
        self.assertEqual((result.state, result.detail),
                         (base.REFUSED, "the token does not reach the Instagram account test.invalid; it reaches: another.one"))
        self.assertIn("it reaches no Instagram account", self.run_check(accounts=response(200, {"data": []})).detail)
        del self.fields["instagram"]
        self.calls.clear()
        self.assertEqual(self.run_check().state, base.OK)
        self.assertEqual(len(self.calls), 1)  # without a declared account, nothing else is read

    def test_without_an_app_id_nothing_is_called(self) -> None:
        for value in (None, "not-a-number"):
            self.fields.pop("app_id", None)
            if value:
                self.fields["app_id"] = value
            result = self.run_check()
            self.assertEqual(result.state, base.ERROR)
            self.assertIn("app_id", result.detail)
        self.assertEqual(self.calls, [])

    def test_guide(self) -> None:
        before = meta.guide("meta/test", {"instagram": "test.invalid"})
        self.assertFalse(before.ready)
        self.assertEqual(before.page, "https://developers.facebook.com/apps/")
        self.assertTrue(any("app ID" in step for step in before.steps))
        after = meta.guide("meta/test", self.fields)
        self.assertTrue(after.ready)
        self.assertEqual(after.page, f"https://developers.facebook.com/apps/{self.APP}/")
        self.assertTrue(any("instagram_basic, instagram_content_publish" in step and "test.invalid" in step for step in after.steps))
        self.assertTrue(before.followed and after.followed)


class Gmail(unittest.TestCase):
    def mailbox(self, error: Exception | None = None):
        stub = mock.Mock()
        if error:
            stub.login.side_effect = error
        return mock.patch.object(imaplib, "IMAP4_SSL", return_value=stub), stub

    def test_ok_without_the_spaces(self) -> None:
        patch, stub = self.mailbox()
        with patch:
            result = gmail.check({"address": "test@example.invalid"}, {"app_password": "abcd efgh"})
        self.assertEqual(result.state, base.OK)
        stub.login.assert_called_once_with("test@example.invalid", "abcdefgh")
        stub.logout.assert_called_once()

    def test_refused(self) -> None:
        patch, _ = self.mailbox(imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)"))
        with patch:
            self.assertEqual(gmail.check({"address": "a@example.invalid"}, {"app_password": "x"}).state, base.REFUSED)

    def test_another_refusal_and_an_outage(self) -> None:
        patch, _ = self.mailbox(imaplib.IMAP4.error(b"[ALERT] IMAP access is disabled"))
        with patch:
            self.assertEqual(gmail.check({"address": "a@example.invalid"}, {"app_password": "x"}).state, base.ERROR)
        with mock.patch.object(imaplib, "IMAP4_SSL", side_effect=OSError("network")), self.assertRaises(base.Unreachable):
            gmail.check({"address": "a@example.invalid"}, {"app_password": "x"})


class Call(unittest.TestCase):
    """`call` against a small local server: an HTTP error is an answer, an outage is Unreachable."""

    def setUp(self) -> None:
        received = self.received = {}

        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                received["headers"] = dict(self.headers)
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"type": "authentication_error"}')

            def do_POST(self):
                received["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"[]")

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}/"

    def test_an_http_error_is_returned(self) -> None:
        result = base.call(self.address, {"X-Test": "yes"})
        self.assertEqual((result.code, result.json()), (401, {"type": "authentication_error"}))
        self.assertEqual(self.received["headers"]["X-Test"], "yes")
        self.assertEqual(self.received["headers"]["User-Agent"], base.AGENT)

    def test_post_json(self) -> None:
        result = base.call(self.address, body={"a": 1})
        self.assertEqual((result.code, result.json(), json.loads(self.received["body"])), (200, {}, {"a": 1}))

    def test_an_outage_does_not_quote_the_address(self) -> None:
        secret = fake(20)
        with self.assertRaises(base.Unreachable) as raised:
            base.call(f"http://127.0.0.1:1/{secret}")
        self.assertNotIn(secret, str(raised.exception))
