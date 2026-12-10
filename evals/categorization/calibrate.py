"""Calibrate the kNN distance cutoff without touching the eval set.

Leave-one-merchant-out over a demo user's labelled history: each merchant is treated as unseen,
its nearest neighbours come from *other* merchants only, and we report precision/coverage of the
kNN vote per cutoff. Pick the largest cutoff with precision >= ~0.85.

    cd backend && PYTHONPATH=..:. uv run python -m evals.categorization.calibrate
"""

from __future__ import annotations

import asyncio

import numpy as np
from sqlalchemy import select

from app.core.settings import get_settings
from app.db.models import Category, Transaction
from app.db.session import Database
from app.llm.factory import build_gateway
from app.ml.categorizer import KnnStage, Neighbor
from app.repositories.users import UserRepository
from app.services.categorization import CategorizationService

CUTOFFS = (0.08, 0.10, 0.12, 0.15, 0.20, 0.25, 0.30, 0.35)


async def main(email: str = "asha@finpilot.dev") -> None:
    settings = get_settings()
    db = Database(settings)
    gateway = build_gateway(settings, None)
    try:
        async with db.session() as s:
            user = await UserRepository(s).by_email(email)
            if user is None:
                raise SystemExit("run `make seed` first")
            uid = user.id
        async with db.session(uid) as s:
            await CategorizationService(s, uid, gateway).backfill_embeddings()
            rows = (
                await s.execute(
                    select(Transaction.merchant_norm, Category.name, Transaction.embedding)
                    .join(Category, Category.id == Transaction.category_id)
                    .where(Transaction.user_id == uid)
                )
            ).all()
    finally:
        await db.dispose()

    pool = [(m, c, np.asarray(e, dtype=float)) for m, c, e in rows]
    matrix = np.stack([p[2] for p in pool])
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    first: dict[str, int] = {}
    for i, (m, _, _) in enumerate(pool):
        first.setdefault(str(m), i)
    results: list[tuple[float, float, bool]] = []
    for merchant, i in first.items():
        distances = 1 - matrix @ matrix[i]
        idx = [j for j in np.argsort(distances) if pool[j][0] != merchant][:5]
        category, share, nearest = KnnStage.vote(
            [Neighbor(pool[j][1], float(distances[j])) for j in idx]
        )
        results.append((nearest, share, category == pool[i][1]))
    print(f"{len(results)} merchants (leave-one-merchant-out)")
    for cutoff in CUTOFFS:
        accepted = [ok for nearest, share, ok in results if nearest <= cutoff and share >= 0.6]
        precision = sum(accepted) / len(accepted) if accepted else 0.0
        print(
            f"cutoff {cutoff:.2f}: coverage {len(accepted):>3}/{len(results)}  "
            f"precision {precision:.2f}"
        )


if __name__ == "__main__":
    asyncio.run(main())
