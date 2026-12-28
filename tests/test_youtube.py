import contextlib
import io
import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

from accounts.services import SERVICES, base, youtube
from tests.helpers import fake

CHANNEL = "UCexample"
ALL = " ".join(youtube.SCOPE + p for p in youtube.PERMISSIONS)


def response(code: int, body: object = None) -> base.Response:
    return base.Response(code, json.dumps(body if body is not None else {}).encode())


class Google(unittest.TestCase):
    def setUp(self) -> None:
        self.fields = {"client_id": "123-abc.apps.googleusercontent.com", "channel": CHANNEL}
        self.secrets = {"client_secret": fake(), "refresh_token": fake(60)}
        self.access, self.code = fake(50), fake(30)
        self.token = response(200, {"access_token": self.access, "scope": ALL})
        self.channels = response(200, {"items": [{"id": CHANNEL, "snippet": {"title": "Blog"}}]})
        self.calls: list[tuple[str, dict | None, dict | None]] = []

    def call(self, url, headers=None, body=None, form=None):
        self.calls.append((url, headers, form))
        return self.token if url == youtube.TOKEN else self.channels


class Check(Google):
    def check(self) -> base.Result:
        with mock.patch.object(base, "call", self.call):
            result = SERVICES["youtube"].check(self.fields, self.secrets)
        for value in (*self.secrets.values(), self.access):
            self.assertNotIn(value, result.detail)
        return result

    def test_the_channel_is_reached(self) -> None:
        self.assertEqual(self.check(), base.Result(base.OK, "", ("publish", "statistics")))
        (_, _, form), (url, headers, _) = self.calls
        self.assertEqual((form["grant_type"], form["refresh_token"]), ("refresh_token", self.secrets["refresh_token"]))
        self.assertEqual((url, headers), (youtube.CHANNELS, {"Authorization": f"Bearer {self.access}"}))

    def test_without_a_declared_channel_it_is_named(self) -> None:
        del self.fields["channel"]
        self.assertEqual(self.check().detail, f"channel Blog ({CHANNEL})")

    def test_another_channel_or_none(self) -> None:
        self.channels = response(200, {"items": [{"id": "UCother", "snippet": {"title": "Other"}}]})
        result = self.check()
        self.assertEqual(result.state, base.REFUSED)
        self.assertIn("another channel: Other (UCother)", result.detail)
        self.channels = response(200, {})
        self.assertEqual(self.check().state, base.REFUSED)

    def test_only_what_is_granted(self) -> None:
        self.token = response(200, {"access_token": self.access, "scope": youtube.SCOPE + "youtube.readonly"})
        self.assertEqual(self.check().can, ())

    def test_refused_or_nothing_to_conclude(self) -> None:
        for code, body, expected in ((400, {"error": "invalid_grant"}, base.REFUSED), (401, {"error": "invalid_client"}, base.REFUSED),
                                     (400, {"error": "invalid_request"}, base.ERROR), (503, None, base.ERROR), (200, {}, base.ERROR)):
            with self.subTest(code=code, body=body):
                self.token = response(code, body)
                self.assertEqual(self.check().state, expected)
        self.token, self.channels = response(200, {"access_token": self.access}), response(403)
        self.assertEqual(self.check().state, base.ERROR)


class Consent(Google):
    """The browser is played by a thread that calls the return address."""

    def setUp(self) -> None:
        super().setUp()
        self.token = response(200, {"refresh_token": self.secrets["refresh_token"], "scope": ALL})
        self.answer = lambda state: [{"state": state, "code": self.code}]
        self.seen: list[int] = []

    def browser(self, page: str) -> None:
        self.asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(page).query))

        def visit() -> None:
            for query in self.answer(self.asked["state"]):
                try:
                    with urllib.request.urlopen(f"{self.asked['redirect_uri']}/?{urllib.parse.urlencode(query)}", timeout=5) as got:
                        self.seen.append(got.status)
                except urllib.error.HTTPError as error:
                    self.seen.append(error.code)
                    error.close()
        self.thread = threading.Thread(target=visit)
        self.thread.start()

    def obtain(self) -> dict[str, str]:
        said = io.StringIO()
        try:
            with mock.patch.object(base, "call", self.call), mock.patch.object(youtube.webbrowser, "open", self.browser), \
                    contextlib.redirect_stderr(said):
                return youtube.obtain(self.fields, {"client_secret": self.secrets["client_secret"]})
        finally:
            self.thread.join()
            for value in (*self.secrets.values(), self.code):
                self.assertNotIn(value, said.getvalue())

    def test_the_token_comes_from_the_browser(self) -> None:
        self.assertEqual(self.obtain(), {"refresh_token": self.secrets["refresh_token"]})
        self.assertEqual((self.asked["access_type"], self.asked["code_challenge_method"], self.asked["scope"]), ("offline", "S256", ALL))
        self.assertTrue(self.asked["redirect_uri"].startswith("http://127.0.0.1:"))
        form = self.calls[0][2]
        self.assertEqual((form["code"], form["redirect_uri"]), (self.code, self.asked["redirect_uri"]))
        self.assertNotIn(form["code_verifier"], json.dumps(self.asked))

    def test_an_answer_with_another_state_is_ignored(self) -> None:
        self.answer = lambda state: [{}, {"state": "other", "code": "bad"}, {"state": state, "code": self.code}]
        self.obtain()
        self.assertEqual((self.seen, self.calls[0][2]["code"]), ([404, 404, 200], self.code))

    def test_what_is_not_accepted(self) -> None:
        cases = {
            "permissions not ticked: youtube.upload": {"refresh_token": "x", "scope": ALL.replace(youtube.SCOPE + "youtube.upload", "")},
            "no lasting token": {"scope": ALL},
            "testing mode": {"refresh_token": "x", "scope": ALL, "refresh_token_expires_in": 604799},
        }
        for expected, body in cases.items():
            with self.subTest(expected), self.assertRaisesRegex(base.NotObtained, expected):
                self.token = response(200, body)
                self.obtain()
        self.token = response(401, {"error": "invalid_client"})
        with self.assertRaisesRegex(base.NotObtained, "client_secret refused"):
            self.obtain()

    def test_the_person_refuses_or_does_not_answer(self) -> None:
        self.answer = lambda state: [{"state": state, "error": "access_denied"}]
        with self.assertRaisesRegex(base.NotObtained, "refused"):
            self.obtain()
        self.answer = lambda state: []
        with mock.patch.object(youtube, "WAIT", 0.2), self.assertRaisesRegex(base.NotObtained, "nothing received"):
            self.obtain()
        self.assertEqual(self.calls, [])


class Guide(unittest.TestCase):
    def test_the_client_comes_first(self) -> None:
        self.assertFalse(youtube.guide("youtube/blog", {}).ready)
        self.assertTrue(youtube.guide("youtube/blog", {"client_id": "123-abc.apps.googleusercontent.com"}).ready)


if __name__ == "__main__":
    unittest.main()
