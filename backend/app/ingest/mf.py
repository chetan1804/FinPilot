"""Parsers for mutual fund data (ADR-0017): the AMFI daily NAV file, CAMS/KFintech consolidated
account statements (CAS) and NetFinMantra's own CSV template.

All three produce plain records; the portfolio service stores them. No I/O happens here except
reading the bytes handed in.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.portfolio.analytics import OUTFLOW_TYPES

UNITS_Q = Decimal("0.0001")
MONEY_Q = Decimal("0.01")
ISIN_RE = re.compile(r"\b(IN[A-Z0-9]{10})\b")


class MfFormatError(ValueError):
    """The file is not a statement or CSV we can read."""


class CasPasswordError(MfFormatError):
    """The CAS PDF is encrypted and the password is missing or wrong."""


@dataclass(frozen=True)
class MfRecord:
    isin: str
    scheme_name: str
    folio: str
    txn_date: date
    txn_type: str
    amount: Decimal  # >= 0
    units: Decimal  # signed: + in, - out
    nav: Decimal

    def key(self) -> str:
        return "|".join(
            (
                self.isin,
                self.folio.replace(" ", ""),
                self.txn_date.isoformat(),
                self.txn_type,
                str(self.units.quantize(UNITS_Q)),
                str(self.amount.quantize(MONEY_Q)),
            )
        )


@dataclass
class ParsedStatement:
    kind: str  # "cas" | "csv"
    records: list[MfRecord] = field(default_factory=list)
    #: (isin, date, nav) valuations the statement reports (e.g. CAS closing NAVs)
    navs: list[tuple[str, date, Decimal]] = field(default_factory=list)
    #: isin -> extra scheme facts (amc, category) when the file carries them
    scheme_meta: dict[str, dict[str, str]] = field(default_factory=dict)
    errors: list[dict[str, object]] = field(default_factory=list)

    def import_hashes(self, user_id: str) -> list[str]:
        """Stable per-record hashes; identical records in one file get an occurrence number so a
        genuine repeat (two equal SIPs on one day) survives, and re-importing stays idempotent."""
        seen: Counter[str] = Counter()
        out: list[str] = []
        for r in self.records:
            k = r.key()
            seen[k] += 1
            out.append(hashlib.sha256(f"{user_id}|{k}|{seen[k]}".encode()).hexdigest())
        return out


def _dec(text: str) -> Decimal:
    cleaned = text.strip().replace(",", "").replace("(", "-").replace(")", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {text!r}") from exc


def _date(text: str) -> date:
    text = text.strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"not a date: {text!r}")


# ------------------------------------------------------------------ AMFI NAVAll.txt


@dataclass(frozen=True)
class AmfiNav:
    amfi_code: str
    isin: str
    name: str
    amc: str | None
    category: str | None
    nav: Decimal
    nav_date: date


_AMFI_SECTION = re.compile(r"^(?:Open|Close|Interval) Ended Schemes\s*\((.+)\)\s*$")


def parse_amfi_navs(text: str) -> list[AmfiNav]:
    """Parse AMFI's ``NAVAll.txt``: ``code;isin growth/payout;isin reinvest;name;nav;date`` rows
    under category headings and AMC names. One record per ISIN (a row can carry two)."""
    out: list[AmfiNav] = []
    category: str | None = None
    amc: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("Scheme Code"):
            continue
        section = _AMFI_SECTION.match(line)
        if section:
            category = section.group(1).strip()
            continue
        parts = line.split(";")
        if len(parts) < 6:
            amc = line  # an AMC heading
            continue
        code, isin_a, isin_b, name, nav_text, date_text = (p.strip() for p in parts[:6])
        try:
            nav = Decimal(nav_text)
            nav_date = _date(date_text)
        except (InvalidOperation, ValueError):
            continue  # "N.A." NAVs and malformed rows
        if nav <= 0:
            continue
        out.extend(
            AmfiNav(code, isin, name, amc, category, nav, nav_date)
            for isin in {isin_a, isin_b}
            if ISIN_RE.fullmatch(isin)
        )
    return out


# ------------------------------------------------------------------ CAS (CAMS / KFintech)

_NUM = r"\(?-?[\d,]+\.\d+\)?"
_CAS_TXN = re.compile(
    rf"^(?P<date>\d{{2}}-[A-Za-z]{{3}}-\d{{4}})\s+(?P<desc>.+?)\s+(?P<amount>{_NUM})\s+"
    rf"(?P<units>{_NUM})\s+(?P<nav>[\d,]+\.\d+)\s+(?P<balance>{_NUM})\s*$"
)
_CAS_FOLIO = re.compile(r"Folio No\s*:\s*(?P<folio>[A-Za-z0-9/ -]+?)(?=\s{2,}|\s+PAN|\s+KYC|$)")
_CAS_CLOSING = re.compile(
    r"Closing Unit Balance:\s*(?P<units>[\d,]+\.\d+).*?NAV on\s+(?P<date>\d{2}-[A-Za-z]{3}-\d{4})"
    r"\s*:\s*INR\s*(?P<nav>[\d,]+\.\d+)",
    re.I,
)
_SCHEME_PREFIX = re.compile(r"^[A-Z0-9]{2,8}-\s*")
_SCHEME_TRAILER = re.compile(r"\s*\((?:Non-Demat|Demat|formerly[^)]*)\)", re.I)


def classify_cas(description: str, units: Decimal) -> str:
    d = description.lower()
    if "switch" in d:
        return "switch_out" if units < 0 or "out" in d else "switch_in"
    if "reinvest" in d:
        return "dividend_reinvest"
    if units < 0 or "redemption" in d or "redeem" in d:
        return "redemption"
    if "systematic" in d or re.search(r"\bsip\b", d):
        return "sip"
    return "purchase"


def _scheme_name(text: str) -> str:
    name = text.split("ISIN")[0]
    name = _SCHEME_PREFIX.sub("", name.strip())
    name = _SCHEME_TRAILER.sub("", name)
    return name.strip(" -:")


def parse_cas_text(text: str) -> ParsedStatement:
    """Parse the text of a detailed CAS. Lines that are not folios, schemes, transactions or
    closing balances (headers, stamp duty, addresses) are ignored."""
    st = ParsedStatement("cas")
    folio: str | None = None
    isin: str | None = None
    scheme: str | None = None
    previous = ""
    for n, raw in enumerate(text.splitlines(), start=1):
        line = " ".join(raw.split())
        if not line:
            continue
        m = _CAS_FOLIO.search(line)
        if m:
            folio = m.group("folio").strip()
            previous = line
            continue
        m_isin = ISIN_RE.search(line) if "ISIN" in line else None
        if m_isin:
            isin = m_isin.group(1)
            head = line.split("ISIN")[0].strip(" -:")
            scheme = _scheme_name(line if len(head) >= 6 else f"{previous} {line}")
            previous = line
            continue
        m = _CAS_CLOSING.search(line)
        if m and isin:
            st.navs.append((isin, _date(m.group("date")), _dec(m.group("nav"))))
            previous = line
            continue
        m = _CAS_TXN.match(line)
        if m:
            if not (isin and folio and scheme):
                st.errors.append({"line": n, "error": "transaction before any folio/scheme"})
                continue
            try:
                units = _dec(m.group("units"))
                amount = abs(_dec(m.group("amount")))
                nav = _dec(m.group("nav"))
                txn_date = _date(m.group("date"))
            except ValueError as exc:
                st.errors.append({"line": n, "error": str(exc)})
                continue
            kind = classify_cas(m.group("desc"), units)
            signed = -abs(units) if kind in OUTFLOW_TYPES else abs(units)
            st.records.append(MfRecord(isin, scheme, folio, txn_date, kind, amount, signed, nav))
            continue
        previous = line
    if not st.records:
        raise MfFormatError(
            "no mutual fund transactions found; upload a detailed CAS from CAMS or KFintech"
        )
    return st


def pdf_text(data: bytes, password: str | None) -> str:
    """Text of a (possibly password-protected) PDF. CAS PDFs are encrypted with the password the
    investor chose when requesting the statement."""
    from pypdf import PdfReader
    from pypdf.errors import FileNotDecryptedError, PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and (not password or not reader.decrypt(password)):
            raise CasPasswordError(
                "this statement is password protected; enter the password you set when "
                "requesting it"
            )
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except FileNotDecryptedError as exc:
        raise CasPasswordError("wrong password for this statement") from exc
    except PdfReadError as exc:
        raise MfFormatError(f"not a readable PDF: {exc}") from exc


def parse_cas_pdf(data: bytes, password: str | None) -> ParsedStatement:
    return parse_cas_text(pdf_text(data, password))


# ------------------------------------------------------------------ CSV template

CSV_COLUMNS = ("date", "isin", "scheme_name", "folio", "type", "amount", "units", "nav")
CSV_TEMPLATE = (
    ",".join(CSV_COLUMNS)
    + "\n2026-01-05,INF000000001,Example Flexi Cap Fund - Direct Plan - Growth,12345678,sip,"
    "5000,98.765,50.6250\n"
)
_TYPE_ALIASES = {
    "buy": "purchase",
    "purchase": "purchase",
    "lumpsum": "purchase",
    "sip": "sip",
    "sell": "redemption",
    "redeem": "redemption",
    "redemption": "redemption",
    "switch_in": "switch_in",
    "switch in": "switch_in",
    "switch_out": "switch_out",
    "switch out": "switch_out",
    "dividend_reinvest": "dividend_reinvest",
    "idcw reinvest": "dividend_reinvest",
    "dividend_payout": "dividend_payout",
    "idcw paid": "dividend_payout",
}


def parse_mf_csv(data: bytes) -> ParsedStatement:
    """NetFinMantra's template: date, isin, scheme_name, folio, type, amount, units, nav (amount and
    units positive; the type gives the direction). Optional columns: amc, category."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise MfFormatError("the CSV must be UTF-8 text") from exc
    reader = csv.DictReader(io.StringIO(text))
    header = {h.strip().lower() for h in (reader.fieldnames or [])}
    missing = [c for c in CSV_COLUMNS if c not in header]
    if missing:
        raise MfFormatError(f"missing columns: {', '.join(missing)} (download the template)")
    st = ParsedStatement("csv")
    for n, row in enumerate(reader, start=2):
        r = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        try:
            isin = r["isin"].upper()
            if not ISIN_RE.fullmatch(isin):
                raise ValueError(f"not an ISIN: {r['isin']!r}")
            kind = _TYPE_ALIASES.get(r["type"].lower())
            if kind is None:
                raise ValueError(f"unknown type: {r['type']!r}")
            amount, units, nav = abs(_dec(r["amount"])), abs(_dec(r["units"])), _dec(r["nav"])
            if nav <= 0:
                raise ValueError("nav must be positive")
            if kind != "dividend_payout" and units == 0:
                raise ValueError("units must not be zero")
            name = r["scheme_name"] or isin
            st.records.append(
                MfRecord(
                    isin,
                    name,
                    r["folio"] or "-",
                    _date(r["date"]),
                    kind,
                    amount,
                    -units if kind in OUTFLOW_TYPES else units,
                    nav,
                )
            )
            meta = {k: r[k] for k in ("amc", "category") if r.get(k)}
            if meta:
                st.scheme_meta.setdefault(isin, {}).update(meta)
        except (KeyError, ValueError) as exc:
            st.errors.append({"line": n, "error": str(exc)})
    if not st.records:
        raise MfFormatError("no valid rows in the CSV")
    return st
