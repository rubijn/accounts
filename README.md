# accounts

One command for the accounts, apps and API keys of your projects.

Declare each key once. `accounts` guides you to create it, checks that it works, keeps it in the
macOS keychain, tells you what each project uses, and gives the keys to your scripts, so that no
script holds one.

```console
$ accounts status blog
blog
  Usage      Connection     Source          State    Can do                    Expires
  publish    zernio/blog    project         ok       instagram, tiktok         –
  instagram  meta/blog      project         ok       publish                   never
  mail       gmail/blog     project         refused  address or app password refused  –
  llm        anthropic/me   group creation  ok       –                         –
```

This is a personal tool, published because the skills of
[scouting-marketplace](https://github.com/rubijn/scouting-marketplace) can use it. Issues are welcome;
no support is promised.

## Install

You need Python 3.11 or newer. There is no other dependency.

```bash
uv tool install git+https://github.com/rubijn/accounts     # or: pipx install git+https://github.com/rubijn/accounts
```

From a clone: `make install` links the command into `~/.local/bin`.

| System | What works |
| --- | --- |
| macOS | Everything |
| Linux | `status`, `run`, `get`, `use` and `registry`, with keys kept in JSON files; the tests run there, the author does not use it. `connect` needs the macOS keychain |
| Windows | Not supported |

## First key

```bash
accounts connect anthropic/me        # asks for the key, hidden; checks it; stores it; declares it
accounts use blog llm anthropic/me   # the project "blog" uses it, as its "llm"
accounts status blog
accounts run blog -- python3 write.py        # the keys of the project, as variables, for this command only
```

A connection is named `<service>/<name>`: the name is yours, and one service can have several.

## Commands

| Command | What it does |
| --- | --- |
| `accounts status [project] [--offline]` | What each project uses, and whether it works. Exit code 1 when a key is refused, missing or cannot be checked |
| `accounts connect <service>/<name>` | Sets up a connection: guide, hidden typing, check, storage. A new one is added to the registry; a refused key changes nothing |
| `accounts use <project> <usage> <connection>` | Declares that a project uses a connection |
| `accounts run [--strict] <project> -- <command>` | Runs the command with the keys of the project as environment variables. `--strict`: not at all when a key is missing |
| `accounts get <connection> [secret]` | Writes one secret to the standard output; refuses a terminal |
| `accounts get <connection> --json` | Writes every variable of the connection, for a script (see below) |
| `accounts registry` | Checks the registry and says where it is |

## Services

| Service | Variables | How it is checked, read-only |
| --- | --- | --- |
| `anthropic` | `ANTHROPIC_API_KEY` | list of models |
| `bluesky` | `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | opens a session |
| `elevenlabs` | `ELEVENLABS_API_KEY` | reads the account; a restricted key is `ok` |
| `fal` | `FAL_KEY` | list of models |
| `gmail` | `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | opens an IMAP session |
| `google` | `GOOGLE_SERVICE_ACCOUNT`, the whole key file of a service account | signs a request with the key: Google accepts it or not. `connect` asks for the path of the downloaded file |
| `meta` | `META_ACCESS_TOKEN`, `META_APP_SECRET` | inspects the token, then lists the Instagram accounts it reaches |
| `raindrop` | `RAINDROP_TOKEN` | reads the account |
| `slack` | `SLACK_WEBHOOK_URL` | sends a body without text: no message is posted |
| `youtube` | `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` | asks for a one-hour access, then reads the channel. `connect` opens Google in the browser: the token is not typed |
| `zernio` | `ZERNIO_API_KEY` | list of the connected networks |

Another service is one more file in `accounts/services/`: see [AGENTS.md](AGENTS.md).

## Where things are

- **The registry**, `~/.config/ai/accounts/registry.toml`: names, public identifiers, and where each
  secret is. No secret: a value that looks like one is refused. `connect` creates it and adds to
  it; you can also edit it, and [registry.example.toml](registry.example.toml) shows every form.
  The version before the last change is beside it, in `registry.toml.bak`.
  `ACCOUNTS_REGISTRY` names another file; `AI_CONFIG_HOME` replaces `~/.config/ai`.
- **The secrets**, in the macOS keychain under the service `accounts`. A key you already keep
  elsewhere, in another keychain item or in a JSON file, can be declared where it is: the tool reads
  it there and never changes it.

There is no backup yet: save the registry with your other settings.

## Use it from a script or a skill

`accounts run` is the simplest way. A script that is started by something else can ask for one
connection:

```bash
accounts get zernio/blog --json      # {"ZERNIO_API_KEY": "…"}
```

| Exit code | Meaning | What to do |
| --- | --- | --- |
| 0 | One JSON object with every variable of the connection | Use it |
| 2 | Nothing to give: no registry, unknown connection, or a service without variables | Look for the key where you did before, silently |
| 1 | Something is wrong: secret missing, storage unreadable, registry invalid | Say so |

Nothing is written on the standard output unless the code is 0: there is never a half. This is a
contract: it changes only with a new major version. Do not print the output, and do not let an AI
agent read it.

## Safety

- A secret is typed hidden, never passed as an argument of a command, and never shown.
- Each check is a call that publishes nothing and costs nothing. The key goes to its own service only.
- `run` and `get` give keys in clear to the program you name: run only what you trust.

## Develop

```bash
make test      # fake values only; the keychain tests write and delete items of the service accounts-test
make hooks     # check each commit: secrets, private names, a registry (needs gitleaks)
```

`ACCOUNTS_NO_KEYCHAIN=1` skips the tests that use the real keychain. The decisions are in
[docs/adr/](docs/adr/).

[MIT license](LICENSE)
