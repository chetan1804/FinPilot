SHELL := /bin/bash
BACKEND := backend
UV := cd $(BACKEND) && env -u VIRTUAL_ENV uv run

.PHONY: help install up down logs migrate seed fmt lint typecheck test check eval eval-gate eval-record e2e promptcheck prompts web-check models

help:  ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install:  ## Install backend and web dependencies
	cd $(BACKEND) && env -u VIRTUAL_ENV uv sync
	cd web && npm ci

models:  ## Pull the local Ollama models (~11 GB)
	ollama pull llama3.2:3b && ollama pull qwen2.5:7b-instruct && ollama pull qwen2.5vl:7b && ollama pull nomic-embed-text

up:  ## Start the full stack (needs host Ollama for AI features)
	docker compose up -d --build

down:  ## Stop the stack
	docker compose down

logs:  ## Tail logs
	docker compose logs -f api worker

migrate:  ## Create roles + run migrations against the local DB
	$(UV) python -m app.scripts.bootstrap_db

seed:  ## Re-seed the two demo users
	$(UV) python -m app.scripts.seed --reset

fmt:  ## Format code
	$(UV) ruff format app tests
	$(UV) ruff check app tests --fix

lint:
	$(UV) ruff check app tests ../evals
	$(UV) ruff format --check app tests
	$(UV) lint-imports

typecheck:
	$(UV) mypy app tests

test:  ## Run tests (Docker needed for integration tests)
	$(UV) pytest --cov --cov-report=term-missing:skip-covered

check: lint typecheck prompts test  ## ruff + mypy --strict + import contracts + promptcheck validate + pytest

prompts:  ## Regenerate promptcheck suites from app/prompts and validate them (no model calls)
	cd $(BACKEND) && env -u VIRTUAL_ENV PYTHONPATH=..:. uv run python -m evals.promptcheck.build >/dev/null
	cd $(BACKEND) && env -u VIRTUAL_ENV uv run promptcheck validate ../evals/promptcheck/*.promptcheck.yaml

web-check:  ## Lint, typecheck and build the web app
	cd web && npm run lint && npx tsc --noEmit && npm run build

EVAL := cd $(BACKEND) && env -u VIRTUAL_ENV HF_HUB_DISABLE_IMPLICIT_TOKEN=1 PYTHONPATH=..:. FINPILOT_TODAY=2026-12-10 LOG_LEVEL=ERROR uv run python -m

eval-gate:  ## Replay the eval cassettes and gate them (no models needed; what CI runs)
	$(EVAL) evals.ci --mode replay --check-results qa,categorization

eval-record:  ## Re-record the eval cassettes against local Ollama and refresh baselines
	$(EVAL) evals.ci --mode record --update-baselines

eval:  ## Run every eval live against local models (Q&A and categorization included), then gate
	$(EVAL) evals.qa.run
	$(EVAL) evals.categorization.run
	$(EVAL) evals.ci --mode off --check-results qa,categorization

e2e:  ## Playwright UI tests against a mocked backend (builds the web app)
	cd web && npm run build && npx playwright test --grep-invert live

promptcheck:  ## Regenerate prompt suites from app/prompts and run them on local Ollama (v1 vs v2)
	$(EVAL) evals.promptcheck.build
	cd $(BACKEND) && env -u VIRTUAL_ENV uv run promptcheck run ../evals/promptcheck/*.promptcheck.yaml -f html -o ../evals/results/promptcheck.html
