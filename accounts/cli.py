"""The command `accounts`: status, run, get, connect, use, registry."""
from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from concurrent.futures import ThreadPoolExecutor

from . import editor, keychain, prompt, registry, storage
from .registry import Connection, Registry
from .services import SERVICES, base

MISSING, PRESENT, UNVERIFIED = "missing", "present", "unverified"
FAILURES = (base.REFUSED, base.ERROR, MISSING)


def _say(text: str) -> None:
    print(f"accounts: {text}", file=sys.stderr)


# ---------- the secrets of a connection ----------

def secrets_of(connection: Connection) -> tuple[dict[str, str], list[str]]:
    """The secrets found, and the names of those that are missing."""
    found, missing = {}, []
    for name, place in connection.storages.items():
        value = storage.read(place)
        if value is None:
            missing.append(name)
        else:
            found[name] = value
    return found, missing


def _without_secrets(text: str, secrets: dict[str, str]) -> str:
    for value in secrets.values():
        text = text.replace(value, "…")
    return text


def check(connection: Connection, network: bool = True, secrets: dict[str, str] | None = None) -> base.Result:
    """The state of a connection. With `secrets`, checks these values and not the stored ones."""
    if secrets is None:
        try:
            secrets, missing = secrets_of(connection)
        except storage.Unreadable as error:
            return base.Result(base.ERROR, f"storage unreadable: {error}")
        if missing:
            return base.Result(MISSING, "" if len(connection.storages) == 1 else "missing: " + ", ".join(missing))
    if not network:
        return base.Result(PRESENT)
    if connection.service.check is None:
        return base.Result(UNVERIFIED, f"no check yet for {connection.service.name}")
    try:
        result = connection.service.check(connection.fields, secrets)
    except base.Unreachable:
        return base.Result(base.ERROR, "service unreachable")
    except Exception as error:  # a check that breaks must neither stop the others nor quote a secret
        return base.Result(base.ERROR, f"check failed ({type(error).__name__})")
    return base.Result(result.state, _without_secrets(result.detail, secrets), result.can, result.expires)


# ---------- status ----------

def _table(titles: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(row[i]) for row in [titles, *rows]) for i in range(len(titles))]
    return "\n".join("  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in [titles, *rows])


def _can(result: base.Result) -> str:
    """What the connection can do, with the detail of the service in brackets."""
    can = ", ".join(result.can)
    return f"{can} ({result.detail})" if can and result.detail else can or result.detail


def _cells(result: base.Result) -> list[str]:
    return [result.state, _can(result) or "–", result.expires or "–"]


def _known_project(declared: Registry, name: str) -> bool:
    if name in declared.projects:
        return True
    _say(f"unknown project '{name}' (known: {', '.join(declared.projects) or 'none'})")
    return False


def cmd_status(declared: Registry, args: argparse.Namespace) -> int:
    if args.project and not _known_project(declared, args.project):
        return 2
    projects = [args.project] if args.project else list(declared.projects)
    to_check = {u.connection for p in projects for u in declared.projects[p].values()}
    unused = [] if args.project else declared.without_usage()
    to_check.update(unused)
    with ThreadPoolExecutor(max_workers=8) as threads:
        states = dict(zip(to_check, threads.map(lambda name: check(declared.connections[name], network=not args.offline), to_check)))
    blocks = []
    for project in projects:
        rows = [[u.name, u.connection, u.source, *_cells(states[u.connection])] for u in declared.projects[project].values()]
        blocks.append(f"{project}\n" + _table(["Usage", "Connection", "Source", "State", "Can do", "Expires"], rows))
    if unused:
        rows = [[name, *_cells(states[name])] for name in unused]
        blocks.append("Connections without a usage\n" + _table(["Connection", "State", "Can do", "Expires"], rows))
    print("\n\n".join(blocks))
    return 1 if any(result.state in FAILURES for result in states.values()) else 0


# ---------- run ----------

def variables_of(connection: Connection) -> tuple[dict[str, str], list[str]]:
    """The variables of a connection, and the names of those whose secret is missing."""
    if not connection.service.env:
        return {}, []
    secrets, missing = secrets_of(connection)
    variables: dict[str, str] = {}
    absent: list[str] = []
    for variable, source in connection.service.env.items():
        if source in missing:
            absent.append(variable)
        elif source in secrets:
            variables[variable] = secrets[source]
        elif source in connection.fields:
            variables[variable] = str(connection.fields[source])
    return variables, absent


def environment(declared: Registry, project: str) -> tuple[dict[str, str], list[str]]:
    """The variables to give to a command of the project, and what could not be given."""
    variables: dict[str, str] = {}
    gaps: list[str] = []
    for name in dict.fromkeys(u.connection for u in declared.projects[project].values()):
        given, absent = variables_of(declared.connections[name])
        variables.update(given)
        gaps += [f"{name} is missing: {variable} is not given" for variable in absent]
    return variables, gaps


def cmd_run(declared: Registry, args: argparse.Namespace) -> int:
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        _say("nothing to run: accounts run <project> -- <command>")
        return 2
    if not _known_project(declared, args.project):
        return 2
    try:
        variables, gaps = environment(declared, args.project)
    except storage.Unreadable as error:
        _say(f"storage unreadable: {error}")
        return 2
    for gap in gaps:
        _say(gap)
    if gaps and args.strict:
        return 2
    try:
        os.execvpe(command[0], command, {**os.environ, **variables})
    except OSError as error:
        _say(f"cannot run {command[0]}: {error.strerror}")
        return 127


# ---------- get ----------

def cmd_get(declared: Registry, args: argparse.Namespace) -> int:
    if sys.stdout.isatty():
        _say("refusing to write a secret to a terminal; use 'accounts run', or $(accounts get …) in a script")
        return 2
    connection = declared.connections.get(args.connection)
    if connection is None:
        _say(f"unknown connection '{args.connection}' (known: {', '.join(declared.connections) or 'none'})")
        return 2
    if args.json:
        return _get_json(connection, args)
    names = connection.service.secrets
    secret = args.secret or (names[0] if len(names) == 1 else None)
    if secret not in names:
        _say(f"{connection.name} has the secrets: {', '.join(names)}; name one")
        return 2
    try:
        value = storage.read(connection.storages[secret])
    except storage.Unreadable as error:
        _say(f"storage unreadable: {error}")
        return 1
    if value is None:
        _say(f"{connection.name} is missing ({connection.storages[secret].describe()})")
        return 1
    sys.stdout.write(value)
    return 0


def _get_json(connection: Connection, args: argparse.Namespace) -> int:
    """Every variable of a connection in one JSON object: what a script that `run` did not start reads."""
    if args.secret:
        _say("--json gives every variable of the connection: do not name a secret")
        return 2
    if not connection.service.env:
        _say(f"the service {connection.service.name} gives no variable yet")
        return 2
    try:
        variables, absent = variables_of(connection)
    except storage.Unreadable as error:
        _say(f"storage unreadable: {error}")
        return 1
    if absent:  # nothing rather than a half: the caller must not mix two sources
        _say(f"{connection.name} is missing: {', '.join(absent)} not given")
        return 1
    sys.stdout.write(json.dumps(variables))
    return 0


# ---------- connect ----------

def _show(name: str, guide: base.Guide) -> None:
    print(f"Setup of {name}. These steps were last followed on {guide.followed}: a console changes, "
          f"say so when a step differs.", file=sys.stderr)
    if guide.page:
        print(f"  The page: {guide.page}", file=sys.stderr)
        if sys.stdin.isatty():  # a person is there: the page opens; otherwise its address is enough
            try:
                webbrowser.open(guide.page)
            except (webbrowser.Error, OSError):
                pass
    for number, step in enumerate(guide.steps, 1):
        print(f"  {number}. {step}", file=sys.stderr)


def _ask_fields(service: base.Service) -> dict[str, object]:
    fields: dict[str, object] = {}
    for name in service.fields:
        hint = ("; several: separate them with commas" if name in service.lists else "") + \
               ("" if name in service.required else "; optional, Enter to skip")
        typed = prompt.field(f"{name} (public{hint}): ")
        if name in service.lists:
            typed = [part.strip() for part in typed.split(",") if part.strip()]
        if typed:
            fields[name] = typed
    return fields


def _declare(declared: Registry, name: str) -> Connection | None:
    """A connection the registry does not have yet, from the public fields a person types.
    Nothing is written here: the registry changes once the key is stored."""
    shape = registry.CONNECTION_NAME.fullmatch(name)
    service = SERVICES.get(shape[1]) if shape else None
    if service is None:
        _say(f"cannot create '{name}': expected <service>/<name>, with a service among {', '.join(sorted(SERVICES))}")
        return None
    if service.check is None:
        _say(f"the service {service.name} has no guided input yet")
        return None
    print(f"{name} is new.", file=sys.stderr)
    if service.guide:
        _show(name, service.guide(name, {}))
    fields = _ask_fields(service)
    alone, errors = registry.check({"connection": {name: {"provider": service.name, **fields}}})
    for error in errors:
        _say(error)
    return None if errors else alone.connections[name]


def _write_connection(connection: Connection) -> bool:
    try:
        with editor.locked(registry.default_path()) as path:
            text = editor.read(path)
            editor.save(path, editor.with_connection(text, connection.name, connection.service.name, connection.fields))
    except (editor.CannotEdit, registry.InvalidRegistry, OSError) as error:
        for line in getattr(error, "errors", [str(error)]):
            _say(line)
        _say(f"the secret is stored, but the registry was not changed; add this to {registry.default_path()}:")
        print(editor.connection_text(connection.name, connection.service.name, connection.fields), file=sys.stderr)
        return False
    print(f"{connection.name}: added to {path}")
    return True


def cmd_connect(declared: Registry, args: argparse.Namespace) -> int:
    try:
        return _connect(declared, args.connection)
    except prompt.NotATerminal as error:
        _say(f"{error}: run this command yourself, in your own terminal")
        return 2


def _connect(declared: Registry, name: str) -> int:
    if not keychain.available():
        _say("a key is stored in the macOS keychain, which this system does not have; "
             "keep it in a JSON file and declare that file in the registry (see the README)")
        return 2
    connection = declared.connections.get(name)
    new = connection is None
    if new:
        connection = _declare(declared, name)
        if connection is None:
            return 2
    service = connection.service
    if not connection.own:
        where = "; ".join(place.describe() for place in connection.storages.values())
        _say(f"{name} is taken over from a storage the tool does not modify ({where})")
        return 2
    if service.check is None:
        _say(f"the service {service.name} has no guided input yet")
        return 2
    if service.guide:
        guide = service.guide(name, connection.fields)
        if not guide.ready:
            if not new:  # for a new connection, these steps were just shown
                _show(name, guide)
                _say(f"then complete [connection.\"{name}\"] in the registry and run this command again")
            else:
                _say("a field above is still needed: nothing changed, run this command again when you have it")
            return 1
        _show(name, guide)
    elif service.page:
        print(f"Create the key here: {service.page}", file=sys.stderr)
    values: dict[str, str] = {}
    for secret in service.secrets:
        if secret in service.obtained:
            continue
        values[secret] = prompt.secret(f"{secret} of {name} (what you type stays hidden): ").strip()
        if not values[secret]:
            _say("nothing typed, nothing changed")
            return 1
    if service.obtain:
        try:
            values.update(service.obtain(connection.fields, values))
        except base.NotObtained as error:
            _say(f"{error}: nothing is stored")
            return 1
        except base.Unreachable:
            _say(f"{service.name} is unreachable: nothing is stored")
            return 1
    result = check(connection, secrets=values)
    if result.state == base.REFUSED:
        _say(f"{name} refused by {service.name} ({result.detail}): nothing is stored")
        return 1
    for secret, value in values.items():
        place = connection.storages[secret]
        label = f"accounts {name}" + (f" {secret}" if len(values) > 1 else "")
        try:
            keychain.write(place.service, place.account, value, label=label)
        except keychain.KeychainError as error:
            _say(str(error))
            return 1
        print(f"{name}: {secret} stored ({place.describe()})")
    if new and not _write_connection(connection):
        return 1
    if result.state != base.OK:
        print(f"{name}: not checked ({result.detail}); run 'accounts status' again")
        return 1
    print(f"{name}: checked" + (f", can do: {_can(result)}" if _can(result) else "")
          + (f", expires: {result.expires}" if result.expires else ""))
    return 0


# ---------- use ----------

def cmd_use(declared: Registry, args: argparse.Namespace) -> int:
    for name in (args.project, args.usage):
        if not registry.SIMPLE_NAME.fullmatch(name) or name == "groups":
            _say(f"invalid name '{name}' (lowercase letters, digits, hyphens)")
            return 2
    if args.connection not in declared.connections:
        _say(f"unknown connection '{args.connection}'; create it first: accounts connect {args.connection}")
        return 2
    try:
        with editor.locked(registry.default_path()) as path:
            text = editor.read(path)
            now = registry.parse(text)[0].projects.get(args.project, {}).get(args.usage)
            if now and now.source == "project":
                if now.connection == args.connection:
                    print(f"{args.project}: {args.usage} already uses {args.connection}")
                    return 0
                _say(f"{args.project} already uses {now.connection} for {args.usage}; to change it, edit {path}")
                return 1
            editor.save(path, editor.with_usage(text, args.project, args.usage, args.connection))
    except (editor.CannotEdit, registry.InvalidRegistry, OSError) as error:
        for line in getattr(error, "errors", [str(error)]):
            _say(line)
        _say("nothing changed")
        return 1
    print(f"{args.project}: {args.usage} uses {args.connection}")
    return 0


# ---------- registry ----------

def cmd_registry(declared: Registry, args: argparse.Namespace) -> int:
    def count(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"
    print(f"{registry.default_path()}: {count(len(declared.connections), 'connection')}, "
          f"{count(len(declared.groups), 'group')}, {count(len(declared.projects), 'project')}, no error")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="accounts", description="The accounts, apps and API keys of your projects.")
    commands = parser.add_subparsers(required=True, metavar="command")

    status = commands.add_parser("status", help="what a project uses, and whether it works")
    status.add_argument("project", nargs="?", help="one project; without it, all of them, then the connections without a usage")
    status.add_argument("--offline", action="store_true", help="only say whether each secret is there, without calling any service")
    status.set_defaults(action=cmd_status)

    run = commands.add_parser("run", help="run a command with the keys of a project, as environment variables")
    run.add_argument("--strict", action="store_true", help="run nothing when a secret is missing")
    run.add_argument("project")
    run.add_argument("command", nargs=argparse.REMAINDER, metavar="-- command", help="the command to run, after --")
    run.set_defaults(action=cmd_run)

    get = commands.add_parser("get", help="write a secret to the standard output, never to a terminal")
    get.add_argument("connection")
    get.add_argument("secret", nargs="?", help="the name of the secret, when the connection has several")
    get.add_argument("--json", action="store_true", help="every variable of the connection, named as 'run' names them, in one JSON object")
    get.set_defaults(action=cmd_get)

    connect = commands.add_parser("connect", help="set up a connection: guided, typed hidden, checked, stored in the keychain, "
                                                  "and added to the registry when it is new")
    connect.add_argument("connection", help="<service>/<name>")
    connect.set_defaults(action=cmd_connect, creates=True)

    use = commands.add_parser("use", help="declare in the registry that a project uses a connection")
    use.add_argument("project")
    use.add_argument("usage", help="what the project needs it for: mail, images, publish…")
    use.add_argument("connection")
    use.set_defaults(action=cmd_use, creates=True)

    commands.add_parser("registry", help="check the registry and say where it is").set_defaults(action=cmd_registry)

    args = parser.parse_args(argv)
    try:
        declared = registry.load()
    except registry.NoRegistry as none_yet:
        if not getattr(args, "creates", False):
            _say(str(none_yet))
            return 2
        declared = Registry()
    except registry.InvalidRegistry as invalid:
        for error in invalid.errors:
            _say(error)
        return 1  # not 2: a script must not take a broken registry for a connection it does not have
    return args.action(declared, args)
