"""Load expense ratios and disclosed top holdings for mutual fund schemes (ADR-0021).

    python -m app.scripts.load_fund_data --expense-ratios ter.csv --holdings holdings.csv

ter.csv:       isin,expense_ratio_pct
holdings.csv:  isin,holding,sector,weight_pct,as_of      (as_of: YYYY-MM-DD)

AMCs publish both every month (TER disclosures and monthly portfolios). Holdings for a scheme
replace what was stored for it. Rows for ISINs NetFinMantra doesn't know are skipped and counted.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core.logging import configure_logging, get_logger
from app.core.settings import get_settings
from app.db.session import Database
from app.repositories.portfolio import PortfolioRepository

log = get_logger(__name__)


def read_ratios(path: Path) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            try:
                ter = Decimal(row["expense_ratio_pct"].strip())
            except (InvalidOperation, KeyError, AttributeError):
                continue
            if Decimal(0) <= ter <= Decimal(5):
                out[row["isin"].strip().upper()] = ter
    return out


def read_holdings(path: Path) -> dict[str, tuple[date, list[tuple[str, str | None, Decimal]]]]:
    rows: dict[str, list[tuple[str, str | None, Decimal]]] = defaultdict(list)
    dates: dict[str, date] = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            try:
                isin = row["isin"].strip().upper()
                weight = Decimal(row["weight_pct"].strip())
                as_of = date.fromisoformat(row["as_of"].strip())
            except (InvalidOperation, KeyError, ValueError, AttributeError):
                continue
            name = (row.get("holding") or "").strip()[:160]
            if not name or not Decimal(0) < weight <= Decimal(100):
                continue
            rows[isin].append((name, (row.get("sector") or "").strip()[:80] or None, weight))
            dates[isin] = max(dates.get(isin, as_of), as_of)
    return {isin: (dates[isin], items) for isin, items in rows.items()}


async def load(ratios: Path | None, holdings: Path | None) -> dict[str, int]:
    db = Database(get_settings())
    counts = {"ratios": 0, "holdings_schemes": 0, "skipped": 0}
    try:
        async with db.session() as s:
            repo = PortfolioRepository(s)
            known = await repo.all_scheme_isins()
            if ratios:
                parsed = read_ratios(ratios)
                counts["skipped"] += len(set(parsed) - known)
                counts["ratios"] = await repo.set_expense_ratios(
                    {k: v for k, v in parsed.items() if k in known}
                )
            if holdings:
                for isin, (as_of, items) in read_holdings(holdings).items():
                    if isin not in known:
                        counts["skipped"] += 1
                        continue
                    await repo.replace_holdings(isin, as_of, items)
                    counts["holdings_schemes"] += 1
    finally:
        await db.dispose()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expense-ratios", type=Path)
    parser.add_argument("--holdings", type=Path)
    args = parser.parse_args()
    if not args.expense_ratios and not args.holdings:
        parser.error("give --expense-ratios, --holdings or both")
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    log.info("fund_data.loaded", **asyncio.run(load(args.expense_ratios, args.holdings)))


if __name__ == "__main__":
    main()
