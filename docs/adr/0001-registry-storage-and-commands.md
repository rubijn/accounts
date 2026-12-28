# ADR 0001 — The registry, the storage of secrets, and the commands

- **Status:** Accepted (2026-12-27)
- **Date:** 2026-12-27

## Context

Several projects use the same kinds of accounts and API keys, kept in different places: keychain
items, JSON files, `.env` files. Nobody can say which project uses which key, nor whether it still
works. The keys that exist must be taken over without being moved or deleted.

## Decision

### 1. The registry says where each secret is

A TOML file with three sections: `connection`, `group`, `project`. A connection is named
`service/name`, and its `provider` is that service.

| In the connection | Storage | The tool writes it |
| --- | --- | --- |
| nothing | keychain item, service `accounts`, account = name of the connection (`connection/secret` when the service has several secrets) | yes |
| `keychain = { service = "…", account = "…" }` | an existing keychain item | never |
| the same with `field = "…"` | a field of the JSON object an existing item holds (ADR 0004) | never |
| `file = { path = "~/…", field = "…" }` | a field of an existing JSON file | never |
| `file = { path = "~/…" }` | the whole file is the secret | never |

A service with several secrets declares one table per secret. The other keys of a connection are the
public fields its service allows; any other field is an error.

A group gives the same usages to several projects. A usage given by two groups is an error, unless
the project declares its own, which wins.

### 2. The registry is checked as a whole, at each command

Every error is given at once: unknown service, connection or group; two connections that would give
the same variable to a project; an unexpected field; a value that looks like a secret, which is
never quoted; a storage that is missing, double, or outside the home folder.

### 3. A secret is written through the standard input of `security -i`

Everything goes through `/usr/bin/security`: items it created are read back without a window that asks
for permission.

| Way | Why not |
| --- | --- |
| `security add-generic-password -w <value>` | the value is an argument, which other programs can see |
| the prompt of `security` | cuts at 128 characters |
| `security -i` with `-X` (hexadecimal) | works, but halves the length allowed |
| `ctypes` on `Security.framework` | no limit, but the item belongs to the Python program: `security` and each new version of Python ask for permission on screen |

Measured on 2026-12-27: `security -i` reads lines of 4096 characters, and runs the rest of a longer
line as another command. So:

- a value whose line is over 4000 characters is refused before it is sent, never cut (about 3900
  characters for the value);
- only printable ASCII is accepted;
- after the write, the value is read back and compared; a difference deletes the item;
- the output of `security` is never repeated in a message.

### 4. The states of a connection

| State | Meaning | Counts as a failure |
| --- | --- | --- |
| `ok` | the read-only call succeeded | no |
| `refused` | the service rejected the key, or it lacks a permission the registry declares | yes |
| `missing` | the secret is not where the registry says | yes |
| `error` | unknown: service unreachable, unexpected answer, storage unreadable | yes |
| `unverified` | the service has no check yet | no |
| `present` | `--offline`: the secret is there, nothing was called | no |

### 5. The commands, in the cases that need a rule

- **`run`** replaces its process with the command. A variable already in the environment is replaced.
  A missing secret gives a warning and the command still starts; `--strict` stops it.
- **`get`** writes the exact value, without a line break, and refuses a terminal. With `--json`, it
  writes every variable of the connection, or nothing: the caller must never mix two sources.
- **`connect`** checks, **then** stores: a refused key is never stored. When the service does not
  answer, the key is stored and said to be unchecked. Typing is hidden and has no length limit: the
  terminal is read character by character, because `getpass` cuts a pasted line at 1024 bytes.

## Consequences

- Nothing that exists is moved or deleted.
- `connect` needs macOS. With keys in files, the rest works without the keychain.
- A check sends the key to the service it opens, and to no other.
- To look at again if a secret longer than 3900 characters must enter the keychain.

## Tasks

- [x] Registry, storages, `status`, `run`, `get`, `connect`, `registry`, with their tests.
- [x] User consent and refresh: the service `youtube` (ADR 0004).
- [x] Service `google`: check of the key of a service account (ADR 0005).
- [ ] `backup` and `restore`.
- [ ] A regular check, with a notification.
