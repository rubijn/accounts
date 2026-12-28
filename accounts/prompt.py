"""Typing at the terminal: a secret, hidden and of any length, or a public field, in clear.

`getpass` leaves the terminal in line mode, where a pasted line is cut at 1024 bytes; the prompt of
`security` cuts at 128. Here the terminal is read character by character.
"""
from __future__ import annotations

import os
import re
import sys
import termios

PASTE = re.compile(rb"\x1b\[20[01]~")  # marks a terminal puts around a pasted text


class NotATerminal(Exception):
    """Typing is for a person, in a terminal."""


def field(question: str) -> str:
    """A public value, typed in clear. Empty when nothing is typed."""
    if not sys.stdin.isatty():
        raise NotATerminal("typing a value needs a terminal")
    sys.stderr.write(question)
    sys.stderr.flush()
    return sys.stdin.readline().strip()


def secret(question: str) -> str:
    """The typed line, without its line break. Nothing of what is typed is shown."""
    if not sys.stdin.isatty():
        raise NotATerminal("typing a secret needs a terminal")
    source = sys.stdin.fileno()
    before = termios.tcgetattr(source)
    settings = termios.tcgetattr(source)
    settings[3] &= ~(termios.ECHO | termios.ICANON)
    settings[6][termios.VMIN], settings[6][termios.VTIME] = 1, 0
    typed = bytearray()
    try:
        termios.tcsetattr(source, termios.TCSAFLUSH, settings)
        sys.stderr.write(question)
        sys.stderr.flush()
        done = False
        while not done:
            received = os.read(source, 4096)
            if not received:
                break
            for byte in received:
                if byte in (0x0A, 0x0D, 0x04):  # Enter, or Ctrl-D
                    done = True
                    break
                if byte in (0x7F, 0x08):  # erase
                    del typed[-1:]
                elif byte == 0x15:  # Ctrl-U: erase everything
                    typed.clear()
                else:
                    typed.append(byte)
    finally:
        # The rest of a paste of several lines is thrown away: it must not reach the shell.
        termios.tcsetattr(source, termios.TCSAFLUSH, before)
        sys.stderr.write("\n")
        sys.stderr.flush()
    return PASTE.sub(b"", bytes(typed)).decode("utf-8", "replace")
