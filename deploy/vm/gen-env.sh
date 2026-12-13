#!/bin/sh
# Create deploy/vm/.env from .env.example with fresh random secrets. Refuses to overwrite.
set -eu
cd "$(dirname "$0")"
if [ -e .env ]; then
  echo ".env already exists; move it away first if you really want new secrets." >&2
  exit 1
fi
rand() { openssl rand -hex "$1"; }
sed \
  -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(rand 24)/" \
  -e "s/^APP_DB_PASSWORD=.*/APP_DB_PASSWORD=$(rand 24)/" \
  -e "s/^READONLY_DB_PASSWORD=.*/READONLY_DB_PASSWORD=$(rand 24)/" \
  -e "s/^REDIS_PASSWORD=.*/REDIS_PASSWORD=$(rand 24)/" \
  -e "s/^JWT_SECRET=.*/JWT_SECRET=$(rand 32)/" \
  -e "s/^METRICS_TOKEN=.*/METRICS_TOKEN=$(rand 24)/" \
  -e "s/^SEED_DEMO_PASSWORD=.*/SEED_DEMO_PASSWORD=$(rand 8)/" \
  .env.example > .env
chmod 600 .env
echo "Created deploy/vm/.env. Now set DOMAIN, OPENAI_API_KEY and REGISTRATION_ALLOWLIST in it."
echo "Demo users log in with SEED_DEMO_PASSWORD from that file."
