"""Add an entry to the registry file, one at a time (docs/adr/0003).

The standard library reads TOML and does not write it. So the tool never rewrites the file: it adds
a few lines of text, and comments and layout stay. Before the file is replaced, the new text is
parsed and compared with what was expected; on any difference, nothing changes.
"""
from __future__ import annotations

import contextlib
import copy
import fcntl
import json
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path

from . import registry

HEADER = """\
# Registry of the command `accounts`: connections, groups, projects.
# It holds no secret, only names, public identifiers and where each secret is kept.
# The command adds entries; you can also edit this file. Check it with: accounts registry
"""


class CannotEdit(Exception):
    """The entry was not added; the file is as it was."""


def connection_text(name: str, provider: str, fields: Mapping[str, object]) -> str:
    lines = [f"[connection.{_string(name)}]", f"provider = {_string(provider)}"]
    for key, value in fields.items():
        lines.append(f"{key} = " + (f"[{', '.join(map(_string, value))}]" if isinstance(value, list) else _string(str(value))))
    return "\n".join(lines) + "\n"


def with_connection(text: str, name: str, provider: str, fields: Mapping[str, object]) -> str:
    """The text of the registry with one more connection."""
    expected = _data(text)
    expected.setdefault("connection", {})[name] = {"provider": provider, **fields}
    return _checked(_append(text, connection_text(name, provider, fields)), expected)


def with_usage(text: str, project: str, usage: str, connection: str) -> str:
    """The text of the registry where the project uses the connection. A new project gets its table."""
    line = f"{usage} = {_string(connection)}"
    expected = _data(text)
    known = project in expected.get("project", {})
    expected.setdefault("project", {}).setdefault(project, {})[usage] = connection
    if not known:
        return _checked(_append(text, f"[project.{project}]\n{line}\n"), expected)
    lines = text.splitlines()
    quoted = re.escape(project)
    title = re.compile(rf"""\s*\[\s*project\s*\.\s*(?:{quoted}|"{quoted}"|'{quoted}')\s*\]\s*(?:#.*)?""")
    start = next((i for i, content in enumerate(lines) if title.fullmatch(content)), None)
    if start is None:
        raise CannotEdit(f"the table [project.{project}] was not found in the file; add this line to it by hand: {line}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
        end -= 1  # blank lines and comments before the next table belong to that table
    return _checked("\n".join([*lines[:end], line, *lines[end:]]) + "\n", expected)


@contextlib.contextmanager
def locked(path: Path) -> Iterator[Path]:
    """Hold the registry for one change. Gives the real file: a link stays a link."""
    real = path.resolve()
    if not real.parent.is_dir():
        real.parent.mkdir(parents=True, exist_ok=True)
        real.parent.chmod(0o700)
    with open(real.parent / f".{real.name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield real


def read(path: Path) -> str:
    """The text of the registry; its header alone when there is no file yet."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return HEADER


def save(path: Path, text: str) -> None:
    """Replace the file in one step, mode 600. The version before stays beside it, in `<name>.bak`."""
    if path.exists():
        _put(path.with_name(path.name + ".bak"), path.read_bytes())
    _put(path, text.encode())


def _put(path: Path, content: bytes) -> None:
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # created with mode 600
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


def _string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def _append(text: str, block: str) -> str:
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + block


def _data(text: str) -> dict:
    return copy.deepcopy(registry.parse(text)[1])


def _checked(text: str, expected: dict) -> str:
    if registry.parse(text)[1] != expected:  # parse also refuses what breaks a rule of the registry
        raise CannotEdit("the file cannot be changed safely by the command; edit it by hand")
    return text
