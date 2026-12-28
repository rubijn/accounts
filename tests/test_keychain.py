"""The keychain: on the real one of the session, with fake values and a service made for tests."""
import os
import secrets
import sys
import unittest
from unittest import mock

from accounts import keychain

SERVICE = "accounts-test"
PRINTABLE = "".join(chr(c) for c in range(0x20, 0x7F))


@unittest.skipUnless(sys.platform == "darwin" and not os.environ.get("ACCOUNTS_NO_KEYCHAIN"), "needs the macOS keychain")
class RealKeychain(unittest.TestCase):
    def setUp(self) -> None:
        self.account = f"test/{os.getpid()}"
        self.addCleanup(keychain.delete, SERVICE, self.account)

    def test_a_long_value_is_written_and_read_whole(self) -> None:
        value = "".join(secrets.choice(PRINTABLE) for _ in range(3500))  # a Meta token has a few hundred characters
        keychain.write(SERVICE, self.account, value)
        self.assertEqual(keychain.read(SERVICE, self.account), value)

    def test_tricky_characters_are_kept(self) -> None:
        for value in (PRINTABLE, 'a\\', '\\"', "' x '", "  edges  ", "-w", "$(x) `y` #z", "x\\n"):
            keychain.write(SERVICE, self.account, value)
            self.assertEqual(keychain.read(SERVICE, self.account), value)

    def test_write_replaces(self) -> None:
        keychain.write(SERVICE, self.account, "fake-one")
        keychain.write(SERVICE, self.account, "fake-two")
        self.assertEqual(keychain.read(SERVICE, self.account), "fake-two")

    def test_delete(self) -> None:
        keychain.write(SERVICE, self.account, "fake")
        self.assertTrue(keychain.delete(SERVICE, self.account))
        self.assertIsNone(keychain.read(SERVICE, self.account))
        self.assertFalse(keychain.delete(SERVICE, self.account))

    def test_a_value_too_long_is_refused_never_cut(self) -> None:
        with self.assertRaises(keychain.KeychainError):
            keychain.write(SERVICE, self.account, "x" * 5000)
        self.assertIsNone(keychain.read(SERVICE, self.account))

    def test_the_longest_value_allowed_passes(self) -> None:
        around = len(f'add-generic-password -U -s "{SERVICE}" -a "{self.account}" -l "{SERVICE}" -w ""\n')
        value = "y" * (keychain.MAX_LINE - around)
        keychain.write(SERVICE, self.account, value)
        self.assertEqual(keychain.read(SERVICE, self.account), value)
        with self.assertRaises(keychain.KeychainError):
            keychain.write(SERVICE, self.account, value + "y")


class WithoutKeychain(unittest.TestCase):
    def test_the_value_is_never_an_argument(self) -> None:
        value = "fake-" + secrets.token_hex(16)
        calls = []

        def fake_security(command, **options):
            calls.append((command, options.get("input")))
            return mock.Mock(returncode=0, stdout=value + "\n", stderr="")

        with mock.patch("subprocess.run", fake_security):
            keychain.write("accounts", "zernio/test", value)
        self.assertTrue(any(line and value in line for _, line in calls))
        for command, _ in calls:
            self.assertFalse(any(value in argument for argument in command))

    def test_refused_values(self) -> None:
        for value in ("", "two\nlines", "clé", "tab\there"):
            with self.assertRaises(keychain.KeychainError):
                keychain.write("accounts", "zernio/test", value)

    def test_refused_names(self) -> None:
        for service, account in (('a"b', "x"), ("accounts", "x\ny"), ("", "x"), ("-s", "x")):
            with self.assertRaises(keychain.KeychainError):
                keychain.read(service, account)

    def test_a_different_value_read_back_deletes_the_item(self) -> None:
        commands = []

        def fake_security(command, **options):
            commands.append(command[1])
            return mock.Mock(returncode=0, stdout="something-else\n", stderr="")

        with mock.patch("subprocess.run", fake_security), self.assertRaises(keychain.KeychainError):
            keychain.write("accounts", "zernio/test", "fake")
        self.assertEqual(commands, ["-i", "find-generic-password", "delete-generic-password"])

    def test_a_system_without_the_keychain_says_so(self) -> None:
        with mock.patch.object(keychain, "SECURITY", "/nowhere/security"):
            self.assertFalse(keychain.available())
            with self.assertRaisesRegex(keychain.KeychainError, "not available on this system"):
                keychain.read("accounts", "zernio/test")
