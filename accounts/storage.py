"""Where a secret is kept, and how to read it.

Three storages: the keychain item the tool creates (the only one it writes; one item per secret,
account `connection`, or `connection/secret` when the service has several secrets), a keychain item
taken over as it is, and a file taken over as it is. In the last two, the secret is the whole content,
or one field of the JSON object it holds. A storage taken over is never modified.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import keychain

OWN_SERVICE = "accounts"  # keychain service of the items the tool creates


class Unreadable(Exception):
    """The storage exists but cannot be read (damaged file, keychain that refuses)."""


@dataclass(frozen=True)
class InKeychain:
    service: str
    account: str
    field: str | None = None  # None: the secret is the whole item

    @property
    def own(self) -> bool:
        return self.service == OWN_SERVICE

    def describe(self) -> str:
        return f"keychain, service '{self.service}', account '{self.account}'" + (f", field {self.field}" if self.field else "")


@dataclass(frozen=True)
class InFile:
    path: str  # starts with ~/
    field: str | None  # None: the secret is the whole file

    own = False

    def describe(self) -> str:
        return f"file {self.path}" + (f", field {self.field}" if self.field else "")


Storage = InKeychain | InFile


def own(connection: str, secret: str | None = None) -> InKeychain:
    """The item the tool creates. `secret`: its name, when the service has several."""
    return InKeychain(OWN_SERVICE, f"{connection}/{secret}" if secret else connection)


def read(storage: Storage) -> str | None:
    """The value, or None when it is not there."""
    if isinstance(storage, InKeychain):
        try:
            text = keychain.read(storage.service, storage.account)
        except keychain.KeychainError as error:
            raise Unreadable(str(error)) from None
        return _field(text, storage) if text and storage.field else text or None
    try:
        text = Path(storage.path).expanduser().read_text()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as error:
        raise Unreadable(f"{storage.path}: {type(error).__name__}") from None
    if storage.field is None:
        return text if text.strip() else None
    return _field(text, storage)


def _field(text: str, storage: Storage) -> str | None:
    try:
        value = json.loads(text).get(storage.field)
    except (ValueError, AttributeError):
        raise Unreadable(f"{storage.describe()}: not a JSON object") from None
    return value if isinstance(value, str) and value else None
