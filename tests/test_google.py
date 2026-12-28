import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from accounts import prompt
from accounts.services import SERVICES, base, google
from tests.helpers import fake

EMAIL = "reader@example.com"


def response(code: int, body: object = None) -> base.Response:
    return base.Response(code, json.dumps(body if body is not None else {}).encode())


def decoded(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


class Key(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.private = subprocess.run([google.OPENSSL, "genrsa", "2048"], capture_output=True, text=True, check=True).stdout

    def setUp(self) -> None:
        self.file = {"type": "service_account", "client_email": EMAIL, "private_key": self.private,
                     "token_uri": "https://elsewhere.invalid/token"}


class Check(Key):
    def check(self, answer: base.Response, text: str | None = None) -> base.Result:
        with mock.patch.object(base, "call", return_value=answer) as self.call:
            result = SERVICES["google"].check({}, {"credentials": text or json.dumps(self.file, indent=2)})
        self.assertNotIn("PRIVATE", result.detail)
        return result

    def test_the_key_signs_a_request_that_asks_for_nothing_but_the_address(self) -> None:
        self.assertEqual(self.check(response(200, {"access_token": fake()})), base.Result(base.OK, f"key accepted for {EMAIL}"))
        self.assertEqual(self.call.call_args.args, (google.TOKEN,))  # not the address the file gives
        head, claims, signature = self.call.call_args.kwargs["form"]["assertion"].split(".")
        said = json.loads(decoded(claims))
        self.assertEqual((said["iss"], said["aud"], said["scope"], said["exp"] - said["iat"]), (EMAIL, google.TOKEN, google.SCOPE, 600))
        with tempfile.TemporaryDirectory() as folder:
            public, signed, text = (Path(folder) / name for name in ("public", "signed", "text"))
            public.write_bytes(subprocess.run([google.OPENSSL, "rsa", "-pubout"], input=self.private.encode(), capture_output=True).stdout)
            signed.write_bytes(decoded(signature))
            text.write_text(f"{head}.{claims}")
            subprocess.run([google.OPENSSL, "dgst", "-sha256", "-verify", public, "-signature", signed, text], check=True, capture_output=True)

    def test_refused_or_nothing_to_conclude(self) -> None:
        for code, body, expected in ((400, {"error": "invalid_grant"}, base.REFUSED), (401, {"error": "disabled_client"}, base.REFUSED),
                                     (400, {"error": "invalid_scope"}, base.ERROR), (503, None, base.ERROR), (200, {}, base.ERROR)):
            with self.subTest(code=code, body=body):
                self.assertEqual(self.check(response(code, body)).state, expected)

    def test_a_file_that_is_not_such_a_key_is_not_sent(self) -> None:
        for text in ("not json", "[]", '{"installed": {}}', json.dumps({**self.file, "private_key": ""})):
            self.assertEqual(self.check(response(200), text).state, base.REFUSED)
            self.call.assert_not_called()

    def test_a_key_that_cannot_sign(self) -> None:
        self.file["private_key"] = "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"
        self.assertEqual(self.check(response(200)).state, base.ERROR)
        self.call.assert_not_called()


class Obtain(Key):
    def obtain(self, typed: str) -> dict[str, str]:
        with mock.patch.object(prompt, "field", return_value=typed):
            return google.obtain({}, {})

    def test_the_file_on_one_line(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "my key.json"
            path.write_text(json.dumps(self.file, indent=2))
            for typed in (str(path), str(path).replace(" ", "\\ "), f"'{path}'"):
                value = self.obtain(typed)["credentials"]
                self.assertTrue(value.isascii() and value.isprintable())  # what the keychain accepts
                self.assertEqual(json.loads(value), self.file)

    def test_no_file_or_another_one(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder) / "client.json"
            other.write_text('{"installed": {}}')
            for typed in ("", folder, f"{folder}/absent.json", str(other), "it's"):
                with self.subTest(typed=typed), self.assertRaises(base.NotObtained):
                    self.obtain(typed)


if __name__ == "__main__":
    unittest.main()
