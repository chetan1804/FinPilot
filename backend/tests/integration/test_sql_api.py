from __future__ import annotations

import httpx
import pytest

pytestmark = pytest.mark.integration


async def test_run_sql_endpoint(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    ok = await client.post(
        "/sql/run", json={"sql": "SELECT count(*) AS n FROM v_transactions"}, headers=auth
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["columns"] == ["n"] and body["rows"] == [[0]]  # fresh user: no rows
    assert "analytics.v_transactions" in body["sql"] and body["sql"].endswith("LIMIT 500")


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("DELETE FROM transactions", "not_select"),
        ("SELECT * FROM users", "forbidden_table"),
        ("SELECT pg_sleep(5) FROM v_transactions", "forbidden_function"),
    ],
)
async def test_run_sql_rejects(
    client: httpx.AsyncClient, auth: dict[str, str], sql: str, code: str
) -> None:
    r = await client.post("/sql/run", json={"sql": sql}, headers=auth)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code


async def test_sql_requires_auth(client: httpx.AsyncClient) -> None:
    r = await client.post("/sql/run", json={"sql": "SELECT 1 FROM v_goals"})
    assert r.status_code == 401
