"""Audit trail export: CSV for a spreadsheet, PDF for a folder someone files.

The audit table is hash-chained; this module only reads it. A PDF is built here with the standard
library because the console container carries no PDF toolkit, and a text-table PDF is enough for a
document that has to exist on paper. Every export is itself written to the audit trail, with the
filters that were used, so an export cannot be quiet.
"""

import csv
import io
import re
from datetime import date, datetime, timezone

from . import audit, db

MAX_ROWS = 50000
DEFAULT_ROWS = 5000
COLUMNS = ("id", "ts", "actor", "action", "target", "outcome")
FORMATS = ("csv", "pdf")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day(value, label):
    text = str(value or "").strip()
    if not text:
        return None
    if not _DATE.fullmatch(text):
        raise ValueError(f"{label} must be a date, for example 2026-11-30.")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{label} is not a real date.") from None


def filters(payload):
    """Validate the range and filters. Everything reaches SQL as a parameter."""
    if not isinstance(payload, dict):
        raise ValueError("Send the export filters as a JSON object.")
    start = _day(payload.get("from"), "The start date")
    end = _day(payload.get("to"), "The end date")
    if start and end and start > end:
        raise ValueError("The start date is after the end date.")
    try:
        limit = int(payload.get("limit", DEFAULT_ROWS))
    except (TypeError, ValueError):
        raise ValueError("The row limit must be a whole number.") from None
    if not 1 <= limit <= MAX_ROWS:
        raise ValueError(f"The row limit must be 1-{MAX_ROWS}.")
    actor = str(payload.get("actor", "")).strip()[:64]
    action = str(payload.get("action", "")).strip()[:64]
    return {"from": start, "to": end, "actor": actor, "action": action, "limit": limit}


def rows(filters_):
    where, params = [], []
    if filters_["from"]:
        where.append("ts >= ?")
        params.append(filters_["from"].isoformat() + "T00:00:00Z")
    if filters_["to"]:
        where.append("ts < ?")
        params.append((filters_["to"].isoformat() + "T23:59:59Z"))
    if filters_["actor"]:
        where.append("actor LIKE ?")
        params.append(f"%{filters_['actor']}%")
    if filters_["action"]:
        where.append("action LIKE ?")
        params.append(f"%{filters_['action']}%")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return db.q(
        f"SELECT {','.join(COLUMNS)} FROM audit{clause} ORDER BY id ASC LIMIT ?",
        tuple(params) + (filters_["limit"],),
    )


def _text(value):
    """A spreadsheet must treat metadata as text, never as a formula."""
    text = str(value if value is not None else "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else text


def csv_text(records):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    for record in records:
        writer.writerow([_text(record[column]) for column in COLUMNS])
    return output.getvalue()


# ---------- PDF ----------
PAGE_W, PAGE_H = 842, 595  # A4 landscape, points
MARGIN = 34
ROW_H = 12.5
FONT_SIZE = 7.5
COLUMN_W = (34, 108, 96, 128, 300, 90)  # id, ts, actor, action, target, outcome


def _escape(text):
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _wrap(text, width, size=FONT_SIZE):
    """Characters that fit: Helvetica averages about 0.5 em per glyph at this size."""
    limit = max(6, int(width / (size * 0.5)))
    text = str(text)
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def _page(records, first_page, page_number, total_pages, start, end):
    lines = []
    lines.append("0.13 0.13 0.13 rg")
    if first_page:
        lines.append(f"BT /F2 13 Tf {MARGIN} {PAGE_H - 46} Td (FileGuard audit trail) Tj ET")
        span = f"{start or 'the beginning'} to {end or 'now'}"
        lines.append(f"BT /F1 8 Tf {MARGIN} {PAGE_H - 62} Td ({_escape(span)}) Tj ET")
        lines.append(
            f"BT /F1 7 Tf {MARGIN} {PAGE_H - 74} Td "
            f"({_escape('Hash-chained console record. An export is itself audited.')}) Tj ET"
        )
        top = PAGE_H - 96
        x = MARGIN
        for index, column in enumerate(COLUMNS):
            lines.append(f"BT /F2 {FONT_SIZE} Tf {x} {top} Td ({column.upper()}) Tj ET")
            x += COLUMN_W[index]
        top -= 12
    else:
        top = PAGE_H - 50
    y = top
    for record in records:
        x = MARGIN
        for index, column in enumerate(COLUMNS):
            cell = _wrap(_text(record[column]).lstrip("'"), COLUMN_W[index] - 6)
            lines.append(f"BT /F1 {FONT_SIZE} Tf {x} {y} Td ({_escape(cell)}) Tj ET")
            x += COLUMN_W[index]
        y -= ROW_H
    lines.append(
        f"BT /F1 7 Tf {MARGIN} 24 Td "
        f"({_escape(f'Page {page_number} of {total_pages}')}) Tj ET"
    )
    return "\n".join(lines)


def _per_page(first_page):
    return int((PAGE_H - (96 if first_page else 50) - 30) / ROW_H)


def pdf_bytes(records, start=None, end=None):
    """A plain text-table PDF: header on the first page, a footer page number on each."""
    pages, remaining = [], list(records)
    first = True
    while True:
        capacity = _per_page(first)
        pages.append(remaining[:capacity])
        remaining = remaining[capacity:]
        first = False
        if not remaining:
            break
    total = len(pages)
    objects, streams = [], []
    # 1 catalog, 2 pages, 3 font regular, 4 font bold, then one page + one content per page
    page_ids = []
    next_id = 5
    for index, chunk in enumerate(pages, start=1):
        content = _page(chunk, index == 1, index, total, start, end)
        streams.append((next_id, content))
        page_ids.append(next_id + 1)
        next_id += 2
    objects.append("<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {total} >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = {}
    body = io.BytesIO()

    def write_object(number, text):
        offsets[number] = out.tell() + body.tell()
        body.write(f"{number} 0 obj\n{text}\nendobj\n".encode("latin-1", "replace"))

    for index, text in enumerate(objects, start=1):
        write_object(index, text)
    for number, content in streams:
        write_object(number, f"<< /Length {len(content.encode('latin-1', 'replace'))} >>\nstream\n{content}\nendstream")
        write_object(number + 1, (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {number} 0 R >>"
        ))
    out.write(body.getvalue())
    xref = out.tell()
    count = max(offsets) + 1
    out.write(f"xref\n0 {count}\n0000000000 65535 f \n".encode())
    for number in range(1, count):
        out.write(f"{offsets[number]:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


def export(payload, actor):
    """Return (bytes, mimetype, filename, count). Records the export in the audit trail."""
    filters_ = filters(payload)
    fmt = str(payload.get("format", "csv")).strip().lower()
    if fmt not in FORMATS:
        raise ValueError("Choose csv or pdf.")
    records = rows(filters_)
    start = filters_["from"].isoformat() if filters_["from"] else ""
    end = filters_["to"].isoformat() if filters_["to"] else ""
    if fmt == "csv":
        body = csv_text(records).encode("utf-8")
        mimetype, extension = "text/csv", "csv"
    else:
        body = pdf_bytes(records, start or None, end or None)
        mimetype, extension = "application/pdf", "pdf"
    label = f"{start or 'start'}_{end or datetime.now(timezone.utc).date().isoformat()}"
    described = ", ".join(
        part
        for part in (
            f"from {start}" if start else "",
            f"to {end}" if end else "",
            f"actor~{filters_['actor']}" if filters_["actor"] else "",
            f"action~{filters_['action']}" if filters_["action"] else "",
        )
        if part
    ) or "no filters"
    audit.log(actor, "audit.export", f"{len(records)} rows {fmt}", described)
    return body, mimetype, f"fileguard-audit-{label}.{extension}", len(records)
