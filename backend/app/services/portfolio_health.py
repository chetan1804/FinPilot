"""Portfolio health check (ADR-0021): costs, regular vs direct plans, overlap and look-through
concentration for the funds a user holds. The maths is in ``app.portfolio.health``."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.money import format_inr
from app.portfolio.health import (
    ASSUMED_RETURN_PCT,
    OVERLAP_HIGH_PCT,
    OVERLAP_NOTE_PCT,
    STOCK_CONCENTRATION_PCT,
    DirectSaving,
    Exposure,
    Fund,
    Overlap,
    direct_saving,
    direct_twin_name,
    equity_funds,
    exposures,
    overlaps,
    same_category,
    sector_split,
    weighted_ter,
)
from app.repositories.portfolio import PortfolioRepository
from app.schemas.portfolio_health import (
    DirectSavingOut,
    ExposureOut,
    Finding,
    FundCost,
    OverlapOut,
    PortfolioHealth,
    SectorOut,
)
from app.services.portfolio import PortfolioService


def r0(v: float | Decimal) -> Decimal:
    return Decimal(round(float(v)))


def d1(v: float) -> Decimal:
    return Decimal(str(round(v, 1)))


def d2(v: float) -> Decimal:
    return Decimal(str(round(v, 2)))


def inr(v: float | Decimal) -> str:
    return format_inr(r0(v)).removesuffix(".00")


_PLAN_SUFFIX = re.compile(
    r"\s*-\s*(?P<plan>direct|regular)(\s+plan)?(\s*-\s*|\s+)(growth|idcw.*|dividend.*)?\s*$",
    re.IGNORECASE,
)


def short(name: str) -> str:
    """A compact fund label: 'Demo Mid Cap Fund - Regular Growth (synthetic)' -> 'Demo Mid Cap
    Fund (regular plan)'; direct plans drop the suffix."""
    name = name.replace(" (synthetic)", "")
    m = _PLAN_SUFFIX.search(name)
    if not m:
        return name
    base = name[: m.start()]
    return f"{base} (regular plan)" if m.group("plan").lower() == "regular" else base


CLEAN = Finding(
    kind="clean",
    severity="good",
    title="Nothing stands out",
    detail="No regular plans with a cheaper direct plan, no heavy overlap and no single stock "
    "above the concentration mark.",
)


def _regular(ds: DirectSaving) -> Finding:
    gap = ds.regular_ter - ds.direct_ter
    return Finding(
        kind="regular_plan",
        severity="warn",
        title=f"Regular plan: {short(ds.name).removesuffix(' (regular plan)')}",
        detail=(
            f"The direct plan of the same fund charges {gap:.2f}% a year less "
            f"({ds.direct_ter:.2f}% vs {ds.regular_ter:.2f}%). On today's value that is "
            f"{inr(ds.cost_per_year)} a year, about {inr(ds.horizon_difference)} over "
            f"{ds.horizon_years} years at an assumed {ds.assumed_return_pct:g}% gross return. "
            "Moving units across is a redemption: capital gains tax and any exit load apply."
        ),
        amount=r0(ds.cost_per_year),
    )


def _overlap(o: Overlap, names: dict[str, str]) -> Finding:
    return Finding(
        kind="overlap",
        severity="warn" if o.pct >= OVERLAP_HIGH_PCT else "info",
        title=f"{short(names[o.a])} and {short(names[o.b])} overlap {o.pct:g}%",
        detail=(
            f"They hold {o.common} of the same companies among their disclosed top holdings; "
            f"{o.pct:g}% of each fund is in stocks the other also holds."
        ),
    )


def _concentration(e: Exposure) -> Finding:
    return Finding(
        kind="concentration",
        severity="warn",
        title=f"{short(e.holding)} is {e.pct:g}% of your equity funds",
        detail=(
            f"Through {e.funds} fund(s) you have {inr(e.value)} in {short(e.holding)}, "
            f"{e.pct:g}% of your equity funds' disclosed holdings."
        ),
        amount=r0(e.value),
    )


def _same_category(category: str, group: list[Fund]) -> Finding:
    return Finding(
        kind="same_category",
        severity="info",
        title=f"{len(group)} funds in {category}",
        detail="; ".join(short(f.name) for f in group)
        + ". Funds in one category tend to hold similar stocks.",
    )


class PortfolioHealthService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.repo = PortfolioRepository(session)

    async def check(self) -> PortfolioHealth:
        held = [h for h in await PortfolioService(self.s, self.user_id).holdings() if h.units > 0]
        isins = [h.isin for h in held]
        schemes = await self.repo.schemes(isins)
        holdings = await self.repo.holdings(isins)
        funds = [
            Fund(
                isin=h.isin,
                name=h.scheme_name,
                category=h.category,
                asset_class=h.asset_class,
                plan=h.plan,
                value=float(h.current_value),
                expense_ratio_pct=(
                    float(ter)
                    if (ter := getattr(schemes.get(h.isin), "expense_ratio_pct", None)) is not None
                    else None
                ),
                holdings={
                    x.holding: (x.sector, float(x.weight_pct)) for x in holdings.get(h.isin, [])
                },
            )
            for h in held
        ]
        total = sum(f.value for f in funds)

        # regular plans and their direct twins
        twins_wanted = {f.isin: n for f in funds if (n := direct_twin_name(f.name))}
        twins = await self.repo.schemes_named(twins_wanted.values())
        savings = []
        for f in funds:
            twin = twins.get(twins_wanted.get(f.isin, "").lower())
            if twin is None:
                continue
            direct = Fund(
                twin.isin,
                twin.name,
                twin.category,
                f.asset_class,
                "direct",
                f.value,
                float(twin.expense_ratio_pct) if twin.expense_ratio_pct is not None else None,
            )
            if (ds := direct_saving(f, direct)) is not None:
                savings.append(ds)
        savings.sort(key=lambda d: -d.cost_per_year)

        pairs = overlaps(funds)
        expo = exposures(funds)
        covered = sum(f.value for f in funds if f.holdings)
        equity_value = sum(f.value for f in equity_funds(funds))
        names = {f.isin: f.name for f in funds}
        findings = [_regular(ds) for ds in savings]
        findings += [_overlap(o, names) for o in pairs if o.pct >= OVERLAP_NOTE_PCT]
        findings += [_concentration(e) for e in expo if e.pct >= STOCK_CONCENTRATION_PCT]
        findings += [_same_category(c, g) for c, g in same_category(funds).items()]
        if not findings and funds:
            findings.append(CLEAN)

        ter, ter_cov = weighted_ter(funds)
        known_cost = sum(f.value * (f.expense_ratio_pct or 0) / 100 for f in funds)
        notes = [
            "overlap and concentration use each fund's disclosed top holdings, so they are a lower "
            "bound",
            "cost projections assume a gross return by asset class (equity "
            f"{ASSUMED_RETURN_PCT['equity']:g}%), not a forecast",
            "facts about your funds, not advice: switching a fund is a sale with tax and exit "
            "loads to weigh",
        ]
        missing_ter = [short(f.name) for f in funds if f.expense_ratio_pct is None]
        if missing_ter:
            notes.append("no expense ratio stored for " + ", ".join(missing_ter))
        if funds and covered < total:
            notes.append("holdings aren't available for every fund; overlap covers the rest")
        return PortfolioHealth(
            as_of=today(),
            funds_count=len(funds),
            value=r0(total),
            weighted_ter_pct=d2(ter) if ter is not None else None,
            ter_coverage_pct=d1(ter_cov),
            annual_cost=r0(known_cost) if ter is not None else None,
            regular_extra_per_year=r0(sum(d.cost_per_year for d in savings)),
            holdings_coverage_pct=d1(covered / total * 100) if total else Decimal(0),
            findings=findings,
            direct_savings=[
                DirectSavingOut(
                    scheme_name=d.name,
                    direct_scheme_name=d.direct_name,
                    value=r0(d.value),
                    regular_ter_pct=d2(d.regular_ter),
                    direct_ter_pct=d2(d.direct_ter),
                    cost_per_year=r0(d.cost_per_year),
                    horizon_years=d.horizon_years,
                    assumed_return_pct=d1(d.assumed_return_pct),
                    horizon_difference=r0(d.horizon_difference),
                )
                for d in savings
            ],
            overlaps=[
                OverlapOut(fund_a=names[o.a], fund_b=names[o.b], pct=d1(o.pct), common=o.common)
                for o in pairs
            ],
            top_exposures=[
                ExposureOut(
                    holding=e.holding,
                    sector=e.sector,
                    value=r0(e.value),
                    pct=d2(e.pct),
                    funds=e.funds,
                )
                for e in expo[:10]
            ],
            sectors=[
                SectorOut(
                    sector=s,
                    value=r0(v),
                    pct=d1(v / equity_value * 100) if equity_value else Decimal(0),
                )
                for s, v in sector_split(funds)
            ],
            costs=[
                FundCost(
                    scheme_name=f.name,
                    plan=f.plan,
                    value=r0(f.value),
                    expense_ratio_pct=d2(f.expense_ratio_pct)
                    if f.expense_ratio_pct is not None
                    else None,
                    cost_per_year=r0(f.value * f.expense_ratio_pct / 100)
                    if f.expense_ratio_pct is not None
                    else None,
                )
                for f in sorted(funds, key=lambda f: -f.value)
            ],
            notes=notes,
        )
