"""Hidden typing, in a pseudo-terminal: a line much longer than 1024 bytes arrives whole."""
import hashlib
import os
import pty
import secrets
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHILD = "import hashlib; from accounts import prompt; v = prompt.secret('secret: '); print(len(v), hashlib.sha256(v.encode()).hexdigest())"


class Prompt(unittest.TestCase):
    def type(self, typed: bytes) -> tuple[str, bytes]:
        master, slave = pty.openpty()
        child = subprocess.Popen([sys.executable, "-c", CHILD], stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT)
        os.close(slave)
        try:
            self.assertEqual(child.stderr.read(len("secret: ")), b"secret: ")  # the terminal is ready
            for start in range(0, len(typed), 512):
                os.write(master, typed[start:start + 512])
            output, error = child.communicate(timeout=20)
            echo = b""
            os.set_blocking(master, False)
            try:
                echo = os.read(master, 65536)
            except OSError:
                pass
        finally:
            os.close(master)
            child.kill()
        return output.decode().strip(), echo + error

    def test_a_long_line_arrives_whole_and_nothing_is_shown(self) -> None:
        value = secrets.token_hex(2500)  # 5000 characters
        output, shown = self.type(value.encode() + b"\n")
        self.assertEqual(output, f"5000 {hashlib.sha256(value.encode()).hexdigest()}")
        self.assertNotIn(value[:40].encode(), shown)

    def test_erasing_and_paste_marks(self) -> None:
        output, _ = self.type(b"\x1b[200~abcx\x7fd\x1b[201~\r")
        self.assertEqual(output, f"4 {hashlib.sha256(b'abcd').hexdigest()}")

    def test_without_a_terminal(self) -> None:
        for call in ("secret", "field"):
            child = subprocess.run([sys.executable, "-c", CHILD.replace("prompt.secret", f"prompt.{call}")],
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, cwd=ROOT)
            self.assertIn("NotATerminal", child.stderr)
