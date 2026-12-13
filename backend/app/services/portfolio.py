"""Mutual fund portfolio (ADR-0017): import statements, value holdings, returns, SIPs, history.

Valuation uses the latest stored NAV per scheme. NAVs come from the AMFI daily file (worker job
``refresh_navs``), from a CAS statement's closing NAVs and from the NAV on each transaction, so a
freshly imported statement is valued even before the next AMFI refresh.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError, ValidationFailedError
from app.db.models import MfScheme, MfSource, MfTransaction
from app.ingest.mf import (
    AmfiNav,
    MfFormatError,
    ParsedStatement,
    parse_cas_pdf,
    parse_mf_csv,
)
from app.portfolio.analytics import (
    Txn,
    asset_class,
    detect_sip,
    month_ends,
    nav_on,
    net_invested_on,
    plan_of,
    replay,
    scheme_cashflows,
    units_on,
    xirr,
)
from app.repositories.portfolio import PortfolioRepository
from app.repositories.users import UserRepository
from app.schemas.portfolio import (
    AllocationSlice,
    HoldingDetail,
    HoldingOut,
    MfImportSummary,
    MfTxnOut,
    PortfolioHistory,
    PortfolioPoint,
    PortfolioSummary,
    SipOut,
)

MAX_FILE_ROWS = 20_000
STALE_AFTER_DAYS = 7
MAX_HISTORY_POINTS = 60


def r0(value: float | Decimal) -> Decimal:
    return Decimal(round(float(value)))


def p2(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(round(value, 2)))


def _pct(part: float, whole: float) -> Decimal | None:
    return p2(part / whole * 100) if whole else None


def to_txn(t: MfTransaction) -> Txn:
    return Txn(t.txn_date, t.txn_type.value, float(t.amount), float(t.units), float(t.nav))


class PortfolioService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.repo = PortfolioRepository(session)

    # -------------------------------------------------------------- import

    async def import_statement(
        self, data: bytes, filename: str, password: str | None = None
    ) -> MfImportSummary:
        """Import a CAS PDF or a NetFinMantra CSV. Idempotent: re-importing adds nothing."""
        try:
            if data[:5] == b"%PDF-":
                parsed = parse_cas_pdf(data, password)
            elif filename.lower().endswith(".pdf"):
                raise MfFormatError("not a PDF file")
            else:
                parsed = parse_mf_csv(data)
        except MfFormatError as exc:
            code = "cas_password" if "password" in str(exc) else "unsupported_statement"
            raise ValidationFailedError(str(exc), code=code) from exc
        if len(parsed.records) > MAX_FILE_ROWS:
            raise ValidationFailedError(f"more than {MAX_FILE_ROWS} transactions; split the file")
        return await self.store(parsed, MfSource(parsed.kind))

    async def store(self, parsed: ParsedStatement, source: MfSource) -> MfImportSummary:
        names: dict[str, str] = {}
        for rec in parsed.records:
            names.setdefault(rec.isin, rec.scheme_name)
        scheme_rows = []
        for isin, name in names.items():
            meta = parsed.scheme_meta.get(isin, {})
            scheme_rows.append(
                {
                    "isin": isin,
                    "name": name[:255],
                    "amc": meta.get("amc"),
                    "category": meta.get("category"),
                    "asset_class": asset_class(meta.get("category"), name),
                    "plan": plan_of(name),
                }
            )
        added = await self.repo.add_schemes(scheme_rows)

        nav_rows = [
            {"isin": r.isin, "nav_date": r.txn_date, "nav": r.nav, "source": "txn"}
            for r in parsed.records
        ]
        nav_rows += [
            {"isin": isin, "nav_date": d, "nav": nav, "source": source.value}
            for isin, d, nav in parsed.navs
        ]
        # one row per (isin, day) per INSERT, or Postgres rejects the batch
        unique_navs = list({(n["isin"], n["nav_date"]): n for n in nav_rows}.values())
        await self.repo.add_navs(unique_navs)

        hashes = parsed.import_hashes(str(self.user_id))
        rows = [
            {
                "user_id": self.user_id,
                "isin": r.isin,
                "folio": r.folio[:40],
                "txn_date": r.txn_date,
                "txn_type": r.txn_type,
                "amount": r.amount,
                "units": r.units,
                "nav": r.nav,
                "source": source,
                "import_hash": h,
            }
            for r, h in zip(parsed.records, hashes, strict=True)
        ]
        inserted = await self.repo.insert_transactions(rows)
        if inserted:
            await UserRepository(self.s).bump_data_version(self.user_id)
        return MfImportSummary(
            kind="cas" if parsed.kind == "cas" else "csv",
            rows_total=len(parsed.records) + len(parsed.errors),
            rows_imported=len(inserted),
            rows_duplicate=len(parsed.records) - len(inserted),
            rows_invalid=len(parsed.errors),
            schemes_added=added,
            errors=parsed.errors[:20],
        )

    # -------------------------------------------------------------- valuation

    async def _load(
        self, isin: str | None = None
    ) -> tuple[dict[str, list[MfTransaction]], dict[str, MfScheme]]:
        by_isin: dict[str, list[MfTransaction]] = defaultdict(list)
        schemes: dict[str, MfScheme] = {}
        for t in await self.repo.transactions(self.user_id, isin):
            by_isin[t.isin].append(t)
            schemes[t.isin] = t.scheme
        return dict(by_isin), schemes

    async def holdings(self, include_closed: bool = False) -> list[HoldingOut]:
        by_isin, schemes = await self._load()
        return await self._holdings(by_isin, schemes, include_closed)

    async def _holdings(
        self,
        by_isin: dict[str, list[MfTransaction]],
        schemes: dict[str, MfScheme],
        include_closed: bool,
    ) -> list[HoldingOut]:
        navs = await self.repo.latest_navs(by_isin)
        as_of_default = today()
        rows: list[HoldingOut] = []
        for isin, txns_db in by_isin.items():
            txns = [to_txn(t) for t in txns_db]
            pos = replay(txns)
            if pos.units <= 0 and not include_closed:
                continue
            latest = navs.get(isin, [])
            nav = float(latest[0][1]) if latest else None
            nav_date = latest[0][0] if latest else None
            value = pos.units * nav if nav is not None else pos.cost
            as_of = nav_date or as_of_default
            day_change = (
                pos.units * (float(latest[0][1]) - float(latest[1][1]))
                if len(latest) >= 2
                else None
            )
            rate = xirr(scheme_cashflows(txns, value, as_of))
            sip = detect_sip(txns, as_of_default)
            scheme = schemes[isin]
            gain = value - pos.cost
            rows.append(
                HoldingOut(
                    isin=isin,
                    scheme_name=scheme.name,
                    amc=scheme.amc,
                    category=scheme.category,
                    asset_class=scheme.asset_class,
                    plan=scheme.plan,
                    folios=sorted({t.folio for t in txns_db}),
                    units=Decimal(str(round(pos.units, 3))),
                    nav=Decimal(str(round(nav, 4))) if nav is not None else None,
                    nav_date=nav_date,
                    current_value=r0(value),
                    invested=r0(pos.cost),
                    unrealised_gain=r0(gain),
                    unrealised_gain_pct=_pct(gain, pos.cost),
                    realised_gain=r0(pos.realised_gain),
                    xirr_pct=p2(rate * 100) if rate is not None else None,
                    day_change=r0(day_change) if day_change is not None else None,
                    avg_holding_days=pos.avg_holding_days(as_of),
                    weight_pct=Decimal(0),
                    sip=SipOut(
                        isin=isin,
                        scheme_name=scheme.name,
                        amount=r0(sip.amount),
                        day_of_month=sip.day_of_month,
                        start=sip.start,
                        last=sip.last,
                        instalments=sip.instalments,
                        active=sip.active,
                    )
                    if sip
                    else None,
                )
            )
        total = float(sum(h.current_value for h in rows))
        for h in rows:
            h.weight_pct = _pct(float(h.current_value), total) or Decimal(0)
        rows.sort(key=lambda h: h.current_value, reverse=True)
        return rows

    async def summary(self) -> PortfolioSummary:
        by_isin, schemes = await self._load()
        everything = await self._holdings(by_isin, schemes, include_closed=True)
        held = [h for h in everything if h.units > 0]

        value = float(sum(h.current_value for h in held))
        cost = float(sum(h.invested for h in held))
        realised = float(sum(h.realised_gain for h in everything))
        dated = [h.nav_date for h in held if h.nav_date]
        as_of = max(dated) if dated else None
        flows = []
        for isin, txns_db in by_isin.items():
            h = next((x for x in held if x.isin == isin), None)
            flows += scheme_cashflows(
                [to_txn(t) for t in txns_db],
                float(h.current_value) if h else 0.0,
                as_of or today(),
            )
        rate = xirr(flows)
        changes = [float(h.day_change) for h in held if h.day_change is not None]
        day_change = sum(changes) if changes else None

        def slices(key: str) -> list[AllocationSlice]:
            agg: dict[str, float] = defaultdict(float)
            for h in held:
                agg[str(getattr(h, key) or "Other")] += float(h.current_value)
            return [
                AllocationSlice(key=k, value=r0(v), pct=_pct(v, value) or Decimal(0))
                for k, v in sorted(agg.items(), key=lambda kv: -kv[1])
            ]

        sips = [h.sip for h in everything if h.sip is not None]
        sips.sort(key=lambda s: (not s.active, -s.amount))
        stale_cutoff = (as_of or today()) - timedelta(days=STALE_AFTER_DAYS)
        notes = [
            "values use the latest NAV stored for each scheme",
            "invested is the FIFO cost of units still held; realised gain is on units sold",
            "XIRR is annualised and includes redemptions; taxes and exit loads are not modelled",
        ]
        return PortfolioSummary(
            as_of=as_of,
            current_value=r0(value),
            invested=r0(cost),
            unrealised_gain=r0(value - cost),
            unrealised_gain_pct=_pct(value - cost, cost),
            realised_gain=r0(realised),
            xirr_pct=p2(rate * 100) if rate is not None else None,
            day_change=r0(day_change) if day_change is not None else None,
            day_change_pct=_pct(day_change, value - day_change)
            if day_change is not None and value - day_change
            else None,
            holdings_count=len(held),
            allocation_by_asset=slices("asset_class"),
            allocation_by_amc=slices("amc"),
            holdings=held,
            sips=sips,
            monthly_sip_total=r0(sum(float(s.amount) for s in sips if s.active)),
            stale_navs=[
                h.scheme_name for h in held if h.nav_date is None or h.nav_date < stale_cutoff
            ],
            notes=notes,
        )

    # -------------------------------------------------------------- history & detail

    async def _history(
        self, by_isin: dict[str, list[MfTransaction]], as_of: date | None = None
    ) -> list[PortfolioPoint]:
        if not by_isin:
            return []
        txns = {isin: [to_txn(t) for t in ts] for isin, ts in by_isin.items()}
        start = min(t.txn_date for ts in txns.values() for t in ts)
        navs = await self.repo.nav_history(txns)
        end = as_of or max((h[-1][0] for h in navs.values() if h), default=today())
        days = month_ends(start, end)
        if len(days) > MAX_HISTORY_POINTS:
            step = -(-len(days) // MAX_HISTORY_POINTS)
            days = days[::-1][::step][::-1]  # keep the latest point
        points = []
        for d in days:
            invested = value = 0.0
            for isin, ts in txns.items():
                invested += net_invested_on(ts, d)
                units = units_on(ts, d)
                if units:
                    nav = nav_on(navs.get(isin, []), d)
                    value += units * (nav or 0.0)
            points.append(
                PortfolioPoint(month=d.isoformat()[:7], invested=r0(invested), value=r0(value))
            )
        return points

    async def history(self) -> PortfolioHistory:
        by_isin, _ = await self._load()
        return PortfolioHistory(points=await self._history(by_isin))

    async def holding_detail(self, isin: str) -> HoldingDetail:
        by_isin, schemes = await self._load(isin)
        if isin not in by_isin:
            raise NotFoundError("no holding with that ISIN")
        holding = (await self._holdings(by_isin, schemes, include_closed=True))[0]
        return HoldingDetail(
            holding=holding,
            transactions=[
                MfTxnOut(
                    txn_date=t.txn_date,
                    txn_type=t.txn_type.value,
                    folio=t.folio,
                    amount=t.amount,
                    units=t.units,
                    nav=t.nav,
                )
                for t in reversed(by_isin[isin])
            ],
            history=await self._history(by_isin),
        )

    async def find_isin(self, query: str) -> list[tuple[str, str]]:
        """Holdings (ISIN, name) whose name or ISIN matches every word of ``query``."""
        words = [w for w in query.lower().replace("-", " ").split() if w not in {"fund", "the"}]
        _, schemes = await self._load()
        out = []
        for isin, s in schemes.items():
            hay = f"{s.name} {isin}".lower().replace("-", " ")
            if words and all(w in hay for w in words):
                out.append((isin, s.name))
        return out


class NavRefreshService:
    """Applies the AMFI daily NAV file to the schemes NetFinMantra knows (no user context needed:
    schemes and NAVs are shared reference data)."""

    def __init__(self, session: AsyncSession) -> None:
        self.repo = PortfolioRepository(session)

    async def apply(self, navs: list[AmfiNav]) -> dict[str, int]:
        known = await self.repo.all_scheme_isins()
        relevant = [n for n in navs if n.isin in known]
        for n in relevant:
            await self.repo.update_scheme(
                n.isin,
                {
                    "amfi_code": n.amfi_code,
                    "amc": n.amc,
                    "category": n.category,
                    "asset_class": asset_class(n.category, n.name),
                },
            )
        written = await self.repo.add_navs(
            [
                {"isin": n.isin, "nav_date": n.nav_date, "nav": n.nav, "source": "amfi"}
                for n in relevant
            ],
            overwrite=True,
        )
        return {"schemes": len(relevant), "navs": written}
