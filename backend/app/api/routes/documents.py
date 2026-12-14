"""Document upload (RAG ingestion), receipt extraction, listing and deletion."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Request, Response, UploadFile
from sqlalchemy import select

from app.api.deps import SessionDep, UserIdDep, ai_budget, rate_limit
from app.api.errors import ErrorResponse
from app.core.errors import NotFoundError, ValidationFailedError
from app.db.models import Document
from app.llm.budget import CallContext
from app.rag.ingest import IngestService
from app.rag.parsing import UnsupportedDocumentError, parse_upload
from app.schemas.documents import DocumentIngestOut, DocumentOut, ReceiptOut
from app.services.finance import FinanceService
from app.services.receipts import IMAGE_TYPES, MAX_IMAGE_BYTES, ReceiptService

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
MAX_DOC_BYTES = 10 * 1024 * 1024


async def _read(file: UploadFile, limit: int) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailedError(f"file larger than {limit // (1024 * 1024)} MB")
    if not data:
        raise ValidationFailedError("empty file")
    return data


@router.post(
    "",
    response_model=DocumentIngestOut,
    status_code=201,
    summary="Upload a statement PDF/CSV or a note for search (RAG)",
)
async def upload_document(
    request: Request,
    session: SessionDep,
    user_id: UserIdDep,
    file: Annotated[UploadFile, File(description="PDF, CSV, TXT or MD")],
) -> DocumentIngestOut:
    data = await _read(file, MAX_DOC_BYTES)
    try:
        parsed = parse_upload(file.filename or "upload", file.content_type, data)
    except UnsupportedDocumentError as exc:
        raise ValidationFailedError(str(exc), code="unsupported_document") from exc
    ingest: IngestService = request.app.state.ingest
    result = await ingest.ingest(
        session,
        user_id=user_id,
        title=file.filename or "Document",
        doc_type=parsed.doc_type,
        text=parsed.text,
        source_uri=file.filename,
        mime_type=parsed.mime_type,
        date_from=parsed.date_from,
        date_to=parsed.date_to,
        meta=parsed.meta,
    )
    if result.created and not result.embedded:
        await request.app.state.arq.enqueue_job("embed_documents", str(user_id))
    return DocumentIngestOut(
        document_id=result.document_id,
        created=result.created,
        chunks=result.chunks,
        embedded=result.embedded,
        flagged_injection=result.flagged_injection,
        doc_type=parsed.doc_type,
    )


@router.post(
    "/receipts",
    response_model=ReceiptOut,
    status_code=201,
    summary="Extract a transaction draft from a receipt/invoice image",
    dependencies=[rate_limit("chat"), ai_budget()],  # type: ignore[list-item]
)
async def upload_receipt(
    request: Request,
    session: SessionDep,
    user_id: UserIdDep,
    file: Annotated[UploadFile, File(description="PNG, JPEG or WebP image")],
) -> ReceiptOut:
    mime = (file.content_type or "").lower()
    if mime not in IMAGE_TYPES:
        raise ValidationFailedError(
            "receipt must be a PNG, JPEG or WebP image", code="unsupported_document"
        )
    data = await _read(file, MAX_IMAGE_BYTES)
    service: ReceiptService = request.app.state.receipts
    categories = [
        c.name
        for c in await FinanceService(session, user_id).list_categories()
        if c.kind.value == "expense"
    ]
    return await service.process(
        session,
        user_id,
        data,
        mime,
        categories,
        file.filename,
        CallContext(user_id=user_id, agent="document"),
    )


@router.get("", response_model=list[DocumentOut], summary="List my documents")
async def list_documents(session: SessionDep, user_id: UserIdDep) -> list[DocumentOut]:
    docs = await session.scalars(
        select(Document)
        .where(Document.user_id == user_id)
        .order_by(Document.created_at.desc())
        .limit(200)
    )
    return [DocumentOut.model_validate(d, from_attributes=True) for d in docs]


@router.delete("/{document_id}", status_code=204, responses={404: {"model": ErrorResponse}})
async def delete_document(
    document_id: uuid.UUID, session: SessionDep, user_id: UserIdDep
) -> Response:
    doc = await session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if doc is None:
        raise NotFoundError("document not found")
    await session.delete(doc)
    return Response(status_code=204)
