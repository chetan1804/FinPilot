# ADR-0028: Renaming to NetFinMantra

- Status: Accepted
- Date: 2026-12-13

## Context

The project is now called NetFinMantra. The old name was typed out in the web app, the API, the
MCP server, 13 prompt templates and the docs, and the logo was a generic line-chart glyph with
no favicon (the Next.js default icon was still in place).

## Decision

**The mark.** An "N" drawn as one rising line, like a chart, ending in a saffron point: the
latest value, and a nod to the bindu in "mantra". White on an indigo gradient tile, with fixed
colours in both themes so the logo always looks the same. It stays legible at 16 px because it
is one thick stroke and one dot.
- Source: `web/src/app/icon.svg` (also `web/public/brand/mark.svg`).
- `favicon.ico` (16 to 64 px), `apple-icon.png` (180 px) and the manifest icons (192, 512 px)
  are rendered from the same geometry.
- On brand-coloured backgrounds (the sign-in panel) the logo uses a white tile (`inverse`).

**The wordmark** is "NetFin" in the text colour and "Mantra" in the brand colour, so the
long name reads as two parts.

**The brand colour stays indigo.** It already passes contrast checks in both themes, and a
green or teal brand would be confused with the "good" status colour on a finance dashboard.

**One source for the name.**
- Web: `web/src/lib/brand.ts`. Pages set short titles ("Chat") and the root layout's title
  template adds the name.
- Backend: `app/core/brand.py`. Settings, the API title and the MCP server read it, and
  prompts get it as the `{{ product }}` Jinja global.
- The 13 prompts that named the product have a new version that uses `{{ product }}`. Older
  versions are left as they were. A future rename changes no prompt.
- Plain descriptions say "the assistant" or "it" instead of repeating a long name, e.g. "fix
  one and the app learns from it".

**Also added:** a web manifest (installable with the right name and icon) and a light/dark
theme colour.

**Cloud names** (never deployed yet) move to the `netfinmantra` prefix: Terraform's `name`
default, the state prefix, the deploy workflow's services and the secret names in the docs.

**Kept on purpose**, because they are internal and renaming them would break running local
stacks or seeded data for no visible gain:
- the Postgres database and role names;
- Docker Compose service and container names;
- environment variable names (`FINPILOT_API_URL`, `FINPILOT_TODAY`);
- the Python package and the `finpilot-mcp` command;
- the demo emails (`@finpilot.dev`);
- browser storage keys;
- internal class names such as `FinPilotState`.

## Consequences

- The routing and guardrails eval cassettes were re-recorded, because the prompt text changed.
- Renaming the GitHub repository is a separate step for the repository owner. GitHub redirects
  the old URL.
