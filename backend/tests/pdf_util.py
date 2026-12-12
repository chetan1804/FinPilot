"""Build small text PDFs for tests (no PDF library needed to write them)."""

from __future__ import annotations

import io


def text_pdf(lines: list[str], password: str | None = None) -> bytes:
    """A one-page PDF with one line of Helvetica text per item; AES-256 encrypted if a
    password is given."""
    ops = ["BT", "/F1 9 Tf", "11 TL", "40 800 Td"]
    for ln in lines:
        esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"({esc}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    trailer = b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
    out.write(trailer % (len(objs) + 1, xref))
    raw = out.getvalue()
    if password is None:
        return raw
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(raw)))
    writer.encrypt(password, algorithm="AES-256")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


CAS_LINES = [
    "Consolidated Account Statement",
    "01-Jan-2025 To 30-Nov-2026",
    "Test Mutual Fund",
    "Folio No: 1234567 / 89   PAN: XXXXX0000X   KYC: OK",
    "B92Z-Test Flexi Cap Fund - Direct Plan - Growth (Non-Demat) - ISIN: INF000TEST01"
    "(Advisor: DIRECT) Registrar : CAMS",
    "Opening Unit Balance: 0.000",
    "05-Jan-2026 Purchase - Systematic - via BSE 5,000.00 100.0000 50.0000 100.0000",
    "05-Jan-2026 *** Stamp Duty *** 0.25",
    "05-Feb-2026 Purchase - Systematic - via BSE 5,000.00 95.2381 52.5000 195.2381",
    "05-Mar-2026 Purchase - Systematic - via BSE 5,000.00 90.9091 55.0000 286.1472",
    "20-Apr-2026 Redemption (2,800.00) (50.0000) 56.0000 236.1472",
    "Closing Unit Balance: 236.147 NAV on 30-Nov-2026: INR 60.0000 Cost Value: INR 12,500.00 "
    "Market Value on 30-Nov-2026: INR 14,168.83",
    "Folio No: 99887766   PAN: XXXXX0000X",
    "Test Liquid Fund - Direct Plan - Growth",
    "ISIN: INF000TEST02(Advisor: DIRECT) Registrar : KFINTECH",
    "10-Jun-2026 Additional Purchase 20,000.00 10.0000 2,000.0000 10.0000",
    "Closing Unit Balance: 10.000 NAV on 30-Nov-2026: INR 2,050.0000 Cost Value: INR 20,000.00",
]
