# Prompt: promptcheck-cli v0.2.0 — features needed by NetFinMantra

You are working in the `promptcheck-cli` repository (package `promptcheck`, currently v0.1.0). Implement the features below as **v0.2.0**. A downstream project, NetFinMantra, is an agentic finance assistant using LangGraph and LiteLLM. Its CI will use promptcheck for prompt regression tests. Each feature exists because NetFinMantra cannot use v0.1.0 without it.

## Ground rules

- **Fully backward compatible.** Every valid v0.1.0 suite must load and behave identically. All existing tests must still pass unchanged.
- Keep the existing style: Pydantic v2 models with `extra="forbid"`, friendly `ConfigError` messages with YAML line numbers, `mypy --strict`, ruff, and an async runner.
- New third-party integrations are **optional extras** and are imported lazily, with a clear error if missing: `promptcheck-cli[litellm]` and `promptcheck-cli[replay]` (which depends on `llm-replay-cli`).
- For every feature: unit tests (use the mock provider and the existing `httpx` transport injection, with no network), README section, `CHANGELOG.md` entry, and an example under `examples/`.
- Plan first: list the changes per module and any design choice you are unsure about, then implement in the order below. Each numbered item is one commit (conventional commits).

## 1. Prompt templates as real Jinja2 files

NetFinMantra keeps prompts in `app/prompts/<agent>/<name>.v<N>.j2`. Shared partials are pulled in with `{% include %}` and `{% import %}`.

- When a prompt uses `file:`, render it with a `jinja2.FileSystemLoader` rooted at the file's directory, plus optional extra search paths given by a new suite-level `template_dirs: [..]`. Then `{% include "_partials/schema.j2" %}` works. Keep `StrictUndefined`.
- Add `system_file:` as the file counterpart of `system:`. Exactly one of the two may be given.
- **YAML front matter:** if a template file starts with `---\n…\n---\n`, strip it before rendering and expose it as prompt metadata.
- Add `metadata: dict[str, Any]` to `PromptConfig`, merged with front matter (explicit YAML wins). Include it in the JSON/HTML reports. NetFinMantra stores `owner`, `version` and `agent` here.
- Add `messages:` as an alternative to `template` or `file` for multi-turn and few-shot prompts. It is a list of `{role, content | file}` entries, each rendered with the case vars. Validation: exactly one of `template` / `file` / `messages`.

## 2. Pluggable providers + a LiteLLM provider

- Add a provider registry mirroring the assertion registry: `register_provider(type_name)(cls)`, `get_provider_type()`, and `available_providers()`. `ProviderConfig.type` becomes a free string validated against the registry, so plugins (already loaded through `plugins:`) can register types. `openai_compat` and `mock` register through it.
- Provider-specific options: allow an `options: dict[str, Any]` block on `ProviderConfig` that is passed to the provider class, so new types don't need new top-level fields.
- New built-in type `litellm` (extra `[litellm]`): `model: "ollama/qwen2.5:7b-instruct"`, `"anthropic/…"`, `"bedrock/…"`, `"gemini/…"`, `"groq/…"`, and so on. It uses `litellm.acompletion`. Map LiteLLM errors to `ProviderError` with the correct `retryable` flag, and pass through `options`, for example `api_base` and `aws_region_name`.
- NetFinMantra will register its own provider (wrapping its internal LLM gateway) from a plugin, so the registry API must be public, typed and documented.

## 3. Structured output and tool calls

NetFinMantra's router returns a JSON-schema-constrained `Intent`, and its specialist agents choose tools. Prompt regression must cover both.

- Prompt-level (overridable per provider) `response_format:` accepts `json_object` or `{json_schema: {name, schema, strict}}`. Send it in OpenAI format, and through LiteLLM's `response_format`.
- Prompt-level `tools:` takes a list of OpenAI-style function tool definitions, inline or from `tools_file:` (YAML/JSON), plus optional `tool_choice:`.
- Extend `CompletionResponse` with `tool_calls: list[ToolCall]` (`id`, `name`, `arguments: dict`, with arguments parsed from JSON) and `usage: Usage | None` (`prompt_tokens`, `completion_tokens`, `total_tokens`). Parse them in `openai_compat`, `litellm` and `mock`. The mock gets a rule option `tool_calls:` to return canned calls.
- Widen message typing from `dict[str, str]` to support content parts and tool calls. The cache key must include `tools`, `tool_choice` and `response_format`, and bump `CACHE_VERSION`.
- Expose the full response on `AssertionContext` (`ctx.response`), so custom assertions can read `tool_calls`, `usage` and `raw`.
- New built-in assertions:
  - `json_path`: `path: "$.route"` plus exactly one of `equals`, `in: [..]`, `regex`, `approx: {value, tolerance}`, `exists: true|false`. Use a small JSONPath subset (dot keys, `[n]`, `[*]`) and implement it yourself, with no new dependency. The output is extracted with the existing `extract_json_text`.
  - `tool_called`: `value: name` or a list of names. `mode: any | all | exact | ordered`, default `any`.
  - `no_tool_call`.
  - `tool_args`: `tool: name` plus `path` and the same matchers as `json_path`, applied to that call's arguments.
- The table/HTML reports show tool calls when output text is empty.

## 4. Multimodal inputs (receipt extraction)

- Per test `images: [path | url, ...]` (paths relative to the suite file) is attached to the **last user message** as OpenAI `image_url` content parts. Local files are sent as base64 data URLs with the MIME type detected from the extension: png, jpg/jpeg, webp, gif. PDFs are out of scope; raise a clear config error.
- `images` can also come from `defaults`. Image bytes must be part of the cache key (hash them, don't embed them).
- The mock provider ignores images.

## 5. Datasets, tags and filtering

NetFinMantra has 60+ Q&A cases and 50+ categorization cases. They must not be hand-written YAML blocks.

- Suite-level `tests_file:` (or a list of them) in JSONL, YAML (a list) or CSV. Each row maps to a `Case`. In CSV, columns become `vars`, except reserved columns `description`, `tags` (`;`-separated) and `expected`. Rows can be appended to inline `tests`.
- Add `expected: Any` to `Case`, available in templates and assertion options as `{{ expected }}`. Assertion option values that are strings are rendered as templates with the case vars, so `json_path: {path: "$.category", equals: "{{ expected }}"}` works for a whole dataset with one `defaults.assert`.
- Add `tags: list[str]` to `Case`, with CLI `--tag` / `--exclude-tag` (repeatable), the same in the pytest plugin, and tags in reports.

## 6. Statistical gating instead of all-or-nothing

LLM outputs are noisy. NetFinMantra gates CI on rates, not on every case passing.

- `repeat: N` (suite or case level): run each case N times. It is a pass if `pass_rate ≥ case.min_pass_rate` (default 1.0). Repeats must bypass the response cache (or use the repeat index in the key) and work with replay (identical requests replay in recorded order).
- Suite-level `thresholds:`:
  ```yaml
  thresholds:
    pass_rate: 0.90                  # overall, per prompt x provider
    per_tag: { injection: 1.0, single_hop: 0.95 }
    assertions: { llm_judge: { mean_score: 4.0 } }   # mean of AssertionResult.score
    latency_p95_ms: 8000
  ```
  When `thresholds` is present, the exit code (and pytest session status) is based on thresholds instead of "any failure", and the report lists each threshold as met or missed. CLI overrides: `--min-pass-rate`.
- Summary metrics in the JSON report: pass rate overall, per tag and per prompt × provider, mean/min score per assertion type, latency p50/p95, total tokens, cached count. Document the JSON schema change in `docs/json-schema.md` and add a `schema_version`.
- `--baseline previous.json`: compare to a previous JSON report and exit 1 if any tracked metric drops by more than `--max-drop` (default 0.0) or a previously passing case now fails. Print a delta table. NetFinMantra's `make eval` uses this.

## 7. Deterministic CI with llm-replay

NetFinMantra's CI must run prompt suites with no network and no API keys, using `llm-replay-cli` cassettes.

- Suite-level `replay: {cassette: "cassettes/router.yaml", mode: auto|record|replay|off}` and CLI `--replay-mode` / `--cassette-dir`, honoring the `LLM_REPLAY_MODE` / `LLM_REPLAY_DIR` env vars with this precedence: CLI > env > suite. Default cassette name: `<suite stem>.yaml`.
- Implementation: wrap the run in `llm_replay.replay(...)` (lazy import, extra `[replay]`). All HTTP providers in the run go through it. This includes `openai_compat` and `litellm` calls made over httpx. Document any LiteLLM provider that doesn't use httpx.
- While replay is active, the promptcheck response cache is **disabled** by default (`--cache` re-enables it), so a cache hit can never hide a cassette miss.
- A `CassetteMissError` in `replay` mode is reported as a **configuration error** (exit 2) with llm-replay's diff message, not as a test failure.
- pytest plugin: `--promptcheck-replay-mode`. Also respect llm-replay's own `--llm-replay-mode` when that plugin is installed, with one cassette per suite file.
- Add `--cache-dir` (also for pytest) so NetFinMantra can keep caches out of the repo.

## 8. Smaller items

- `promptcheck run` accepts multiple suite paths and globs (`promptcheck run "app/prompts/**/*.promptcheck.yaml"`), with a combined report and exit code.
- `promptcheck list-assertions` and `list-providers` commands, which print registry names and first-line docs, plugins included.
- Report token usage per case and in totals. Add an optional `cost_usd` when the provider supplies it (LiteLLM's `response_cost`).
- `promptcheck validate` also renders every case's templates (catching undefined vars) without calling models.

## Acceptance

- `pytest`, `mypy --strict` and `ruff` are green, and coverage for new modules is at least 90%.
- `examples/finpilot_style/` contains a working suite that uses `system_file` with `{% include %}` and front matter, `tests_file` CSV with `expected` + tags, `json_path` + `tool_called` assertions, `repeat: 3` with `thresholds`, and `replay` in `replay` mode with a committed cassette. It passes offline: `promptcheck run examples/finpilot_style/*.promptcheck.yaml --replay-mode replay`.
- Version bumped to `0.2.0`, CHANGELOG written, README updated (including the "Roadmap" section), and the build is ready for `uv build` and publishing.
