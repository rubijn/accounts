from unittest import mock

from accounts import keychain, storage
from tests.helpers import WithHome, fake


class Storages(WithHome):
    def test_field_of_a_file(self) -> None:
        value = fake()
        self.secret_in_file(".config/ai/zernio/default.json", ZERNIO_API_KEY=value, OTHER="")
        self.assertEqual(storage.read(storage.InFile("~/.config/ai/zernio/default.json", "ZERNIO_API_KEY")), value)
        self.assertIsNone(storage.read(storage.InFile("~/.config/ai/zernio/default.json", "OTHER")))
        self.assertIsNone(storage.read(storage.InFile("~/.config/ai/zernio/default.json", "ABSENT")))
        self.assertIsNone(storage.read(storage.InFile("~/.config/ai/absent.json", "ZERNIO_API_KEY")))

    def test_whole_file(self) -> None:
        self.secret_in_file("key.json", type="service_account")
        self.assertEqual(storage.read(storage.InFile("~/key.json", None)), (self.home / "key.json").read_text())
        (self.home / "empty.json").write_text("  \n")
        self.assertIsNone(storage.read(storage.InFile("~/empty.json", None)))

    def test_damaged_file(self) -> None:
        (self.home / "damaged.json").write_text("not JSON")
        (self.home / "binary.json").write_bytes(b"\xff\xfe\x00")
        for name in ("damaged", "binary"):
            with self.assertRaises(storage.Unreadable):
                storage.read(storage.InFile(f"~/{name}.json", "K"))

    def test_keychain(self) -> None:
        with mock.patch.object(keychain, "read", return_value="fake") as read:
            self.assertEqual(storage.read(storage.InKeychain("blog-zernio", "blog")), "fake")
        read.assert_called_once_with("blog-zernio", "blog")
        with mock.patch.object(keychain, "read", return_value=None):
            self.assertIsNone(storage.read(storage.own("zernio/a")))
        with mock.patch.object(keychain, "read", side_effect=keychain.KeychainError("no")), self.assertRaises(storage.Unreadable):
            storage.read(storage.own("zernio/a"))
        self.assertTrue(storage.own("zernio/a").own)

    def test_field_of_a_keychain_item(self) -> None:
        place = storage.InKeychain("blog-client", "blog", "client_secret")
        with mock.patch.object(keychain, "read", return_value='{"client_id": "x", "client_secret": "fake", "empty": ""}'):
            self.assertEqual(storage.read(place), "fake")
            self.assertIsNone(storage.read(storage.InKeychain("blog-client", "blog", "empty")))
        with mock.patch.object(keychain, "read", return_value=None):
            self.assertIsNone(storage.read(place))
        with mock.patch.object(keychain, "read", return_value="not JSON"), self.assertRaises(storage.Unreadable) as raised:
            storage.read(place)
        self.assertNotIn("not JSON", str(raised.exception).replace("not a JSON object", ""))
        self.assertFalse(storage.InKeychain("blog-zernio", "blog").own)
