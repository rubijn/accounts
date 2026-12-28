"""The registry: connections, groups, projects. Read from a TOML file and checked as a whole.

The registry holds no secret: names, public identifiers, and the place where each secret is kept.
All errors are given at once, never only the first one.
"""
from __future__ import annotations

import math
import os
import re
import tomllib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import keychain, storage
from .services import SERVICES, Service

CONNECTION_NAME = re.compile(r"([a-z][a-z0-9-]*)/[a-z0-9][a-z0-9._-]*")
SIMPLE_NAME = re.compile(r"[a-z][a-z0-9_-]*")
RESERVED = {"provider", "keychain", "file"}

# What must never be in the registry. The faulty value is never quoted.
PATTERNS = [
    (re.compile(r"-----BEGIN"), "private key"),
    (re.compile(r"^sk[-_][A-Za-z0-9_-]{16,}"), "API key"),
    (re.compile(r"^xox[abposr]-"), "Slack token"),
    (re.compile(r"hooks\.slack\.com/services/"), "Slack webhook"),
    (re.compile(r"^AIza[0-9A-Za-z_-]{20,}"), "Google key"),
    (re.compile(r"^ya29\.|^1//[0-9A-Za-z_-]{20,}"), "Google token"),
    (re.compile(r"^EAA[A-Za-z0-9]{20,}"), "Meta token"),
    (re.compile(r"^gh[pousr]_|^glpat-"), "forge token"),
    (re.compile(r"^eyJ[A-Za-z0-9_-]{10,}\."), "JWT token"),
    (re.compile(r"^[a-z]{4}( [a-z]{4}){3}$"), "app password"),
    (re.compile(r"^[0-9a-f-]{20,}:[0-9a-f]{20,}$"), "API key"),
]
OPAQUE = re.compile(r"[A-Za-z0-9_+/=-]{32,}")


def looks_like_a_secret(text: str) -> str | None:
    """Why this text looks like a secret, or None."""
    for pattern, reason in PATTERNS:
        if pattern.search(text):
            return reason
    if OPAQUE.fullmatch(text) and any(c.isdigit() for c in text) and any(c.isalpha() for c in text):
        entropy = -sum(n / len(text) * math.log2(n / len(text)) for n in Counter(text).values())
        if entropy >= 3.0:
            return "long run of letters and digits"
    return None


@dataclass(frozen=True)
class Connection:
    name: str
    service: Service
    fields: dict[str, object]
    storages: dict[str, storage.Storage]  # name of the secret -> where it is kept

    @property
    def own(self) -> bool:
        """True when the tool itself keeps the secrets of this connection."""
        return all(place.own for place in self.storages.values())


@dataclass(frozen=True)
class Usage:
    name: str
    connection: str
    source: str  # "project", or "group <name>": shown as it is


@dataclass(frozen=True)
class Registry:
    connections: dict[str, Connection] = field(default_factory=dict)
    groups: dict[str, dict[str, str]] = field(default_factory=dict)
    projects: dict[str, dict[str, Usage]] = field(default_factory=dict)  # resolved usages, groups included

    def without_usage(self) -> list[str]:
        used = {u.connection for usages in self.projects.values() for u in usages.values()}
        return [name for name in self.connections if name not in used]


class InvalidRegistry(Exception):
    def __init__(self, errors: list[str]):
        super().__init__(f"{len(errors)} error(s) in the registry")
        self.errors = errors


class NoRegistry(Exception):
    """There is no registry file yet."""

    def __init__(self, path: Path):
        super().__init__(f"no registry yet ({path}); 'accounts connect <service>/<name>' creates it")


def default_path() -> Path:
    """$ACCOUNTS_REGISTRY, or accounts/registry.toml under $AI_CONFIG_HOME, or under ~/.config/ai."""
    named = os.environ.get("ACCOUNTS_REGISTRY")
    if named:
        return Path(named).expanduser()
    return Path(os.environ.get("AI_CONFIG_HOME") or "~/.config/ai").expanduser() / "accounts" / "registry.toml"


def load(path: Path | None = None) -> Registry:
    path = path or default_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise NoRegistry(path) from None
    except (OSError, UnicodeError) as error:
        raise InvalidRegistry([f"cannot read {path}: {type(error).__name__}"]) from None
    return parse(text)[0]


def parse(text: str) -> tuple[Registry, dict]:
    """The registry and the raw tables of this text. Raises InvalidRegistry with every error."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise InvalidRegistry([f"invalid TOML: {error}"]) from None
    registry, errors = check(data)
    if errors:
        raise InvalidRegistry(errors)
    return registry, data


def check(data: dict) -> tuple[Registry, list[str]]:
    """The registry and the list of all its errors (empty when it is good)."""
    errors: list[str] = []
    for key in data:
        if key not in ("connection", "group", "project"):
            errors.append(f"unknown section: [{key}] (expected: connection, group, project)")
    _look_for_secrets(data, "", errors)

    connections: dict[str, Connection] = {}
    for name, table in _tables(data, "connection", errors):
        connection = _connection(name, table, errors)
        if connection:
            connections[name] = connection

    groups: dict[str, dict[str, str]] = {}
    for name, table in _tables(data, "group", errors):
        where = f"group.{name}"
        if not SIMPLE_NAME.fullmatch(name):
            errors.append(f"{where}: invalid name (lowercase letters, digits, hyphens)")
        groups[name] = _usages(where, table, data.get("connection", {}), errors)

    projects: dict[str, dict[str, Usage]] = {}
    for name, table in _tables(data, "project", errors):
        where = f"project.{name}"
        if not SIMPLE_NAME.fullmatch(name):
            errors.append(f"{where}: invalid name (lowercase letters, digits, hyphens)")
        table = dict(table)
        taken = table.pop("groups", [])
        if not isinstance(taken, list) or not all(isinstance(g, str) for g in taken):
            errors.append(f"{where}.groups: expected a list of group names")
            taken = []
        usages = {u: Usage(u, c, "project") for u, c in _usages(where, table, data.get("connection", {}), errors).items()}
        given_by: dict[str, str] = {}
        for group in taken:
            if group not in groups:
                errors.append(f"{where}.groups: unknown group '{group}'")
                continue
            for usage, connection_name in groups[group].items():
                if usage in usages and usages[usage].source == "project":
                    continue  # the usage the project declares wins over the one of a group
                if usage in given_by:
                    errors.append(f"{where}: the usage '{usage}' is given by two groups, '{given_by[usage]}' and '{group}'; "
                                  f"the project must declare its own")
                    continue
                given_by[usage] = group
                usages[usage] = Usage(usage, connection_name, f"group {group}")
        _check_variables(where, usages, connections, errors)
        projects[name] = usages

    return Registry(connections, groups, projects), errors


def _tables(data: dict, section: str, errors: list[str]) -> Iterator[tuple[str, dict]]:
    tables = data.get(section, {})
    if not isinstance(tables, dict):
        errors.append(f"[{section}]: expected tables")
        return
    for name, table in tables.items():
        if isinstance(table, dict):
            yield name, table
        else:
            errors.append(f"{section}.{name}: expected a table")


def _look_for_secrets(value: object, where: str, errors: list[str]) -> None:
    if isinstance(value, dict):
        for key, content in value.items():
            _look_for_secrets(content, f"{where}.{key}" if where else str(key), errors)
    elif isinstance(value, list):
        for content in value:
            _look_for_secrets(content, where, errors)
    elif isinstance(value, str):
        reason = looks_like_a_secret(value)
        if reason:
            errors.append(f"{where}: the value looks like a secret ({reason}); a secret never goes in the registry")


def _usages(where: str, table: dict, declared: object, errors: list[str]) -> dict[str, str]:
    usages: dict[str, str] = {}
    for usage, connection in table.items():
        if not SIMPLE_NAME.fullmatch(usage) or usage == "groups":
            errors.append(f"{where}.{usage}: invalid usage name (lowercase letters, digits, hyphens)")
        elif not isinstance(connection, str):
            errors.append(f"{where}.{usage}: expected the name of a connection")
        elif not isinstance(declared, dict) or connection not in declared:
            errors.append(f"{where}.{usage}: unknown connection '{connection}'")
        else:
            usages[usage] = connection
    return usages


def _check_variables(where: str, usages: dict[str, Usage], connections: dict[str, Connection], errors: list[str]) -> None:
    """Two different connections cannot give the same variable to one project."""
    given_by: dict[str, Usage] = {}
    for usage in usages.values():
        connection = connections.get(usage.connection)
        for variable in connection.service.env if connection else ():
            other = given_by.setdefault(variable, usage)
            if other.connection != usage.connection:
                errors.append(f"{where}: the variable {variable} would be given by two connections, '{other.connection}' "
                              f"(usage {other.name}) and '{usage.connection}' (usage {usage.name})")


def _connection(name: str, table: dict, errors: list[str]) -> Connection | None:
    where = f'connection."{name}"'
    before = len(errors)
    shape = CONNECTION_NAME.fullmatch(name)
    if not shape:
        errors.append(f"{where}: invalid name, expected 'service/name' in lowercase")
    provider = table.get("provider")
    service = SERVICES.get(provider) if isinstance(provider, str) else None
    if service is None:
        errors.append(f"{where}.provider: unknown service '{provider}' (known: {', '.join(sorted(SERVICES))})")
        return None
    if shape and shape[1] != service.name:
        errors.append(f"{where}: the name must start with its service, '{service.name}/'")

    fields: dict[str, object] = {}
    for key, value in table.items():
        if key in RESERVED:
            continue
        if key not in service.fields:
            allowed = ", ".join(service.fields) or "none"
            errors.append(f"{where}.{key}: unexpected field for the service {service.name} (public fields allowed: {allowed})")
        elif key in service.lists:
            if isinstance(value, list) and all(isinstance(v, str) for v in value):
                fields[key] = value
            else:
                errors.append(f"{where}.{key}: expected a list of strings")
        elif isinstance(value, str) and value:
            fields[key] = value
        else:
            errors.append(f"{where}.{key}: expected a string")
    for key in service.required:
        if key not in table:
            errors.append(f"{where}: the field '{key}' is required for the service {service.name}")

    storages = _storages(where, name, service, table, errors)
    if len(errors) > before:
        return None
    return Connection(name, service, fields, storages)


def _storages(where: str, name: str, service: Service, table: dict, errors: list[str]) -> dict[str, storage.Storage]:
    if "keychain" in table and "file" in table:
        errors.append(f"{where}: 'keychain' and 'file' together; a secret has one storage")
        return {}
    kind = "keychain" if "keychain" in table else "file" if "file" in table else None
    if kind is None:
        if len(service.secrets) == 1:
            return {service.secrets[0]: storage.own(name)}
        return {secret: storage.own(name, secret) for secret in service.secrets}
    declared = table[kind]
    simple_keys = {"service", "account", "field"} if kind == "keychain" else {"path", "field"}
    if not isinstance(declared, dict) or not declared:
        errors.append(f"{where}.{kind}: expected a table")
        return {}
    if set(declared) <= simple_keys:  # simple form: the storage of the only secret
        if len(service.secrets) != 1:
            errors.append(f"{where}.{kind}: the service {service.name} has several secrets; expected one table per secret "
                          f"({', '.join(service.secrets)})")
            return {}
        declared = {service.secrets[0]: declared}
        prefix = f"{where}.{kind}"
    else:
        prefix = None
        for secret in declared:
            if secret not in service.secrets:
                errors.append(f"{where}.{kind}.{secret}: unknown secret for the service {service.name} "
                              f"(expected: {', '.join(service.secrets)})")
        for secret in service.secrets:
            if secret not in declared:
                errors.append(f"{where}.{kind}: storage missing for the secret '{secret}'")
    storages: dict[str, storage.Storage] = {}
    for secret, place in declared.items():
        if secret not in service.secrets:
            continue
        here = prefix or f"{where}.{kind}.{secret}"
        found = _in_keychain(here, place, errors) if kind == "keychain" else _in_file(here, place, errors)
        if found:
            storages[secret] = found
    return storages


def _in_keychain(where: str, place: object, errors: list[str]) -> storage.InKeychain | None:
    if not isinstance(place, dict) or not {"service", "account"} <= set(place) <= {"service", "account", "field"}:
        errors.append(f"{where}: expected {{ service = \"…\", account = \"…\" }}, and field = \"…\" when the item holds a JSON object")
        return None
    service, account, name = place["service"], place["account"], place.get("field")
    if not all(isinstance(v, str) and keychain.NAME.fullmatch(v) for v in (service, account)):
        errors.append(f"{where}: invalid keychain service or account")
        return None
    if service == storage.OWN_SERVICE:
        errors.append(f"{where}: '{storage.OWN_SERVICE}' is the service of the items the tool creates; "
                      f"for that storage, declare nothing")
        return None
    if name is not None and not (isinstance(name, str) and name):
        errors.append(f"{where}.field: expected a field name")
        return None
    return storage.InKeychain(service, account, name)


def _in_file(where: str, place: object, errors: list[str]) -> storage.InFile | None:
    if not isinstance(place, dict) or "path" not in place or not set(place) <= {"path", "field"}:
        errors.append(f"{where}: expected {{ path = \"~/…\", field = \"…\" }} (without field: the whole file)")
        return None
    path, name = place["path"], place.get("field")
    if not isinstance(path, str) or not path.startswith("~/") or ".." in Path(path).parts:
        errors.append(f"{where}.path: expected a path that starts with ~/ and has no '..'")
        return None
    if name is not None and not (isinstance(name, str) and name):
        errors.append(f"{where}.field: expected a field name")
        return None
    return storage.InFile(path, name)
