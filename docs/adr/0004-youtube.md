# ADR 0004 — The service `youtube`: a token given in the browser

- **Status:** Accepted (2026-12-28)
- **Date:** 2026-12-28
- **Depends on:** ADR 0001

## Context

Publishing on a YouTube channel takes an OAuth client (an ID, public, and a secret) and a lasting token, which
Google gives only after a person agrees in a browser. Every other service has keys that a person pastes.
Existing scripts keep the ID and the secret together, as one JSON object in one keychain item.

## Decision

1. **A service of its own, `youtube`, and not a case of `google`.** A service has one list of secrets and one
   check. The key of a service account, which `google` holds, shares neither.
2. **`client_id` and `channel` are public fields.** The channel is optional; without it, `status` names the one the
   token reaches. With it, another channel is a refusal: the wrong Google account is the easy mistake.
3. **The token is obtained, never typed.** A service names such secrets in `obtained` and gives a function
   `obtain`. For `youtube`: the page of Google, a return address on this machine only, a state and PKCE. The
   answer is checked like a typed key before anything is stored.
4. **Three permissions**: send a video, read the channel, read its statistics. None to change or delete. A
   permission left unticked is a refusal.
5. **A token that would expire is refused.** Google says so when the project is in testing mode.
6. **A keychain item taken over can hold a JSON object**: `field` names the value, as for a file.

## Rejected options

- **Asking the person to paste the token.** They would need another tool to get it.
- **Splitting the existing items.** The tool never changes a storage it takes over.

## Consequences

- The check gets an access token of one hour and does not keep it. A script gets its own the same way.
- Reading the channel uses the daily allowance of the project, one unit each time.

## Tasks

- [x] Service, check, consent, guide, `field` for the keychain, with their tests.
