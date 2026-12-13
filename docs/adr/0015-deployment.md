# ADR-0015: GCP Cloud Run + Cloud SQL via Terraform; AWS documented alternative

- Status: Accepted (amended; validated, not applied)
- Date: 2026-12-10

## Decision
- Terraform modules: Artifact Registry, Cloud Run services (`api`, `worker` with min-instances=1 and CPU always allocated, `web`), Cloud SQL Postgres 16 (pgvector enabled), Memorystore Redis, Secret Manager, VPC connector, and Workload Identity Federation for GitHub Actions.
- LLMs in cloud default to Vertex AI Gemini via LiteLLM (same project, no external keys). Ollama is not deployed to the cloud.
- AWS alternative documented: ECS Fargate, RDS, ElastiCache, Bedrock + Bedrock Guardrails.

## Amendment (Phase 9, as built)

- **Direct VPC egress instead of a Serverless VPC Access connector.** There is no connector VM
  to size or pay for, and Cloud SQL and Memorystore stay on private IPs only.
- **The worker runs as a Cloud Run service** through `app/workers/cloudrun.py`: the ARQ worker
  plus a tiny `/healthz` server on `$PORT`, so the liveness probe restarts a dead worker. It
  runs with min 1 instance, CPU always allocated and internal ingress.
- **A `netfinmantra-migrate` Cloud Run job** runs `bootstrap_db` (roles, migrations, grants) and KB
  ingestion. The deploy workflow runs it before rolling out services.
- **Secrets:**
  - Terraform generates the passwords and Secret Manager holds them.
  - Each workload can read only its own secrets: the API can't read the owner DSN, which only
    the migrate job gets.
  - The generated values also sit in the Terraform state, so the state bucket must be private
    and versioned.
- **Images:** Terraform creates services with a placeholder image and ignores image drift, so
  CI owns image rollout (`.github/workflows/deploy.yml`, keyless through WIF, main branch only).
- **Verification:** `terraform fmt -check` and `terraform validate` pass. No GCP project was used,
  so `plan` and `apply` were not run.
