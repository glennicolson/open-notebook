# ADR-026: Passkeys as the second step of the stored login

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-025](ADR-025-login-stored-in-the-database.md), [ADR-017](ADR-017-login-sessions.md), [PDR-001](PDR-001-single-user-first.md)

## Context

[ADR-025](ADR-025-login-stored-in-the-database.md) took the password out of the configuration. The login was still one factor: whoever learns the password (a reused one, a phishing page, a look over the shoulder) is in, from anywhere the instance can be reached. Instances are increasingly put behind a real HTTPS name, where that matters more.

## Decision

**A stored login can have passkeys (WebAuthn). While at least one is registered, signing in takes the password and then a passkey.** Still one shared login ([PDR-001](PDR-001-single-user-first.md)): the passkeys belong to the login, not to people.

- **Sign-in in two requests.** `POST /api/auth/login` checks the password as before. With passkeys registered it answers with `second_step` (a one-time token, valid 5 minutes, and the WebAuthn options) instead of a session. `POST /api/auth/login/passkey` or `POST /api/auth/login/recovery` exchanges that token and the proof for the session. The token is not a session: the auth middleware does not know it.
- **State lives in the database** (migration 42): `auth_passkey` (credential id, public key, signature counter, name, the address it belongs to), `auth_recovery_code` and `auth_challenge`. Challenges are rows, not process memory, so a second API worker or a restart between the two requests does not break a sign-in. Record ids are SHA-256 hashes of the token or code, so a copy of the database contains nothing that can be replayed.
- **A passkey belongs to the address it was registered at.** WebAuthn binds a credential to a domain (the RP ID) and checks the page's origin. This project has no configured public address that can be trusted for that (`OPEN_NOTEBOOK_PUBLIC_URL` is optional), so the origin is taken from the browser's `Origin` header **when the passkey is registered, which requires the current password**, and stored with the passkey. At sign-in the server verifies against the stored origin, never against a header of the sign-in request. An attacker's page therefore cannot name its own origin: it would have to hold the password already. `ceremony_origin()` refuses what browsers refuse anyway: IP addresses, and plain `http` except on `localhost`.
- **The passkey answer is single-use, whatever the outcome**: the challenge row is deleted before verification. A recovery code may be mistyped: the same token accepts up to 5 wrong codes. Failures of either kind count toward the login lockout ([ADR-017](ADR-017-login-sessions.md)).
- **Recovery codes.** Ten codes of 16 characters (80 bits each, no look-alike characters) are created with the first passkey and shown once; the database keeps hashes. A code replaces the passkey once, after the password. They can be regenerated.
- **Every change to the second step asks for the current password** and counts toward the lockout: a browser left signed in cannot add an attacker's passkey or remove the owner's.
- **Sessions.** Adding the first passkey ends every session (they were opened with the password alone) and gives the caller a new one. Removing any passkey does the same, because a lost device is the usual reason. Adding a further passkey changes nothing for anyone. Removing the last one switches the second step off and deletes the recovery codes.
- **The way back in is the terminal**: `scripts/login.py passkeys-off` (`make login-passkeys-off`) removes all passkeys and recovery codes and signs everyone out. As with `login.py set`, whoever can run it can already write the database. A configured password (`OPEN_NOTEBOOK_PASSWORD`) still wins over the stored login, passkeys included.
- **Restore keeps the installation's second step** together with its login ([ADR-025](ADR-025-login-stored-in-the-database.md)): an old backup can neither remove the passkeys nor bring back ones that were removed since.
- **Library**: [`webauthn`](https://github.com/duo-labs/py_webauthn) (py_webauthn) verifies registrations and assertions. Attestation parsing and signature verification are exactly the code not to write by hand. In the browser the conversion between JSON and binary values is some forty lines (`frontend/src/lib/webauthn.ts`), so no package is added there.
- **Options chosen**: `residentKey: discouraged` and `userVerification: preferred`. The password comes first, so the server always knows which credentials to ask for, and security keys without a PIN stay usable. Attestation is not requested: which make of authenticator it is does not matter for a single-owner install.

## Alternatives considered

- **Authenticator-app codes (TOTP)**: works on any address, including a plain-`http` LAN address, and needs no browser API. It was offered, and the owner chose passkeys. TOTP is a shared secret the server must keep readable and a code a phishing page can relay; a passkey is neither. It remains a reasonable addition for instances that cannot have HTTPS, and nothing here precludes it: the `second_step` response can carry another method.
- **Passkey instead of the password (passwordless)**: fewer steps, but it makes the device the only factor and needs discoverable credentials and a username-less flow. The request was for a second factor.
- **A configured RP ID** (`OPEN_NOTEBOOK_PUBLIC_URL` or a new variable): simpler verification, but one more thing to set correctly, and an instance reached under two names (a LAN name and a public one) could use passkeys under only one. Storing the origin per passkey needs no configuration and allows both.
- **Challenges in memory or in a signed token**: memory breaks with more than one worker; a signed stateless token cannot be made single-use without storing something anyway.
- **Keeping other sessions alive when the first passkey is added**: friendlier, but those sessions were opened without the second step, which is what the owner has just asked to require.

## Consequences

- **Passkeys work only where browsers allow them**: on `https` and on `localhost`. An instance used over `http://<LAN address>` cannot register one, and the Settings card says so. With a passkey registered, such an address can still sign in with a recovery code only, and the sign-in page names the addresses the passkeys work at.
- **A passkey registered at one address does not work at another.** Changing the instance's hostname means adding passkeys again at the new one (sign in with a recovery code, or run `passkeys-off`).
- **Scripts can no longer sign in with the password alone** once a passkey exists: `POST /api/auth/login` gives them no session. Automation uses the configured password, as the MCP server already does.
- Losing every passkey and every recovery code locks the owner out of the UI until someone runs the terminal command. That is the intended trade.
- One new Python dependency (`webauthn`, which brings `cbor2` and `pyOpenSSL`).
- Expired challenge rows are deleted whenever a new one is created; there is no separate cleanup job.
