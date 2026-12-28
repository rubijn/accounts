import contextlib
import dataclasses
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from accounts import cli, editor, keychain, prompt, registry
from accounts.services import SERVICES, base
from tests.helpers import WithHome, fake
from tests.test_services import response

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = """
[connection."zernio/a"]
provider = "zernio"
file = { path = "~/keys/zernio.json", field = "ZERNIO_API_KEY" }
[connection."fal/a"]
provider = "fal"
file = { path = "~/keys/fal.json", field = "FAL_KEY" }
[connection."gmail/a"]
provider = "gmail"
address = "test@example.invalid"
file = { path = "~/keys/gmail.json", field = "WORD" }
[connection."anthropic/new"]
provider = "anthropic"
[connection."meta/new"]
provider = "meta"
app_id = "1234567890"
instagram = "test.invalid"
permissions = ["instagram_basic", "instagram_content_publish"]
[connection."meta/no-app"]
provider = "meta"
instagram = "test.invalid"
[connection."elevenlabs/alone"]
provider = "elevenlabs"
file = { path = "~/keys/elevenlabs.json", field = "K" }
[group.creation]
images = "fal/a"
llm = "anthropic/new"
[project.p]
groups = ["creation"]
tiktok = "zernio/a"
instagram = "zernio/a"
mail = "gmail/a"
[project.empty]
"""


class Commands(WithHome):
    def setUp(self) -> None:
        super().setUp()
        self.registry(REGISTRY)
        self.keys = {"zernio": fake(), "fal": fake(), "gmail": fake(), "elevenlabs": fake()}
        self.secret_in_file("keys/zernio.json", ZERNIO_API_KEY=self.keys["zernio"])
        self.secret_in_file("keys/fal.json", FAL_KEY=self.keys["fal"])
        self.secret_in_file("keys/gmail.json", WORD=self.keys["gmail"])
        self.secret_in_file("keys/elevenlabs.json", K=self.keys["elevenlabs"])
        # The real keychain is never read here, and the tests pass on a system that has none.
        for name, value in (("read", None), ("available", True)):
            patch = mock.patch.object(keychain, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def declare_plain(self) -> None:
        """A service that is only declared: no check, no variable. For the tests that start no other process."""
        plain = mock.patch.dict(SERVICES, plain=base.Service(name="plain", secrets=("credentials",), env={}))
        plain.start()
        self.addCleanup(plain.stop)
        self.secret_in_file("keys/plain.json", type="plain")
        self.registry(REGISTRY.replace("[project.empty]", 'statistics = "plain/a"\n[project.empty]\n[connection."plain/a"]\n'
                                       'provider = "plain"\nfile = { path = "~/keys/plain.json" }'))

    def run_cli(self, *arguments: str) -> tuple[int, str, str]:
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            code = cli.main(list(arguments))
        return code, output.getvalue(), error.getvalue()

    def assert_no_value(self, *texts: str) -> None:
        for text in texts:
            for value in self.keys.values():
                self.assertNotIn(value, text)


class Status(Commands):
    def test_one_project(self) -> None:
        self.declare_plain()
        def fake_call(url, headers=None, body=None):
            if "zernio" in url:
                return response(200, {"accounts": [{"platform": "tiktok"}]})
            return response(401)  # fal

        with mock.patch.object(base, "call", fake_call), mock.patch("imaplib.IMAP4_SSL"):
            code, output, error = self.run_cli("status", "p")
        rows = {row.split()[0]: row.split() for row in output.splitlines()[2:]}
        self.assertEqual(rows["tiktok"][:5], ["tiktok", "zernio/a", "project", "ok", "tiktok"])
        self.assertEqual(rows["instagram"][1:4], ["zernio/a", "project", "ok"])
        self.assertEqual(rows["mail"][1:4], ["gmail/a", "project", "ok"])
        self.assertEqual(rows["images"][1:6], ["fal/a", "group", "creation", "refused", "key"])
        self.assertEqual(rows["llm"][1:5], ["anthropic/new", "group", "creation", "missing"])
        self.assertEqual(rows["statistics"][1:4], ["plain/a", "project", "unverified"])
        self.assertEqual(code, 1)  # one key refused, one missing
        self.assertNotIn("elevenlabs/alone", output)
        self.assert_no_value(output, error)

    def test_everything_shows_the_connections_without_a_usage(self) -> None:
        code, output, _ = self.run_cli("status", "--offline")
        self.assertIn("Connections without a usage", output)
        self.assertRegex(output, r"elevenlabs/alone\s+present")
        self.assertRegex(output, r"llm\s+anthropic/new\s+group creation\s+missing")
        self.assertEqual(code, 1)

    def test_all_is_well(self) -> None:
        self.registry('[connection."zernio/a"]\nprovider = "zernio"\nfile = { path = "~/keys/zernio.json", field = "ZERNIO_API_KEY" }\n[project.p]\ntiktok = "zernio/a"\n')
        with mock.patch.object(base, "call", return_value=response(200, {"accounts": []})):
            code, output, _ = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("no network connected", output)

    def test_unreachable_service_or_broken_check(self) -> None:
        with mock.patch.object(base, "call", side_effect=base.Unreachable("x")), mock.patch("imaplib.IMAP4_SSL", side_effect=ValueError(self.keys["gmail"])):
            code, output, error = self.run_cli("status", "p")
        self.assertIn("service unreachable", output)
        self.assertIn("check failed (ValueError)", output)
        self.assertEqual(code, 1)
        self.assert_no_value(output, error)

    def test_a_detail_never_quotes_a_secret(self) -> None:
        chatty = base.Result(base.ERROR, f"the service echoed {self.keys['zernio']}")
        connection = registry.load().connections["zernio/a"]
        service = mock.Mock(check=lambda fields, secrets: chatty)
        result = cli.check(mock.Mock(service=service, fields={}, storages=connection.storages))
        self.assertEqual(result.detail, "the service echoed …")

    def test_unknown_project(self) -> None:
        self.assertEqual(self.run_cli("status", "absent")[0], 2)
        self.assertEqual(self.run_cli("run", "absent", "--", "true")[0], 2)

    def test_meta(self) -> None:
        self.registry('''[connection."meta/a"]
provider = "meta"
app_id = "1234567890"
permissions = ["instagram_basic", "instagram_content_publish"]
[connection."meta/a".file]
token = { path = "~/keys/meta.json", field = "TOKEN" }
app_secret = { path = "~/keys/meta.json", field = "SECRET" }
[project.p]
instagram = "meta/a"
''')
        self.keys.update(token="EAA" + fake(60), secret=fake(32))
        self.secret_in_file("keys/meta.json", TOKEN=self.keys["token"], SECRET=self.keys["secret"])
        inspection = {"app_id": "1234567890", "is_valid": True, "expires_at": 1900000000,
                      "scopes": ["instagram_basic", "instagram_content_publish", "ads_read"]}
        with mock.patch.object(base, "call", return_value=response(200, {"data": inspection})):
            code, output, error = self.run_cli("status", "p")
        self.assertEqual(code, 0)
        self.assertRegex(output, r"instagram\s+meta/a\s+project\s+ok\s+publish \(also granted: ads_read\)\s+2030-03-17")
        self.assert_no_value(output, error)


class RunAndGet(Commands):
    def setUp(self) -> None:
        super().setUp()
        # In another process the real keychain would be read: here the missing key is in no file.
        self.registry(REGISTRY.replace('provider = "anthropic"\n', 'provider = "anthropic"\nfile = { path = "~/keys/absent.json", field = "K" }\n'))

    def accounts(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(ROOT / "bin" / "accounts"), *arguments], capture_output=True, text=True, env=dict(os.environ))

    def test_environment(self) -> None:
        variables, gaps = cli.environment(registry.load(), "p")
        self.assertEqual(variables, {"ZERNIO_API_KEY": self.keys["zernio"], "FAL_KEY": self.keys["fal"],
                                     "GMAIL_ADDRESS": "test@example.invalid", "GMAIL_APP_PASSWORD": self.keys["gmail"]})
        self.assertEqual(gaps, ["anthropic/new is missing: ANTHROPIC_API_KEY is not given"])

    def test_run_gives_the_keys_to_the_command_only(self) -> None:
        show = "import os; print(len(os.environ['ZERNIO_API_KEY']), os.environ['GMAIL_ADDRESS'], 'ANTHROPIC_API_KEY' in os.environ)"
        with mock.patch.dict(os.environ, {"ZERNIO_API_KEY": "former"}):
            os.environ.pop("ANTHROPIC_API_KEY", None)
            done = self.accounts("run", "p", "--", sys.executable, "-c", show)
        self.assertEqual(done.stdout.strip(), f"{len(self.keys['zernio'])} test@example.invalid False")
        self.assertIn("anthropic/new is missing", done.stderr)
        self.assertEqual(done.returncode, 0)
        self.assert_no_value(done.stdout, done.stderr)

    def test_run_strict_starts_nothing_when_a_secret_is_missing(self) -> None:
        done = self.accounts("run", "--strict", "p", "--", sys.executable, "-c", "print('started')")
        self.assertEqual((done.returncode, done.stdout), (2, ""))

    def test_run_returns_the_code_of_the_command(self) -> None:
        self.assertEqual(self.accounts("run", "empty", "--", sys.executable, "-c", "raise SystemExit(7)").returncode, 7)
        self.assertEqual(self.accounts("run", "empty", "--", "a-command-that-does-not-exist").returncode, 127)
        self.assertEqual(self.accounts("run", "empty").returncode, 2)

    def test_get_writes_the_exact_value_outside_a_terminal(self) -> None:
        done = self.accounts("get", "zernio/a")
        self.assertEqual((done.returncode, done.stdout), (0, self.keys["zernio"]))

    def test_get_refuses_a_terminal(self) -> None:
        for arguments in (["get", "zernio/a"], ["get", "zernio/a", "--json"]):
            output = io.StringIO()
            output.isatty = lambda: True
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()) as error:
                code = cli.main(arguments)
            self.assertEqual((code, output.getvalue()), (2, ""))
            self.assertIn("refusing to write a secret to a terminal", error.getvalue())

    def test_get_missing_or_unknown(self) -> None:
        self.assertEqual(self.run_cli("get", "anthropic/new")[0:2], (1, ""))
        self.assertEqual(self.run_cli("get", "zernio/unknown")[0:2], (2, ""))
        self.assertEqual(self.run_cli("get", "zernio/a", "other")[0:2], (2, ""))


class Contract(Commands):
    """What a script or a skill relies on: `accounts get <service>/<name> --json`, its output and its
    exit codes. A change here is a new major version."""

    def get(self, name: str) -> tuple[int, str, str]:
        return self.run_cli("get", name, "--json")

    def test_0_every_variable(self) -> None:
        code, output, _ = self.get("gmail/a")
        self.assertEqual((code, json.loads(output)), (0, {"GMAIL_ADDRESS": "test@example.invalid", "GMAIL_APP_PASSWORD": self.keys["gmail"]}))

    def test_2_nothing_to_give(self) -> None:
        self.declare_plain()
        self.assertEqual(self.get("zernio/unknown")[0:2], (2, ""))
        self.assertEqual(self.get("plain/a")[0:2], (2, ""))  # a service without variables
        self.assertEqual(self.run_cli("get", "zernio/a", "api_key", "--json")[0:2], (2, ""))
        self.registry_file.unlink()
        code, output, error = self.get("zernio/a")
        self.assertEqual((code, output), (2, ""))
        self.assertIn("'accounts connect <service>/<name>' creates it", error)

    def test_1_something_is_wrong(self) -> None:
        code, output, error = self.get("meta/new")
        self.assertEqual((code, output), (1, ""))
        self.assertIn("META_ACCESS_TOKEN", error)
        with mock.patch.object(keychain, "read", side_effect=lambda service, account: "x" if account.endswith("/token") else None):
            self.assertEqual(self.get("meta/new")[0:2], (1, ""))  # nothing rather than a half
        with mock.patch.object(keychain, "read", side_effect=keychain.KeychainError("locked")):
            self.assertEqual(self.get("meta/new")[0:2], (1, ""))
        self.registry('[project.p]\ntiktok = "zernio/absent"\n')
        self.assertEqual(self.get("zernio/a")[0:2], (1, ""))


class Connect(Commands):
    VALID = {"app_id": "1234567890", "is_valid": True, "expires_at": 0, "scopes": ["instagram_basic", "instagram_content_publish"]}

    def connect(self, name: str, typed: str = "", http: int = 200, fields: dict | None = None, inspection: dict | None = None,
                terminal: bool = True):
        """Run `connect` with typed answers. `self.asked`: what was asked, in order."""
        self.asked: list[str] = []
        self.typed = {"app_secret": fake(32), "token": "EAA" + fake(60)}

        def fake_call(url, headers=None, body=None):
            if "/debug_token?" in url:
                return response(200, {"data": inspection})
            return response(http, {"data": [{"username": "test.invalid"}]})

        def fake_secret(question):
            self.asked.append(question.split()[0])
            return typed or self.typed.get(question.split()[0], "")

        def fake_field(question):
            self.asked.append(question.split()[0])
            return (fields or {}).get(question.split()[0], "")

        with mock.patch.object(prompt, "secret", fake_secret), mock.patch.object(prompt, "field", fake_field), \
                mock.patch.object(base, "call", fake_call), mock.patch.object(keychain, "write") as self.write, \
                mock.patch.object(cli.webbrowser, "open") as self.opened, \
                mock.patch.object(cli.sys, "stdin", mock.Mock(isatty=lambda: terminal)):
            code, output, error = self.run_cli("connect", name)
        for value in [typed.strip(), *self.typed.values()]:
            if value:
                self.assertNotIn(value, output + error)
        return code, output, error

    # ---------- a connection the registry already has ----------

    def test_checks_then_stores(self) -> None:
        value = fake()
        code, output, _ = self.connect("anthropic/new", f"  {value}\n")
        self.assertEqual(code, 0)
        self.write.assert_called_once_with("accounts", "anthropic/new", value, label="accounts anthropic/new")
        self.assertIn("anthropic/new: checked", output)
        self.assertEqual(self.registry_file.read_text(), REGISTRY)  # already declared: the file does not change

    def test_a_refused_key_is_not_stored(self) -> None:
        code, _, error = self.connect("anthropic/new", fake(), 401)
        self.assertEqual(code, 1)
        self.write.assert_not_called()
        self.assertIn("nothing is stored", error)

    def test_stores_when_the_service_does_not_answer(self) -> None:
        code, output, _ = self.connect("anthropic/new", fake(), 503)
        self.assertEqual(code, 1)
        self.write.assert_called_once()
        self.assertIn("not checked", output)

    def test_nothing_typed(self) -> None:
        self.assertEqual(self.connect("anthropic/new", "   ")[0], 1)
        self.write.assert_not_called()

    def test_a_storage_taken_over_or_a_service_without_input_is_refused(self) -> None:
        self.declare_plain()
        code, _, error = self.connect("zernio/a", fake())
        self.assertEqual((code, self.asked), (2, []))
        self.assertIn("the tool does not modify", error)
        self.assertEqual((self.connect("plain/a", fake())[0], self.asked), (2, []))

    def test_meta_guides_checks_then_stores_both_secrets(self) -> None:
        code, output, error = self.connect("meta/new", inspection=self.VALID)
        self.assertEqual(code, 0)
        self.assertEqual(self.asked, ["app_secret", "token"])
        self.opened.assert_called_once_with("https://developers.facebook.com/apps/1234567890/")
        self.assertIn("last followed on", error)
        self.assertRegex(error, r"2\. Token: .*instagram_basic, instagram_content_publish")
        self.assertEqual(self.write.call_args_list, [
            mock.call("accounts", "meta/new/app_secret", self.typed["app_secret"], label="accounts meta/new app_secret"),
            mock.call("accounts", "meta/new/token", self.typed["token"], label="accounts meta/new token"),
        ])
        self.assertIn("meta/new: checked, can do: publish, expires: never", output)

    def test_meta_stores_nothing_when_the_token_is_refused(self) -> None:
        for inspection in ({"is_valid": False, "error": {"code": 190}}, {**self.VALID, "scopes": ["instagram_basic"]}):
            code, _, error = self.connect("meta/new", inspection=inspection)
            self.assertEqual(code, 1)
            self.write.assert_not_called()
            self.assertIn("nothing is stored", error)

    def test_meta_declared_without_an_app_guides_and_asks_nothing(self) -> None:
        code, _, error = self.connect("meta/no-app", inspection=self.VALID)
        self.assertEqual((code, self.asked), (1, []))
        self.write.assert_not_called()
        self.opened.assert_called_once_with("https://developers.facebook.com/apps/")
        self.assertIn('complete [connection."meta/no-app"] in the registry', error)

    def test_no_page_is_opened_outside_a_terminal(self) -> None:
        _, _, error = self.connect("meta/no-app", terminal=False)
        self.opened.assert_not_called()
        self.assertIn("https://developers.facebook.com/apps/", error)

    def test_without_a_terminal(self) -> None:
        with mock.patch.object(cli.sys, "stdin", mock.Mock(isatty=lambda: False)):
            for name in ("anthropic/new", "gmail/other"):
                code, _, error = self.run_cli("connect", name)
                self.assertEqual(code, 2)
                self.assertIn("in your own terminal", error)

    def test_a_system_without_the_keychain_asks_nothing(self) -> None:
        with mock.patch.object(keychain, "available", return_value=False):
            code, _, error = self.connect("anthropic/new", fake())
        self.assertEqual((code, self.asked), (2, []))
        self.assertIn("JSON file", error)

    # ---------- a new connection ----------

    def test_the_first_connection_creates_the_registry(self) -> None:
        self.registry_file.unlink()
        self.registry_file.parent.rmdir()
        code, output, _ = self.connect("anthropic/me", fake())
        self.assertEqual(code, 0)
        self.assertIn(f"anthropic/me: added to {self.registry_file}", output)
        self.assertEqual(list(registry.load().connections), ["anthropic/me"])

    def test_a_new_connection_is_added_with_its_public_fields(self) -> None:
        with mock.patch("imaplib.IMAP4_SSL"):
            code, _, _ = self.connect("gmail/blog", fake(), fields={"address": "blog@example.invalid"})
        self.assertEqual((code, self.asked), (0, ["address", "app_password"]))
        self.assertTrue(self.registry_file.read_text().startswith(REGISTRY.rstrip("\n")))
        self.assertEqual(registry.load().connections["gmail/blog"].fields, {"address": "blog@example.invalid"})

    def test_a_refused_key_leaves_the_registry_alone(self) -> None:
        self.assertEqual(self.connect("anthropic/me", fake(), 401)[0], 1)
        self.write.assert_not_called()
        self.assertEqual(self.registry_file.read_text(), REGISTRY)

    def test_a_new_key_that_cannot_be_checked_is_stored_and_declared(self) -> None:
        self.assertEqual(self.connect("anthropic/me", fake(), 503)[0], 1)
        self.write.assert_called_once()
        self.assertIn("anthropic/me", registry.load().connections)

    def test_a_field_that_is_wrong_stops_before_the_secret(self) -> None:
        for typed, expected in (("", "the field 'address' is required"), ("abcd efgh ijkl mnop", "looks like a secret")):
            code, _, error = self.connect("gmail/blog", fake(), fields={"address": typed})
            self.assertEqual((code, self.asked), (2, ["address"]))
            self.assertIn(expected, error)
        self.assertEqual(self.registry_file.read_text(), REGISTRY)

    def test_unknown_service_or_name(self) -> None:
        for name in ("thing/a", "anthropic", "Anthropic/Me", "plain/new"):
            self.assertEqual((self.connect(name, fake())[0], self.asked), (2, []), name)

    def test_a_new_meta_connection_in_one_go(self) -> None:
        fields = {"app_id": "1234567890", "instagram": "test.invalid", "permissions": "instagram_basic, instagram_content_publish"}
        code, _, error = self.connect("meta/blog", fields=fields, inspection=self.VALID)
        self.assertEqual((code, self.asked), (0, ["app_id", "instagram", "permissions", "app_secret", "token"]))
        self.assertIn("Create an app for this project only", error)
        self.assertEqual(registry.load().connections["meta/blog"].fields,
                         {**fields, "permissions": ["instagram_basic", "instagram_content_publish"]})

    def test_a_secret_the_service_gives_is_not_asked(self) -> None:
        fields, token = {"client_id": "123-abc.apps.googleusercontent.com"}, fake(60)
        given = dataclasses.replace(SERVICES["youtube"], check=lambda *_: base.Result(base.OK),
                                    obtain=lambda fields, typed: {"refresh_token": token} if typed else {})
        with mock.patch.dict(SERVICES, youtube=given):
            code, output, error = self.connect("youtube/blog", fake(), fields=fields)
        self.assertEqual((code, self.asked), (0, ["client_id", "channel", "client_secret"]))
        self.assertEqual([c.args[1] for c in self.write.call_args_list], ["youtube/blog/client_secret", "youtube/blog/refresh_token"])
        self.assertNotIn(token, output + error)
        self.assertEqual(registry.load().connections["youtube/blog"].fields, fields)

    def test_a_secret_the_service_does_not_give_stores_nothing(self) -> None:
        for problem in (base.NotObtained("no agreement"), base.Unreachable("x")):
            given = dataclasses.replace(SERVICES["youtube"], obtain=mock.Mock(side_effect=problem))
            with mock.patch.dict(SERVICES, youtube=given):
                code, _, error = self.connect("youtube/blog", fake(), fields={"client_id": "123-abc.apps.googleusercontent.com"})
            self.assertEqual(code, 1)
            self.assertIn("nothing is stored", error)
            self.write.assert_not_called()
            self.assertEqual(self.registry_file.read_text(), REGISTRY)

    def test_a_secret_kept_in_a_downloaded_file(self) -> None:
        key = json.dumps({"type": "service_account", "client_email": "reader@example.invalid", "private_key": "PRIVATE KEY " + fake()}, indent=1)
        (self.home / "key.json").write_text(key)
        given = dataclasses.replace(SERVICES["google"], check=lambda *_: base.Result(base.OK))
        with mock.patch.dict(SERVICES, google=given), mock.patch.object(prompt, "field", return_value="~/key.json"):
            with mock.patch.object(keychain, "write") as write:
                code, output, error = self.run_cli("connect", "google/blog")
        self.assertEqual(code, 0, error)
        self.assertEqual((write.call_args.args[:2], json.loads(write.call_args.args[2])), (("accounts", "google/blog"), json.loads(key)))
        self.assertNotIn("PRIVATE", output + error)
        self.assertIn("google/blog", registry.load().connections)

    def test_a_new_meta_connection_without_its_app_changes_nothing(self) -> None:
        code, _, error = self.connect("meta/blog", inspection=self.VALID)
        self.assertEqual((code, self.asked), (1, ["app_id", "instagram", "permissions"]))
        self.assertIn("nothing changed", error)
        self.assertEqual(self.registry_file.read_text(), REGISTRY)

    def test_when_the_registry_cannot_be_written_the_lines_to_add_are_given(self) -> None:
        with mock.patch.object(editor, "save", side_effect=OSError("disk full")):
            code, _, error = self.connect("anthropic/me", fake())
        self.assertEqual(code, 1)
        self.assertIn("the secret is stored, but the registry was not changed", error)
        self.assertIn('[connection."anthropic/me"]\nprovider = "anthropic"', error)


class Use(Commands):
    def test_a_usage_and_a_new_project(self) -> None:
        self.assertEqual(self.run_cli("use", "empty", "images", "fal/a")[0], 0)
        self.assertEqual(self.run_cli("use", "blog", "mail", "gmail/a")[0], 0)
        projects = registry.load().projects
        self.assertEqual((projects["empty"]["images"].connection, projects["blog"]["mail"].connection), ("fal/a", "gmail/a"))

    def test_the_same_usage_again_changes_nothing(self) -> None:
        code, output, _ = self.run_cli("use", "p", "mail", "gmail/a")
        self.assertEqual(code, 0)
        self.assertIn("already uses", output)
        self.assertEqual(self.registry_file.read_text(), REGISTRY)

    def test_refusals_change_nothing(self) -> None:
        for arguments, expected, words in ((("p", "mail", "zernio/a"), 1, "already uses gmail/a"),
                                           (("p", "mail2", "gmail/absent"), 2, "create it first"),
                                           (("P", "mail", "gmail/a"), 2, "invalid name"),
                                           (("p", "groups", "gmail/a"), 2, "invalid name")):
            code, _, error = self.run_cli("use", *arguments)
            self.assertEqual(code, expected)
            self.assertIn(words, error)
        self.assertEqual(self.registry_file.read_text(), REGISTRY)

    def test_a_usage_of_the_project_can_replace_the_one_of_a_group(self) -> None:
        self.assertEqual(self.run_cli("use", "p", "images", "fal/a")[0], 0)
        self.assertEqual(registry.load().projects["p"]["images"].source, "project")


class RegistryCommand(Commands):
    def test_invalid(self) -> None:
        self.registry('[project.p]\ntiktok = "zernio/absent"\n')
        for arguments in (["status"], ["registry"], ["connect", "anthropic/me"], ["use", "p", "mail", "gmail/a"]):
            code, output, error = self.run_cli(*arguments)
            self.assertEqual((code, output), (1, ""))
            self.assertIn("unknown connection 'zernio/absent'", error)

    def test_good(self) -> None:
        code, output, _ = self.run_cli("registry")
        self.assertEqual(code, 0)
        self.assertIn("7 connections, 1 group, 2 projects, no error", output)

    def test_no_registry_yet(self) -> None:
        self.registry_file.unlink()
        for arguments in (["status"], ["registry"], ["run", "p", "--", "true"]):
            code, _, error = self.run_cli(*arguments)
            self.assertEqual(code, 2)
            self.assertIn("no registry yet", error)
