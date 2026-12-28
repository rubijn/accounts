import os
import secrets
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from accounts import registry, storage
from tests.helpers import WithHome


def check(text: str):
    return registry.check(tomllib.loads(text))


BASE = """
[connection."zernio/a"]
provider = "zernio"
[connection."zernio/b"]
provider = "zernio"
[connection."fal/a"]
provider = "fal"
[connection."elevenlabs/a"]
provider = "elevenlabs"
"""


class Checks(unittest.TestCase):
    def errors(self, text: str, *expected: str) -> list[str]:
        _, errors = check(text)
        for part in expected:
            self.assertTrue(any(part in e for e in errors), f"'{part}' is not in {errors}")
        return errors

    def test_the_example_is_good(self) -> None:
        read = registry.load(Path(__file__).resolve().parent.parent / "registry.example.toml")
        self.assertTrue(read.connections and read.groups and read.projects)

    def test_unknown_connection(self) -> None:
        self.errors(BASE + '[project.p]\ntiktok = "zernio/absent"\n', "project.p.tiktok: unknown connection 'zernio/absent'")
        self.errors(BASE + '[group.g]\nvoice = "elevenlabs/absent"\n', "group.g.voice: unknown connection")

    def test_unknown_service_and_name(self) -> None:
        self.errors('[connection."thing/a"]\nprovider = "thing"\n', "unknown service 'thing'")
        self.errors('[connection."fal/a"]\nprovider = "zernio"\n', "must start with its service")
        self.errors('[connection."Zernio"]\nprovider = "zernio"\n', "invalid name")

    def test_conflict_between_groups(self) -> None:
        text = BASE + '[group.g1]\nvideo = "zernio/a"\n[group.g2]\nvideo = "zernio/b"\n[project.p]\ngroups = ["g1", "g2"]\n'
        self.errors(text, "the usage 'video' is given by two groups, 'g1' and 'g2'")

    def test_the_same_connection_from_two_groups_is_still_an_error(self) -> None:
        text = BASE + '[group.g1]\nvideo = "zernio/a"\n[group.g2]\nvideo = "zernio/a"\n[project.p]\ngroups = ["g1", "g2"]\n'
        self.errors(text, "given by two groups")

    def test_the_usage_of_the_project_wins_over_the_group(self) -> None:
        text = BASE + '[group.g1]\nvideo = "zernio/a"\nimages = "fal/a"\n[group.g2]\nvideo = "zernio/b"\n[project.p]\ngroups = ["g1", "g2"]\nvideo = "zernio/b"\n'
        read, errors = check(text)
        self.assertEqual(errors, [])
        self.assertEqual((read.projects["p"]["video"].connection, read.projects["p"]["video"].source), ("zernio/b", "project"))
        self.assertEqual((read.projects["p"]["images"].connection, read.projects["p"]["images"].source), ("fal/a", "group g1"))

    def test_unknown_group(self) -> None:
        self.errors(BASE + '[project.p]\ngroups = ["absent"]\n', "unknown group 'absent'")

    def test_an_unexpected_field_is_refused(self) -> None:
        self.errors('[connection."zernio/a"]\nprovider = "zernio"\napi_key = "x"\n', "unexpected field for the service zernio")

    def test_a_value_that_looks_like_a_secret_is_refused_and_not_quoted(self) -> None:
        for value in ("sk-" + "ab12" * 8, "EAA" + "Zx9" * 20, "abcd efgh ijkl mnop", secrets.token_hex(24),
                      "https://hooks.slack.com/" + "services/T0/B0/x"):
            errors = self.errors(f'[connection."gmail/a"]\nprovider = "gmail"\naddress = "{value}"\n', "looks like a secret")
            self.assertFalse(any(value in e for e in errors))

    def test_what_is_not_a_secret_passes(self) -> None:
        for text in ("instagram_manage_insights", "UCabcDEFghiJKLmnoPQRstu1", "~/.config/ai/zernio/default.json",
                     "a.rather.long.address.for.a.test@example.com", "blog-zernio-api-key", "blog.example.social"):
            self.assertIsNone(registry.looks_like_a_secret(text), text)

    def test_storages(self) -> None:
        read, errors = check("""
[connection."zernio/own"]
provider = "zernio"
[connection."zernio/taken"]
provider = "zernio"
keychain = { service = "blog-zernio-api-key", account = "blog" }
[connection."zernio/file"]
provider = "zernio"
file = { path = "~/.config/ai/zernio/default.json", field = "ZERNIO_API_KEY" }
[connection."google/whole"]
provider = "google"
file = { path = "~/.config/ai/google/default.json" }
[connection."meta/two"]
provider = "meta"
permissions = ["instagram_basic"]
[connection."meta/own"]
provider = "meta"
app_id = "1234567890"
instagram = "test.invalid"
[connection."meta/two".keychain]
token = { service = "blog-instagram-token", account = "blog" }
app_secret = { service = "blog-meta-app-secret", account = "blog" }
""")
        self.assertEqual(errors, [])
        c = read.connections
        self.assertEqual(c["zernio/own"].storages, {"api_key": storage.InKeychain("accounts", "zernio/own")})
        self.assertTrue(c["zernio/own"].own)
        self.assertEqual(c["zernio/taken"].storages, {"api_key": storage.InKeychain("blog-zernio-api-key", "blog")})
        self.assertFalse(c["zernio/taken"].own)
        self.assertEqual(c["zernio/file"].storages, {"api_key": storage.InFile("~/.config/ai/zernio/default.json", "ZERNIO_API_KEY")})
        self.assertEqual(c["google/whole"].storages, {"credentials": storage.InFile("~/.config/ai/google/default.json", None)})
        self.assertEqual(set(c["meta/two"].storages), {"token", "app_secret"})
        self.assertFalse(c["meta/two"].own)
        self.assertEqual(c["meta/own"].storages, {"app_secret": storage.InKeychain("accounts", "meta/own/app_secret"),
                                                  "token": storage.InKeychain("accounts", "meta/own/token")})
        self.assertTrue(c["meta/own"].own)
        self.assertEqual(sorted(read.without_usage()), sorted(c))

    def test_refused_storages(self) -> None:
        z = '[connection."zernio/a"]\nprovider = "zernio"\n'
        self.errors(z + 'keychain = { service = "s", account = "a" }\nfile = { path = "~/x.json", field = "K" }\n', "'keychain' and 'file' together")
        self.errors(z + 'keychain = { service = "accounts", account = "a" }\n', "is the service of the items the tool creates")
        self.errors(z + 'keychain = { service = "s" }\n', "expected { service")
        self.errors(z + 'keychain = { service = "s", account = "a", field = "" }\n', "expected a field name")
        self.errors(z + 'file = { path = "/home/someone/x.json", field = "K" }\n', "starts with ~/")
        self.errors(z + 'file = { path = "~/a/../../x.json", field = "K" }\n', "starts with ~/")
        self.errors('[connection."meta/a"]\nprovider = "meta"\nkeychain = { service = "s", account = "a" }\n', "expected one table per secret")
        self.errors('[connection."meta/a"]\nprovider = "meta"\n[connection."meta/a".keychain]\ntoken = { service = "s", account = "a" }\n',
                    "storage missing for the secret 'app_secret'")
        self.errors('[connection."meta/a"]\nprovider = "meta"\npermissions = "instagram_basic"\n', "expected a list of strings")
        self.errors('[connection."meta/a"]\nprovider = "meta"\napp_id = 1234567890\n', "app_id: expected a string")

    def test_required_field(self) -> None:
        self.errors('[connection."gmail/a"]\nprovider = "gmail"\n', "the field 'address' is required")

    def test_two_connections_cannot_give_the_same_variable(self) -> None:
        self.errors(BASE + '[project.p]\nvideo = "zernio/a"\nother = "zernio/b"\n', "the variable ZERNIO_API_KEY would be given by two connections")
        _, errors = check(BASE + '[project.p]\ntiktok = "zernio/a"\ninstagram = "zernio/a"\n')
        self.assertEqual(errors, [])

    def test_unknown_section_and_every_error_at_once(self) -> None:
        errors = self.errors('[secrets]\nx = "y"\n[connection."thing/a"]\nprovider = "thing"\n[project.p]\nv = "zernio/absent"\n',
                             "unknown section: [secrets]", "unknown service", "unknown connection")
        self.assertGreaterEqual(len(errors), 3)


class Place(WithHome):
    def test_default_path_and_its_two_overrides(self) -> None:
        self.assertEqual(registry.default_path(), self.registry_file)
        with mock.patch.dict(os.environ, {"AI_CONFIG_HOME": "~/elsewhere"}):
            self.assertEqual(registry.default_path(), self.home / "elsewhere" / "accounts" / "registry.toml")
            with mock.patch.dict(os.environ, {"ACCOUNTS_REGISTRY": "~/mine.toml"}):
                self.assertEqual(registry.default_path(), self.home / "mine.toml")

    def test_no_file_and_a_bad_file_are_two_things(self) -> None:
        with self.assertRaises(registry.NoRegistry):
            registry.load()
        self.registry("not = [toml")
        with self.assertRaises(registry.InvalidRegistry):
            registry.load()
