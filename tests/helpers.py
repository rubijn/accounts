"""What several tests share. No real key: the values are made up at each run."""
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def fake(length: int = 40) -> str:
    return ("fake-" + secrets.token_hex(length))[:length]


class WithHome(unittest.TestCase):
    """A temporary home folder and registry: nothing of the real machine is read."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.registry_file = self.home / ".config" / "ai" / "accounts" / "registry.toml"
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("ACCOUNTS_REGISTRY", "AI_CONFIG_HOME"):
            os.environ.pop(name, None)

    def registry(self, text: str) -> None:
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        self.registry_file.write_text(text)

    def secret_in_file(self, path: str, **fields: str) -> None:
        file = self.home / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(fields))
