"""RAG eval over the curated knowledge base.

    cd backend && PYTHONPATH=..:. uv run python -m evals.rag.run [--generate]

Retrieval (always), as ablations over the same questions:
* ``vector``: pgvector only;  ``fts``: Postgres full-text only;  ``hybrid``: RRF of both;
* ``hybrid+rerank``: plus the cross-encoder;  ``hybrid+rerank+mq``: plus multi-query rewriting.
Metrics: hit@k (an expected source article is in the top k), MRR, and fact recall (the share
of required facts that appear somewhere in the retrieved passages, the "context recall" signal).

Generation (``--generate``): the knowledge specialist answers from the best configuration.
* answer fact accuracy: all required facts appear in the answer;
* faithfulness (RAGAS definition): the judge model splits the answer into atomic claims and
  checks each against the retrieved passages; score = supported / total claims. The judge is
  the profile's ``judge`` task model (local: qwen2.5 7B), so treat it as indicative.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.settings import get_settings
from app.db.models import Chunk, Document
from app.db.session import Database
from app.llm.budget import CallContext
from app.llm.config import load_models_config
from app.llm.gateway import LLMGateway, StructuredOutputError
from app.rag.rerank import NoReranker, build_reranker
from app.rag.retrieval import HybridRetriever, RetrievalFilter, RetrievedChunk
from app.repositories.users import UserRepository
from evals.common import load_jsonl, write_result

DATASET = "rag.v1.jsonl"
DEMO_EMAIL = "asha@finpilot.dev"
TOP_K = 4


class Claims(BaseModel):
    claims: list[str] = Field(default_factory=list)


class Verdicts(BaseModel):
    supported: list[bool] = Field(default_factory=list)


def _facts_found(facts: list[list[str]], text: str) -> list[bool]:
    lower = text.lower().replace("\u2019", "'")
    return [any(alt.lower() in lower for alt in group) for group in facts]


async def _slugs(db: Database, user_id: Any, results: list[RetrievedChunk]) -> list[str]:
    if not results:
        return []
    async with db.session(user_id) as s:
        rows: dict[Any, Any] = dict(
            (
                await s.execute(
                    select(Document.id, Document.meta["slug"].astext).where(
                        Document.id.in_({r.document_id for r in results})
                    )
                )
            ).all()
        )
    return [str(rows.get(r.document_id)) for r in results]


class FtsOnly(HybridRetriever):
    async def search(
        self,
        session: Any,
        user_id: Any,
        question: str,
        filters: Any = None,
        *,
        top_k: int = 5,
        multi_query: bool = True,
        ctx: Any = None,
    ) -> Any:
        gateway, self.gateway = self.gateway, None
        try:
            return await super().search(
                session, user_id, question, filters, top_k=top_k, multi_query=False, ctx=ctx
            )
        finally:
            self.gateway = gateway


class VectorOnly(HybridRetriever):
    async def _text_ids(self, *args: Any, **kwargs: Any) -> list[Any]:
        return []


async def retrieval_eval(
    db: Database, user_id: Any, gateway: LLMGateway, cases: list[dict[str, Any]], reranker_name: str
) -> dict[str, Any]:
    reranker = build_reranker(reranker_name)
    configs: dict[str, tuple[HybridRetriever, bool]] = {
        "vector": (VectorOnly(gateway, NoReranker(), rewrites=0), False),
        "fts": (FtsOnly(gateway, NoReranker(), rewrites=0), False),
        "hybrid": (HybridRetriever(gateway, NoReranker(), rewrites=0), False),
        "hybrid+rerank": (HybridRetriever(gateway, reranker, rewrites=0), False),
        "hybrid+rerank+mq": (HybridRetriever(gateway, reranker, rewrites=2), True),
    }
    out: dict[str, Any] = {}
    for name, (retriever, mq) in configs.items():
        hits, rr, recall, latency, per_case = [], [], [], [], []
        for c in cases:
            async with db.session(user_id) as s:
                start = time.perf_counter()
                results, trace = await retriever.search(
                    s,
                    user_id,
                    c["question"],
                    RetrievalFilter(scope="kb"),
                    top_k=TOP_K,
                    multi_query=mq,
                    ctx=CallContext(user_id=user_id, agent="eval"),
                )
                latency.append((time.perf_counter() - start) * 1000)
            slugs = await _slugs(db, user_id, results)
            rank = next((i for i, sl in enumerate(slugs, 1) if sl in c["sources"]), None)
            hits.append(rank is not None)
            rr.append(1.0 / rank if rank else 0.0)
            found = _facts_found(c["facts"], "\n".join(r.content for r in results))
            recall.append(sum(found) / len(found))
            per_case.append(
                {
                    "id": c["id"],
                    "rank": rank,
                    "slugs": slugs,
                    "queries": trace.queries,
                    "reranker": trace.reranker,
                }
            )
        out[name] = {
            f"hit@{TOP_K}": round(sum(hits) / len(hits), 4),
            "mrr": round(statistics.mean(rr), 4),
            "fact_recall": round(statistics.mean(recall), 4),
            "latency_ms_p50": round(statistics.median(latency), 1),
            "cases": per_case,
        }
        print(
            f"{name:<18} hit@{TOP_K}={out[name][f'hit@{TOP_K}']:.3f} mrr={out[name]['mrr']:.3f} "
            f"fact_recall={out[name]['fact_recall']:.3f} p50={out[name]['latency_ms_p50']}ms",
            flush=True,
        )
    # a reranker that failed to load silently degrades to fused order: say so in the report
    out["reranker_unavailable"] = getattr(reranker, "unavailable", None)
    return out


async def faithfulness(gateway: LLMGateway, answer: str, contexts: list[str]) -> float | None:
    ctx = CallContext(agent="judge")
    try:
        claims = await gateway.structured(
            "judge",
            [
                {
                    "role": "user",
                    "content": (
                        "Split this answer into short, self-contained factual claims (skip "
                        "greetings, advice to verify, and source names)."
                        f"\n\nAnswer:\n{answer}"
                    ),
                }
            ],
            Claims,
            ctx=ctx,
        )
        if not claims.claims:
            return 1.0
        context = "\n\n".join(contexts)[:9000]
        listed = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims.claims))
        verdicts = await gateway.structured(
            "judge",
            [
                {
                    "role": "user",
                    "content": (
                        "For each claim, answer true only if it can be directly inferred from "
                        "the context; otherwise false. Return one boolean per claim, in order."
                        f"\n\nContext:\n{context}\n\nClaims:\n{listed}"
                    ),
                }
            ],
            Verdicts,
            ctx=ctx,
        )
    except StructuredOutputError:
        return None
    marks = verdicts.supported[: len(claims.claims)]
    return sum(marks) / len(claims.claims) if marks else None


async def generation_eval(
    db: Database, user_id: Any, gateway: LLMGateway, cases: list[dict[str, Any]], reranker_name: str
) -> dict[str, Any]:
    from app.agents.deps import AgentDeps
    from app.agents.react import run_specialist
    from app.agents.specialists import SPECIALISTS
    from app.tools import default_registry

    retriever = HybridRetriever(gateway, build_reranker(reranker_name), rewrites=2)
    rows = []
    for c in cases:
        # one AgentDeps per question: each is its own request with its own LLM-call budget
        deps = AgentDeps(
            user_id=user_id,
            thread_id=f"eval-rag-{c['id']}",
            db=db,
            gateway=gateway,
            registry=default_registry(),
            services={"retriever": retriever},
        )
        start = time.perf_counter()
        outcome = await run_specialist(
            SPECIALISTS["knowledge"],
            c["question"],
            deps,
            history=[],
            summary=None,
            memories=[],
            tool_calls_so_far=0,
            proposal=None,
            emit=lambda _e: None,
        )
        contexts = [
            p["excerpt"]
            for e in outcome.ledger
            if e["ok"] and e["output"]
            for p in e["output"].get("results", [])
        ]
        found = _facts_found(c["facts"], outcome.answer)
        faith = await faithfulness(gateway, outcome.answer, contexts) if contexts else 0.0
        rows.append(
            {
                "id": c["id"],
                "answer": outcome.answer,
                "facts_ok": all(found),
                "faithfulness": faith,
                "used_search": bool(contexts),
                "latency_s": round(time.perf_counter() - start, 2),
            }
        )
        print(
            f"{'PASS' if all(found) else 'FAIL'} {c['id']} faith={faith} {rows[-1]['latency_s']}s",
            flush=True,
        )
    scored = [r["faithfulness"] for r in rows if r["faithfulness"] is not None]
    return {
        "answer_fact_accuracy": round(sum(r["facts_ok"] for r in rows) / len(rows), 4),
        "faithfulness": round(statistics.mean(scored), 4) if scored else None,
        "faithfulness_scored": len(scored),
        "search_usage": round(sum(r["used_search"] for r in rows) / len(rows), 4),
        "latency_s_p50": round(statistics.median(r["latency_s"] for r in rows), 2),
        "cases": rows,
    }


async def run(generate: bool, reranker: str) -> dict[str, Any]:
    settings = get_settings()
    db = Database(settings)
    gateway = LLMGateway(
        load_models_config(
            settings.models_config_path, settings.model_profile, settings.ollama_base_url
        )
    )
    cases = load_jsonl(DATASET)
    try:
        async with db.session() as s:
            user = await UserRepository(s).by_email(DEMO_EMAIL)
            if user is None:
                raise SystemExit(f"{DEMO_EMAIL} not found: run `make seed` first")
            user_id = user.id
        async with db.session(user_id) as s:
            missing = await s.scalar(
                select(Chunk.id).where(Chunk.user_id.is_(None), Chunk.embedding.is_(None)).limit(1)
            )
            if missing is not None:
                raise SystemExit("KB chunks without embeddings: run ingest_kb --embed-missing")
        report: dict[str, Any] = {
            "dataset": DATASET,
            "n": len(cases),
            "top_k": TOP_K,
            "profile": settings.model_profile,
            "reranker": reranker,
        }
        report["retrieval"] = await retrieval_eval(db, user_id, gateway, cases, reranker)
        if generate:
            report["generation"] = await generation_eval(db, user_id, gateway, cases, reranker)
    finally:
        await db.dispose()
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--reranker", default="fastembed")
    args = parser.parse_args()
    report = asyncio.run(run(args.generate, args.reranker))
    print(f"-> {write_result('rag', report)}")


if __name__ == "__main__":
    main()
