# Deploy on one small server

The cheapest way to run NetFinMantra for a handful of testers: one small Linux server running
`deploy/vm/compose.yml`, OpenAI's small models for the AI, and Caddy for HTTPS. It costs about
$7–10 a month (ADR-0029). For a managed, autoscaling setup on Google Cloud, see
[DEPLOY.md](DEPLOY.md) instead.

```
browser ──HTTPS──▶ Caddy ──▶ web (Next.js) ──▶ api ──▶ OpenAI API (gpt-4.1-nano / mini,
                                               │ worker      text-embedding-3-small)
                                               ├─▶ Postgres + pgvector
                                               └─▶ Redis
```

Only Caddy is reachable from the internet. Postgres, Redis and the API publish no ports.

## What you need

| Item | Notes | Approx. cost |
|---|---|---|
| A server | 2 vCPU, 4 GB RAM, 40 GB disk, Ubuntu 24.04. For example Hetzner CX22. | ~€5 a month |
| A domain | For example from Cloudflare Registrar; use Cloudflare for DNS | ~$11 a year |
| An OpenAI API key | From platform.openai.com. Add $5–10 of credit and set a monthly budget limit under *Limits*. A key restricted to this project is best. | ~$1–4 a month at demo usage |

## 1. Create the server

1. Create the server with your SSH key. Then add a firewall that allows only ports 22, 80
   and 443 (Hetzner: *Firewalls*).
2. Log in and install Docker:

   ```bash
   ssh root@SERVER_IP
   apt update && apt -y upgrade
   curl -fsSL https://get.docker.com | sh
   adduser --disabled-password --gecos "" deploy && usermod -aG docker deploy
   mkdir -p /home/deploy/.ssh && cp ~/.ssh/authorized_keys /home/deploy/.ssh/ && chown -R deploy: /home/deploy/.ssh
   ```

3. Add 2 GB of swap. Building the web app needs more memory than 4 GB leaves free.

   ```bash
   fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
   echo '/swapfile none swap sw 0 0' >> /etc/fstab
   ```

## 2. Point the domain at the server

In Cloudflare DNS, add these two records:
- an `A` record for `netfinmantra.com` with the server's IP;
- an `A` record for `www` with the same IP.

Keep them **DNS only** (grey cloud) for the first start. Caddy needs to reach Let's Encrypt
directly to get the certificate. You can turn the proxy on later; if you do, set SSL/TLS mode to
**Full (strict)**.

## 3. Configure and start

```bash
ssh deploy@SERVER_IP
git clone https://github.com/chetan1804/FinPilot.git netfinmantra
cd netfinmantra/deploy/vm
./gen-env.sh            # creates .env with random passwords and secrets
nano .env               # set DOMAIN and OPENAI_API_KEY
docker compose up -d --build
```

The first start builds the images, which takes about 10–15 minutes. Watch it with `docker compose ps` and `docker compose logs -f migrate api`.

Then open `https://netfinmantra.com`:
- **Anyone can sign up** (`REGISTRATION=open`). Each account's AI calls (chat and receipt
  scans) may cost at most `AI_DAILY_BUDGET_USD` per UTC day, $0.50 by default, about 100
  questions. Past that, AI requests get a "daily limit reached" message until midnight UTC;
  the rest of the app keeps working. Also set a monthly budget limit in the OpenAI dashboard:
  it caps the total across all accounts.
- **Invite-only instead:** set `REGISTRATION=allowlist` and list the emails (or `@domain`
  entries) in `REGISTRATION_ALLOWLIST`, then run `docker compose up -d`.
- **Demo users:** none by default. With `SEED_DEMO=true`, an empty database gets two synthetic
  users (`asha@finpilot.dev`, `rohan@finpilot.dev`) that log in with `SEED_DEMO_PASSWORD`.
- **Make yourself admin** after signing up, so you can use the Usage page (AI calls and cost):

  ```bash
  docker compose exec api python -m app.scripts.make_admin you@example.com
  ```

The API refuses to start in production with unsafe settings: the default JWT secret, open
sign-up without `AI_DAILY_BUDGET_USD`, or no metrics token. `gen-env.sh` sets all three correctly, so if the API won't start,
read `docker compose logs api` first (ADR-0027).

There are no automated backups. The data lives in the `pgdata` Docker volume, which survives
restarts and updates but not losing the server. Add backups (for example Hetzner's server
backups) before real users rely on it.

## Updating

```bash
cd ~/netfinmantra && git pull
cd deploy/vm && docker compose up -d --build
```

The `migrate` service runs on every start. It applies new migrations and embeds new
knowledge-base documents; the demo seed only runs when the database is empty.

## Day to day

| Task | Command (in `deploy/vm`) |
|---|---|
| Status | `docker compose ps` |
| Logs | `docker compose logs -f api worker` |
| Restart one service | `docker compose restart api` |
| Stop everything | `docker compose down` (data stays in volumes) |
| Disk use | `docker system df`; free space with `docker image prune` |

## Costs and limits

- **AI:** `gpt-4.1-nano` ($0.10 / $0.40 per million tokens in / out) handles routing, checks and
  memory. `gpt-4.1-mini` ($0.40 / $1.60) handles analysis and receipts. One question makes 4–6
  calls, about $0.005 in total. Each request also has a budget cap in the app, and the OpenAI
  budget limit stops runaway costs.
- **Better answers:** for higher-quality analysis, set `MODEL_PROFILE=openai` in `.env`. It uses
  `gpt-4.1` for analysis, about 5× the cost per question; still a few dollars a month at demo
  usage.
- **Claude instead:** set `MODEL_PROFILE=claude`, `ANTHROPIC_API_KEY=...` and
  `COMPOSE_PROFILES=ollama` in `.env`. Anthropic has no embeddings model, so this also starts a
  small Ollama container for embeddings. Switching embedding providers on a database that
  already has data needs the knowledge base and transactions re-embedded, so pick one before
  the first start.
- **Single point of failure:** this is one server, so a restart means a minute or two of
  downtime. That's fine for testers.
