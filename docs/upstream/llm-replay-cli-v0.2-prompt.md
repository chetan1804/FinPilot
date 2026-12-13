# Prompt: llm-replay-cli v0.2.0 — the five fixes NetFinMantra needs (one commit)

You are working in the `llm-replay-cli` repository (import name `llm_replay`, currently v0.1.0). Make the five changes below in **one commit**. A downstream project, NetFinMantra, is a FastAPI + LangGraph + LiteLLM app. It will run its whole pytest suite and its eval runs inside `replay()`. In v0.1.0 that either records the wrong traffic or can't replay reliably.

## Hard rules

- **Do not change any existing behaviour.** Every new option defaults to "off", so a v0.1.0 user sees identical results. The only exceptions are the extra redactions in change 4. Existing cassettes must load and match exactly as before. Do not bump `CASSETTE_VERSION`. All existing tests must pass **unmodified**.
- Do only what is listed. No refactors, renames, formatting sweeps or new dependencies.
- Keep the existing style: typed (`mypy --strict` clean), ruff clean, docstrings in the current tone, both `httpx` and `httpx2` flavours, sync and async.
- Add tests for every change (sync + async where relevant), a README section for each, a `CHANGELOG.md` entry, and bump the version to `0.2.0`.
- Before editing, briefly state which functions you will touch. Then implement, run the full test suite, mypy and ruff, and make a single conventional commit: `feat: passthrough hosts, match normalizers, defaults, AWS scrubbing, compact diffs`.

## 1. `passthrough_hosts`: traffic that must never be recorded or replayed

**Problem.** Inside a `replay` block, *every* httpx client is wrapped, and the global-session fallback also catches other threads. For NetFinMantra this captures:
- the app under test, called through `httpx.AsyncClient(transport=ASGITransport(app), base_url="http://test")`. Its responses get recorded and later *replayed instead of running the app*.
- background exporters (Langfuse/LangSmith tracing, OTLP), which end up in cassettes and cause misses in `replay` mode.
- Hugging Face model downloads, which would write model weights into a cassette.

**Change.** New option `passthrough_hosts: Sequence[str] | None = None` on `replay()`, `ReplayConfig.build`/`ReplayConfig`, `ReplayTransport` and `AsyncReplayTransport`, and accepted as a pytest marker kwarg.
- An entry matches the request host, either by hostname or by `host:port`, case-insensitively, with `fnmatch` globs, e.g. `"test"`, `"localhost:4318"`, `"*.langfuse.com"`, `"huggingface.co"`.
- A matching request goes straight to the wrapped/upstream transport **in every mode, including `replay`**. It is never matched, never recorded, never counted as a miss and never scrubbed.
- Implement it in `handle_request` / `handle_async_request`, next to the existing `Mode.OFF` short-circuit, so the existing code path is otherwise untouched.
- Also read `LLM_REPLAY_PASSTHROUGH_HOSTS` (comma-separated) when the option is not given explicitly, and add the pytest ini key `llm_replay_passthrough_hosts` (linelist). Precedence follows the existing pattern: explicit/marker > env > ini > none.
- Tests:
  - an `ASGITransport` app called inside `replay(mode="replay")` with an empty cassette reaches the app, and nothing is written.
  - a passthrough host is not recorded in `record` mode.
  - a non-passthrough host is still recorded.

## 2. `normalizers`: match-only placeholders for values that change between runs

**Problem.** Some request bodies contain values that differ on every run even though the logical request is identical:
- LiteLLM generates `call_<uuid4>` ids for Ollama tool calls, and those ids are sent back in the next request's `tool_call_id`.
- Database UUIDs (transaction ids, chunk ids) appear in tool results inside the prompt.
- ISO timestamps appear in prompts.

`ignore_fields` can't help, because these are in nested lists and inside string content. `scrubbers` can't help either: they also rewrite the stored responses, which would give parallel tool calls identical ids.

**Change.** New option `normalizers: Sequence[str | re.Pattern[str]] | None = None`, plus exported constants `UUID_PATTERN`, `ISO_DATETIME_PATTERN` and `TOOL_CALL_ID_PATTERN` (`call_[A-Za-z0-9_\-]{8,}`).
- Normalizers apply **only when comparing** requests, in `RequestMatcher.normalized_body` after `ignore_fields`, to both the live and the recorded request. They are **never** applied to what is written to the cassette, or to responses.
- Walk the parsed JSON (for non-JSON bodies, the text). For every string, replace each regex match with an **ordinal placeholder per distinct value**, in order of first appearance across the whole body: the first distinct UUID becomes `<norm:1>`, the second `<norm:2>`, and a repeated value reuses its number. Use one shared counter per request across all patterns, and document this. As a result, two requests match only if their variable values line up in the same structure, which keeps tool-call/tool-result pairing correct.
- The miss diff (`RequestMatcher.diff` / `_render`) shows the normalized form, so the user sees why a request matched or not.
- Tests: identical requests with different UUIDs/call ids/timestamps match. Requests whose ids are swapped between two positions do **not** match. Stored cassette text still contains the original values. With `normalizers=None`, behaviour is unchanged.

## 3. `set_defaults()`: project-wide options in one place

**Problem.** NetFinMantra needs the same `passthrough_hosts`, `normalizers` and `match_on` (without `host`, because Ollama is `localhost:11434` on a laptop but `host.docker.internal:11434` in Docker) for hundreds of tests and for promptcheck runs. Repeating them on every marker or `replay()` call is error-prone.

**Change.** Public `llm_replay.set_defaults(**options) -> None` and `llm_replay.reset_defaults() -> None`. These accept exactly the keyword options of `replay()` except `name`, `mode` and `cassette_dir`, which keep their existing env/CLI resolution. Validate the options immediately, using the same checks as `ReplayConfig.build`.
- Precedence: explicit argument / marker kwarg > `set_defaults` > env/ini (for passthrough hosts) > built-in defaults.
- Stored in a module-level variable guarded by the existing patch lock. A `replay()` reads the defaults when its block starts (`_start`), not at construction, so a `conftest.py` calling `set_defaults` at import time works with decorators defined earlier.
- Tests: defaults apply, explicit arguments override them, `reset_defaults` restores v0.1.0 behaviour, and invalid options raise `LLMReplayError` at `set_defaults` time.

## 4. Scrub AWS credentials (Bedrock)

**Problem.** Bedrock requests signed with temporary credentials carry `x-amz-security-token`, which is not in `DEFAULT_SCRUB_HEADERS` and is written to cassettes in plain text. AWS access key ids are also not covered by `API_KEY_PATTERNS`.

**Change.**
- Add `"x-amz-security-token"` to `DEFAULT_SCRUB_HEADERS`.
- Add `(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", "AKIA-REDACTED")` to `API_KEY_PATTERNS`.

This is the only intended output change for existing users: secrets that used to leak are now redacted. Headers are not in the default `match_on`, so matching is unaffected. Add a test for each.

## 5. Compact miss diffs for huge values

**Problem.** NetFinMantra sends receipt images as base64 data URLs (hundreds of KB). A `CassetteMissError` then prints those strings in full. The 80-line cap doesn't help, because each line is enormous.

**Change.** In `RequestMatcher._render` **only** (display, never matching or storage), replace any string value longer than 512 characters with `"<first 64 chars>…[<length> chars, sha256:<first 12 hex>]"`. Then two different images show as different hashes and two equal ones as equal. Test that a miss on a request with a 300 KB string keeps the error message under 20 KB and shows the differing hashes.

## Out of scope (do not do)

Wildcard `ignore_fields`, new cassette fields, CLI changes, `aiohttp`/`requests` interception, and any change to recording or streaming logic.

## Acceptance

- `pytest`, `mypy --strict` and `ruff check` are all green. Existing tests are unmodified.
- The README documents `passthrough_hosts` (with the FastAPI `ASGITransport` example), `normalizers` (with the LiteLLM tool-call example), `set_defaults` (with a `conftest.py` example), and the new scrubbing defaults.
- A single commit, version `0.2.0`, with a CHANGELOG entry that lists the scrubbing change under "Security".
