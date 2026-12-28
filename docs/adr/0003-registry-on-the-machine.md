# ADR 0003 — The registry is on the machine, and the command writes it

- **Status:** Accepted (2026-12-28)
- **Date:** 2026-12-28
- **Depends on:** ADR 0001

## Context

The registry holds no secret, but it says which accounts a person has. The code is public. And a
connection had to be written by hand in the file before `connect` would accept it.

## Decision

### 1. Place

`~/.config/ai/accounts/registry.toml`, folder mode 700, file mode 600. `~/.config/ai` is the folder where
the skills that use this tool keep their settings; `AI_CONFIG_HOME` replaces it for them and for this
tool. `ACCOUNTS_REGISTRY` names another file.

### 2. The command adds, one entry at a time

- `connect` with an unknown connection asks its public fields, checks them, asks the secret, checks the
  key, stores it, and only then writes the connection. The first one creates the file.
- `use` declares that a project uses a connection.
- Nothing else writes the file. To change or remove an entry, a person edits it.

### 3. How it is written

The standard library reads TOML and does not write it. The command adds a few lines of text, so comments
and layout stay. Before the file is replaced:

1. a lock is taken, so that two commands do not overwrite each other;
2. the new text is parsed, checked, and compared with what was expected; on any difference nothing changes,
   and the person is told what to add by hand;
3. the present version is copied to `registry.toml.bak`, then the file is replaced in one step.

### 4. No registry, and a broken registry, are two different things

Without a file, a command says how to create it and exits 2: for a program that calls `get --json`, it is
the same as an unknown connection, and it looks elsewhere. An invalid file exits 1: the problem must be seen.

## Rejected options

- **The registry in the clone, ignored by Git.** Lost with the clone, and one forced add away from being
  public.
- **JSON, which Python can write.** No comments.
- **A library that writes TOML.** The first dependency of a tool that handles keys, for two small additions.

## Consequences

- The registry is not versioned. Until `backup` exists, saving it is up to the person.
- A layout the command does not know (inline tables for the projects) is left alone: it asks for the line to
  be added by hand.

## Tasks

- [x] Default path, `connect` for a new connection, `use`, with tests on kept comments, a failed write and
      several writes at the same time.
