# ADR-0027: Hardening for a small demo on a public domain

- Status: Accepted
- Date: 2026-12-13

## Context

NetFinMantra is going on a production domain as a demo for 10 to 15 developers and testers, with
synthetic data only. The repository is public, so its README, the demo password and the
infrastructure code are readable by anyone. A review found:

- anyone could sign up and spend the project's LLM budget;
- the seeded demo admin's password is in the README, and that admin sees usage across users;
- login and sign-up had no rate limit (the per-user limiter needs a logged-in user);
- nothing stopped the API starting in production with the default JWT secret;
- the API, open to the internet, served `/docs` and `/openapi.json`;
- neither the web app nor the API sent security headers.

## Decision

1. **Invite-only sign-up.** `REGISTRATION` is `open` (local default), `allowlist` or
   `closed`. `REGISTRATION_ALLOWLIST` holds emails and `@domain` entries. Anyone else gets a 403
   ("sign-up is invite-only"). Terraform sets `allowlist`, from the `registration_allowlist`
   variable.
2. **Production startup checks.** With `ENV=prod` the API refuses to start if the JWT secret is
   the default or shorter than 32 characters, if sign-up is `open`, or if `METRICS_TOKEN` is
   unset (which would leave `/metrics` public). Failing at startup is louder than a warning in
   a log nobody reads.
3. **Demo users in production.** The seeder needs `SEED_DEMO_PASSWORD` (12+ characters, not the
   published one), and no demo user is an admin. Terraform generates the password into the
   `demo-password` secret, and the migrate job runs `seed --if-empty` when `seed_demo` is true.
   `python -m app.scripts.make_admin <email>` promotes your own account for the Usage page.
4. **Login and sign-up limits per email:** 10 logins and 5 sign-ups per email per 5 minutes.
   - Per email, not per IP: every browser request reaches the API through the web BFF, so the
     client IP is always the BFF's. Trusting `X-Forwarded-For` on a public API would be
     spoofable.
   - Keying on the email stops guessing one account's password from any number of IPs. The
     cost: someone can lock a known email out for 5 minutes, which is acceptable here.
5. **No API docs in production:** `docs_url`, `redoc_url` and `openapi_url` are off.
6. **Security headers.**
   - **API (every response):** `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy:
     no-referrer`, `Cross-Origin-Resource-Policy: same-site`, plus HSTS in production.
   - **Web (Next.js `headers()`):** a CSP, frame denial, `nosniff`, a referrer policy, a
     permissions policy and HSTS. The `X-Powered-By` header is removed.
   - **The CSP is `'self'` only.** Fonts are self-hosted by `next/font`, and the browser only
     talks to the BFF. Scripts need `'unsafe-inline'` because Next inlines its bootstrap, and
     the dev server adds `'unsafe-eval'` and `ws:`. Nonces would remove `'unsafe-inline'` but
     make every page dynamic; not worth it for a demo.

## Consequences

- A tester has to be on the allowlist before signing up. Changing the list needs a Terraform
  apply (it is an environment variable on the services).
- Local development is unchanged: `ENV=local` keeps open sign-up, docs and the published demo
  password.
- Not covered here: cost alerts (a GCP budget), an uptime check, a check of the cloud model
  profile with the evals, and the custom domain. Those are deployment steps in `docs/DEPLOY.md`.
