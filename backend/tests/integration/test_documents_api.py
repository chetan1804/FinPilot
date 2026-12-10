"""Document upload, receipt extraction (vision model faked) and the knowledge/document tools."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any, cast

import httpx
import pytest

from app.db.session import Database
from app.llm.gateway import LLMGateway
from app.rag.ingest import IngestService
from app.rag.retrieval import HybridRetriever
from app.schemas.documents import ReceiptExtraction, ReceiptLine
from app.services.receipts import ReceiptService
from app.tools import ToolContext, default_registry
from tests.integration.test_rag import HashEmbedder

pytestmark = pytest.mark.integration
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class FakeVision(HashEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[Any] = []

    async def structured(
        self, task: str, messages: list[dict[str, Any]], schema: type[Any], **_: Any
    ) -> Any:
        self.seen.append((task, messages))
        return ReceiptExtraction(
            merchant="Cafe Monsoon",
            merchant_confidence=0.95,
            date=date(2026, 11, 20),
            date_confidence=0.9,
            total=Decimal("315.00"),
            total_confidence=0.7,
            tax=Decimal("15.00"),
            items=[
                ReceiptLine(description="Masala Chai", amount=Decimal("90")),
                ReceiptLine(description="Paneer Sandwich", amount=Decimal("210")),
            ],
            category_guess="Food & Dining",
        )


@pytest.fixture
def fakes(app: Any) -> Iterator[FakeVision]:
    saved = (app.state.ingest, app.state.receipts)
    vision = FakeVision()
    ingest = IngestService(cast(LLMGateway, vision))
    app.state.ingest = ingest
    app.state.receipts = ReceiptService(cast(LLMGateway, vision), ingest)
    yield vision
    app.state.ingest, app.state.receipts = saved


async def test_upload_list_delete_document(
    client: httpx.AsyncClient, auth: dict[str, str], fakes: FakeVision
) -> None:
    files = {
        "file": ("budget-notes.md", b"# My plan\n\nSave for a scooter by June.", "text/markdown")
    }
    r = await client.post("/documents", files=files, headers=auth)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["created"] and body["embedded"] and body["chunks"] == 1
    again = await client.post("/documents", files=files, headers=auth)
    assert again.json()["created"] is False
    listed = (await client.get("/documents", headers=auth)).json()
    assert [d["title"] for d in listed] == ["budget-notes.md"]
    bad = await client.post(
        "/documents", files={"file": ("x.exe", b"MZ", "application/x-exe")}, headers=auth
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unsupported_document"
    assert (
        await client.delete(f"/documents/{body['document_id']}", headers=auth)
    ).status_code == 204
    assert (await client.get("/documents", headers=auth)).json() == []


async def test_receipt_extraction_and_document_tools(
    client: httpx.AsyncClient, app: Any, fakes: FakeVision
) -> None:
    from tests.conftest import register_and_login

    user = await register_and_login(client, "receipts")
    auth = {"Authorization": user["Authorization"]}
    r = await client.post(
        "/documents/receipts", files={"file": ("bill.png", PNG, "image/png")}, headers=auth
    )
    assert r.status_code == 201, r.text
    out = r.json()
    draft = out["draft"]
    assert draft["merchant"] == "Cafe Monsoon" and draft["amount"] == "315.00"
    assert draft["checks"]["total_matches_items"] and draft["needs_review"] == []
    task, messages = fakes.seen[0]
    assert task == "extraction_vision"
    assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    dup = await client.post(
        "/documents/receipts", files={"file": ("bill.png", PNG, "image/png")}, headers=auth
    )
    assert dup.json()["created"] is False and len(fakes.seen) == 1
    not_image = await client.post(
        "/documents/receipts", files={"file": ("x.pdf", b"%PDF", "application/pdf")}, headers=auth
    )
    assert not_image.status_code == 422

    me = (await client.get("/auth/me", headers=auth)).json()
    ctx = ToolContext(
        user_id=uuid.UUID(me["id"]),
        db=cast(Database, app.state.db),
        services={"retriever": HybridRetriever(cast(LLMGateway, fakes), rewrites=0)},
    )
    registry = default_registry()
    receipt = await registry.invoke("read_receipt", {}, ctx)
    assert receipt.ok and receipt.data is not None and receipt.data["merchant"] == "Cafe Monsoon"
    docs = await registry.invoke("list_documents", {"doc_type": "receipt"}, ctx)
    assert docs.data is not None and len(docs.data["documents"]) == 1
    found = await registry.invoke(
        "search_knowledge", {"query": "paneer sandwich receipt", "scope": "mine"}, ctx
    )
    assert found.ok and found.data is not None
    assert found.data["results"][0]["doc_type"] == "receipt"
    nothing = await registry.invoke(
        "search_knowledge", {"query": "qwertyuiop zxcvb", "scope": "mine"}, ctx
    )
    assert nothing.error is not None and nothing.error["error"] == "no_results"
