"""The macOS keychain: write, read and delete one secret.

Everything goes through `/usr/bin/security`: items it created are read back without a window that
asks for permission.

A secret is written without ever being an argument, and is never cut short (docs/adr/0001):

- the value is not a command argument, which other programs could see: it goes through the
  standard input of `security -i`, which reads its commands line by line;
- `security -i` reads lines of 4096 characters at most, and would run the rest of a longer line as
  another command: a value that does not fit is refused before anything is sent;
- after the write, the value is read back and compared: a difference deletes the item and raises.
"""
from __future__ import annotations

import hmac
import os
import re
import subprocess

SECURITY = "/usr/bin/security"
MAX_LINE = 4000  # under the measured limit of 4096 characters, line break included
NOT_FOUND = 44  # exit code of `security` when the item does not exist
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._@/+-]{0,127}")


class KeychainError(Exception):
    """The keychain refused, or the request cannot be made safely."""


def available() -> bool:
    return os.access(SECURITY, os.X_OK)


def _run(arguments: list[str], line: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([SECURITY, *arguments], input=line, capture_output=True, text=True)
    except OSError:
        raise KeychainError("the macOS keychain is not available on this system") from None


def _name(text: str, what: str) -> str:
    if not NAME.fullmatch(text):
        raise KeychainError(f"invalid keychain {what}: letters, digits and . _ @ / + - only")
    return text


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def read(service: str, account: str) -> str | None:
    """The value of the item, or None when it does not exist."""
    done = _run(["find-generic-password", "-s", _name(service, "service"), "-a", _name(account, "account"), "-w"])
    if done.returncode == NOT_FOUND:
        return None
    if done.returncode != 0:
        raise KeychainError(f"cannot read the keychain item '{service}' (exit code {done.returncode})")
    return done.stdout.removesuffix("\n")


def write(service: str, account: str, value: str, label: str = "") -> None:
    """Create or replace the item, then prove that the value read back is the value given."""
    if not value:
        raise KeychainError("empty value")
    if not all(" " <= c <= "~" for c in value):
        raise KeychainError("the value has a character outside printable ASCII (line break, accented letter…): refused")
    line = (f"add-generic-password -U -s {_quote(_name(service, 'service'))} -a {_quote(_name(account, 'account'))}"
            f" -l {_quote(_name(label or service, 'label'))} -w {_quote(value)}\n")
    if len(line) > MAX_LINE:
        raise KeychainError(f"value too long for the keychain: {len(value)} characters, "
                            f"the line would be {len(line)} of {MAX_LINE} allowed")
    done = _run(["-i"], line)
    # The output of `security` is never repeated in a message: it may quote the line it received.
    if done.returncode != 0:
        raise KeychainError(f"the keychain refused to write '{service}' (exit code {done.returncode})")
    back = read(service, account)
    if back is None or not hmac.compare_digest(back.encode(), value.encode()):
        delete(service, account)
        raise KeychainError(f"the value read back from '{service}' differs from the value given: item removed")


def delete(service: str, account: str) -> bool:
    """Delete the item. False when it did not exist."""
    done = _run(["delete-generic-password", "-s", _name(service, "service"), "-a", _name(account, "account")])
    if done.returncode == NOT_FOUND:
        return False
    if done.returncode != 0:
        raise KeychainError(f"cannot delete the keychain item '{service}' (exit code {done.returncode})")
    return True
