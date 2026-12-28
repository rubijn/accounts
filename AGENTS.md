# AGENTS.md

Instructions for AI agents that work in this repository. `CLAUDE.md` imports it. What the tool does
and how to use it is in [README.md](README.md); why it is so is in [docs/adr/](docs/adr/).

## Rules

- **This repository is public.** No name of a real account, project or person, no home folder, no
  e-mail address: use `example.com`, `blog`, `me`. `make check` looks for them. A registry never enters it.
- **No secret**, not even in an example or a test. A secret is never shown, never an argument of a
  command, never written in clear in a file. Never ask for one in a conversation: the person types it
  in their own terminal.
- **Never let the output of `accounts get` reach an agent session**: outside a terminal it writes the
  value. Send it to a command that does not show it (`wc -c`), or use `accounts status`.
- Python 3.11, standard library only.
- Work on a branch, then a pull request.

## Where is what

| Path | Role |
| --- | --- |
| `accounts/cli.py`, `accounts/prompt.py` | The commands, and typing at the terminal |
| `accounts/registry.py` | Reads and checks the registry |
| `accounts/editor.py` | Adds an entry to the registry file (ADR 0003) |
| `accounts/storage.py`, `accounts/keychain.py` | Where a secret is kept; the macOS keychain |
| `accounts/services/` | One file per service: secrets, public fields, variables, check, guide |
| `registry.example.toml` | Every form of the registry; a test reads it |
| `tools/check_public.py`, `hooks/pre-commit` | What must not be published |
| `docs/adr/` | The decisions |

## Commands

```bash
make test                                          # every test
make check                                         # nothing private in the tracked files
python3 -m accounts status --offline               # from the clone, without calling any service
```

## Rules of the code

- A storage taken over (`keychain = …`, `file = …`) is read, never written nor deleted. The tool
  writes only the keychain service `accounts` and the registry.
- A check is a read-only call: it publishes nothing and costs nothing. An error message never repeats
  the raw answer of a service nor the output of `security`.
- A test reads no real key: values made up at each run (`tests/helpers.py`), temporary home folder,
  network calls replaced. Only `tests/test_keychain.py` uses the real keychain, under the service
  `accounts-test`.
- `accounts get … --json` is a contract with other programs (README, "Use it from a script or a
  skill"; class `Contract` in `tests/test_cli.py`). A change of it is a new major version.
- A secret that is not typed is named in `obtained` and asked for by `obtain`: the service gives it after
  a person agrees in the browser (`youtube.py`), or it is in a file the person downloaded (`google.py`).
- A new service: a file in `accounts/services/`, its entry in `accounts/services/__init__.py`, its
  cases in `tests/test_services.py`, its row in the README.
