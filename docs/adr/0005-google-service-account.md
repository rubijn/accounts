# ADR 0005 — The service `google`: the key of a service account

- **Status:** Accepted (2026-12-28)
- **Date:** 2026-12-28
- **Depends on:** ADR 0001, ADR 0004

## Context

Google gives the key of a service account as a JSON file of several lines, downloaded once. Until now it could
be declared, but it was neither checked nor given to a command. Pasted in a terminal, it stops at its first line.

## Decision

1. **One secret, the whole file, and one variable, `GOOGLE_SERVICE_ACCOUNT`**, which holds its text. The libraries
   of Google take that object as it is.
2. **`connect` asks for the path of the file**, not for its content, and stores it on one line. It fits in the
   keychain: about 2400 characters, for 3900 allowed.
3. **The check signs a request for an access token** limited to the address of the account. It proves that the key
   lives, and opens no data.
4. **The signature is made by `/usr/bin/openssl`**, present on macOS and Linux, which receives the key through its
   standard input. The standard library of Python cannot sign.

## Rejected options

- **Checking what the account may read.** It is decided in each product, and would need its identifiers here.
- **The address for tokens written in the file.** The tool sends a signed request to Google only.
- **A signature written in Python.** Little code, but cryptography that nobody else has read.

## Consequences

- `accounts get google/<name> --json` answered 2 (no variable); it now gives one. A script that fell back to its own
  file finds the key here instead.
- `status` says `ok` when the key lives, even if the account can read nothing.

## Tasks

- [x] Check, variable, input by file, guide, with their tests.
