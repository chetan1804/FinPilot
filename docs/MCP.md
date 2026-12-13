# finpilot-mcp: NetFinMantra tools over MCP

`finpilot-mcp` exposes NetFinMantra's typed finance tools to MCP clients such as Claude Desktop. It
uses the same tool registry, argument validation, auth and Postgres row-level security as the web
app and the agents (ADR 0012), so a client sees exactly the data of the user who owns the token.

## Tools

| Tool | Kind | What it does |
|---|---|---|
| `get_spending_summary`, `compare_periods`, `explain_month` | read | Totals by category, merchant, month or account; period comparisons; drivers of a month |
| `list_transactions`, `list_categories` | read | Filtered transactions; the category list |
| `budget_status`, `forecast_month_end` | read | Budget usage; projected month-end spend with a range |
| `find_subscriptions`, `detect_anomalies` | read | Recurring charges and price changes; unusual or duplicate charges |
| `run_safe_sql` | read | Natural-language question answered by validated, read-only SQL under RLS |
| `search_knowledge`, `list_documents`, `read_receipt` | read | Cited Indian personal-finance knowledge base; the user's documents and receipts |
| `create_budget`, `set_goal`, `add_transaction`, `recategorize` | write | **Propose** a change: returns a preview and a `proposal_id`, changes nothing |
| `confirm_action` | write | Executes a pending proposal after the user approves it (single use, expires in 10 min) |

Write tools never act in one step. The model has to show the preview to the user and then call
`confirm_action`, which mirrors the in-app confirmation card. Claude Desktop also asks the user
before each tool call.

## 1. Create a personal API token

Tokens start with `fp_`, are stored hashed, carry scopes (`read`, `write`) and can be revoked.

```bash
# log in, then create a token (or use the OpenAPI docs at http://localhost:8001/docs)
ACCESS=$(curl -s localhost:8001/auth/login -H 'content-type: application/json' \
  -d '{"email":"<you>","password":"<password>"}' | jq -r .access_token)
curl -s localhost:8001/auth/api-tokens -H "Authorization: Bearer $ACCESS" \
  -H 'content-type: application/json' -d '{"name":"claude-desktop","scopes":["read","write"]}'
# -> {"token": "fp_...", ...}  shown once; revoke with DELETE /auth/api-tokens/{id}
```

Use `"scopes": ["read"]` for a read-only assistant.

## 2. Claude Desktop (stdio)

Add this to `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`):

```json
{
  "mcpServers": {
    "finpilot": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/FinPilot/backend", "finpilot-mcp"],
      "env": { "FINPILOT_API_TOKEN": "fp_..." }
    }
  }
}
```

The server reads the same settings as the API (`backend/.env` or the environment). The
defaults match the local `docker compose` stack: Postgres on 5434, Redis on 6380 and Ollama on
11434. For other setups add `DATABASE_URL`, `DATABASE_READONLY_URL`, `REDIS_URL` and
`MODEL_PROFILE` to `env`. Restart Claude
Desktop; "finpilot" then appears in the tools menu. Logs go to stderr, which Claude Desktop
writes to its MCP log file. stdout carries the protocol.

## 3. Remote clients (streamable HTTP)

```bash
cd backend && uv run finpilot-mcp --transport http --host 0.0.0.0 --port 8765
```

- Every request needs `Authorization: Bearer fp_...`. Requests without one get a 401 before
  they reach MCP, and the token is checked again on every tool call.
- The server is stateless, so it scales horizontally behind a load balancer.
- Run it behind TLS (Cloud Run gives you this) and keep the token in the client's secret store.

## How it is tested

`backend/tests/integration/test_mcp.py` covers:
- auth failures;
- scopes;
- the propose, confirm and single-use flow;
- that a proposal can't be confirmed with another user's token;
- RLS isolation;
- tool errors for invalid arguments;
- an end-to-end test that spawns `python -m app.mcp.server` over stdio and speaks the MCP
  protocol to it with the official client: initialize, list tools, call a read tool, then
  propose and confirm a write.
