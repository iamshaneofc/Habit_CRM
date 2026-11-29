# Security model

## Reporting a vulnerability
Please email the address in `CONTACT_EMAIL` (shown on the Privacy page) with details and reproduction steps. Do not open a public issue for security problems.

## What is protected, and how

| Area | Protection |
| :-- | :-- |
| **Passwords** | bcrypt with per-password salt; policy: 8–72 bytes, letter + number, not on a common-password list, not the email. |
| **Sessions** | Signed JWT in an `HttpOnly`, `SameSite=Lax`, `Secure` (production) cookie, 7-day lifetime. Each user has a `token_version`; **sign out everywhere**, password change/reset and Google account linking revoke all existing sessions. |
| **Brute force** | Per-IP rate limits stored in the database (survive restarts, shared by all instances) + per-account lockout (5 failures → 15 min). Password reset requests are limited per IP and per address. |
| **CSRF** | `SameSite=Lax` cookies plus an Origin / `Sec-Fetch-Site` check on every state-changing request; cross-site requests get 403. Cross-origin API use must be allow-listed in `CORS_ORIGINS` (never `*`). |
| **XSS** | Jinja autoescaping; client-side HTML builders escape every user value and never place names in inline JS; imported backups are validated (hex colours only, length limits). Covered by Node and Python regression tests. A strict script CSP is *not* enabled because pages use inline scripts; the CSP sent blocks framing, `<base>` hijacking, plugins and cross-site form posts. |
| **Data isolation** | Every query is scoped by `user_id`; anonymous requests to user data endpoints get 401; an automated sweep asserts that **every non-public route rejects anonymous requests**. |
| **One-time links** | Reset/verification tokens are random, stored only as SHA-256 hashes, single-use (atomic claim), expire, and are never consumed by a `GET` (mail scanners cannot burn them). A new request invalidates older links. |
| **Account enumeration** | "Forgot password" answers identically for known and unknown emails. |
| **Google sign-in** | Authorization-code flow with PKCE, `state` + `nonce` bound to a signed cookie, issuer/audience/expiry/nonce/verified-email enforced. A pre-registered *unverified* account with the same email is neutralised (password rotated, sessions revoked) before linking, preventing pre-registration takeover. |
| **Transport / headers** | HSTS (production), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, CSP (`frame-ancestors 'none'`, `base-uri`, `object-src`, `form-action`). Dynamic responses are `Cache-Control: private, no-cache`. |
| **Secrets / config** | App refuses to start in production without a strong `SECRET_KEY` or with wildcard CORS; secrets are never logged; Sentry runs with `send_default_pii=False`; tracebacks are hidden in production; API docs are disabled in production. |
| **Offline cache** | The service worker never caches API responses; cached pages are wiped on sign-in/out and redirects are never cached. |
| **Spreadsheet injection** | CSV export prefixes cells that start with `= + - @`. |
| **Dependencies** | Pinned; scanned with `pip-audit` (clean at release). Re-run before each upgrade. |

## Known gaps / future hardening
- No full script-restricting CSP (would require moving inline scripts to files and using nonces).
- No 2FA/TOTP. Google sign-in users inherit Google's 2FA.
- Rate limiting identifies clients by IP; behind a proxy ensure `--proxy-headers` (set in `render.yaml`) so the real client IP is used.
- The shared **demo account** is public by design; do not put real data in it (import/delete/password change are disabled for it).

## Audit log (release gate)
The final review found and fixed: stored-XSS sinks in client renderers and an inline-handler string injection in the habit grid; anonymous access to notes/settings data; public database-status and notification endpoints; publicly exposed API docs in production; outdated dependencies with published advisories (PyJWT, Starlette, requests, pydantic-settings).
