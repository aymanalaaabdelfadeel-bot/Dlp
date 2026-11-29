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
COLUMNS = ("id", "ts", "actor", "source_machine", "source_ip", "action", "target", "outcome")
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
# A document an auditor can read, not a database dump: a cover with the period, a summary of the
# numbers that matter, then grouped tables with real headers. Standard library only.
PAGE_W, PAGE_H = 842, 595  # A4 landscape, points
MARGIN = 40
ROW_H = 13
FONT = 7.5
INK = "0.10 0.14 0.13"
MUTED = "0.42 0.47 0.45"
RULE = "0.85 0.88 0.87"
BAND = "0.96 0.97 0.96"
ACCENT = "0.10 0.55 0.47"
COLUMNS = ("id", "ts", "actor", "source_machine", "source_ip", "action", "target", "outcome")
HEADINGS = ("ID", "TIME (UTC)", "WHO", "FROM (MACHINE)", "FROM (IP)", "WHAT THEY DID", "ON WHAT", "RESULT")
COLUMN_W = (22, 92, 78, 84, 70, 100, 126, 150)


def _escape(text):
    return str(text).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _fit(text, width, size=FONT):
    """Trim to what fits the column, with an ellipsis. Helvetica averages about half an em."""
    limit = max(6, int(width / (size * 0.5)))
    text = str(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _row(parts, y, bold=False, color=INK, size=FONT):
    """One line of cells: [(x, text, width), ...]."""
    out = []
    for x, text, width in parts:
        out.append(
            f"BT /F{'2' if bold else '1'} {size} Tf {color} rg {x} {y} Td "
            f"({_escape(_fit(text, width, size))}) Tj ET"
        )
    return out


def _rule(y, width=PAGE_W - 2 * MARGIN, color=RULE, thickness=0.6):
    return f"{color} RG {thickness} w {MARGIN} {y} m {MARGIN + width} {y} l S"


def _band(y):
    return f"{BAND} rg {MARGIN - 6} {y - 4} {PAGE_W - 2 * MARGIN + 12} {ROW_H} re f"


def _cover(start, end, records):
    """Cover page: who this is from, what period it covers, and the numbers at a glance."""
    lines = [
        f"{ACCENT} rg {MARGIN} {PAGE_H - 120} 4 74 re f",
        f"BT /F2 24 Tf {INK} rg {MARGIN + 18} {PAGE_H - 96} Td (Nile of Hope Hospital) Tj ET",
        f"BT /F1 12 Tf {MUTED} rg {MARGIN + 18} {PAGE_H - 118} Td (FileGuard audit trail report) Tj ET",
        f"BT /F1 10 Tf {INK} rg {MARGIN + 18} {PAGE_H - 146} Td "
        f"({_escape('Period: ' + (start or 'the beginning of the record') + ' to ' + (end or 'today'))}) Tj ET",
        f"BT /F1 8 Tf {MUTED} rg {MARGIN + 18} {PAGE_H - 162} Td "
        f"({_escape('Generated ' + datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'))}) Tj ET",
        f"BT /F1 8 Tf {MUTED} rg {MARGIN + 18} {PAGE_H - 176} Td "
        f"({_escape('Every entry is hash-chained. Taking this export is itself recorded in the trail.')}) Tj ET",
    ]
    actors = {str(r["actor"] or "anonymous") for r in records}
    actions = {str(r["action"]) for r in records}
    refused = sum(
        1
        for r in records
        if any(word in str(r["outcome"]).lower() for word in ("denied", "failed", "refused", "needs "))
    )
    people = sorted(
        ((str(r["actor"] or "anonymous"), 1) for r in records), key=lambda item: item[0]
    )
    counts = {}
    for actor, _ in people:
        counts[actor] = counts.get(actor, 0) + 1
    busiest = sorted(counts.items(), key=lambda item: item[1], reverse=True)[:3]
    top = ", ".join(f"{name} ({count})" for name, count in busiest) or "none"

    tiles = [
        ("ENTRIES IN THIS REPORT", f"{len(records):,}"),
        ("PEOPLE OR SERVICES", f"{len(actors):,}"),
        ("DIFFERENT ACTIONS", f"{len(actions):,}"),
        ("REFUSED OR FAILED", f"{refused:,}"),
    ]
    y = PAGE_H - 232
    width = (PAGE_W - 2 * MARGIN - 3 * 12) / 4
    for index, (label, value) in enumerate(tiles):
        x = MARGIN + index * (width + 12)
        lines.append(f"0.97 0.98 0.97 rg {x} {y - 46} {width} 58 re f")
        lines.append(f"BT /F1 7 Tf {MUTED} rg {x + 12} {y + 2} Td ({_escape(label)}) Tj ET")
        lines.append(f"BT /F2 19 Tf {INK} rg {x + 12} {y - 22} Td ({_escape(value)}) Tj ET")

    y -= 92
    lines.append(f"BT /F2 10 Tf {INK} rg {MARGIN} {y} Td (Summary) Tj ET")
    y -= 18
    summary = [
        f"This report covers {len(records):,} audit entries from {len(actors):,} accounts "
        f"across {len(actions):,} different actions.",
        f"The busiest accounts: {top}.",
        f"{refused:,} entries record a refusal or a failure; check those first.",
        "Entries are listed oldest first, in the order they were written and chained.",
    ]
    for line in summary:
        lines.append(f"BT /F1 9 Tf {INK} rg {MARGIN} {y} Td ({_escape(_fit(line, 700, 9))}) Tj ET")
        y -= 15
    return "\n".join(lines)


def _table_page(records, page_number, total_pages, first_table_page, start, end):
    lines = []
    if first_table_page:
        lines.append(f"BT /F2 12 Tf {INK} rg {MARGIN} {PAGE_H - 46} Td (Audit entries) Tj ET")
        lines.append(
            f"BT /F1 8 Tf {MUTED} rg {MARGIN} {PAGE_H - 60} Td "
            f"({_escape((start or 'the beginning') + ' to ' + (end or 'today'))}) Tj ET"
        )
        top = PAGE_H - 88
    else:
        lines.append(f"BT /F2 10 Tf {INK} rg {MARGIN} {PAGE_H - 42} Td (Audit entries, continued) Tj ET")
        top = PAGE_H - 66
    x = MARGIN
    for index, heading in enumerate(HEADINGS):
        lines.append(f"BT /F2 {FONT} Tf {MUTED} rg {x} {top} Td ({_escape(heading)}) Tj ET")
        x += COLUMN_W[index]
    lines.append(_rule(top - 6))
    y = top - 22
    for index, record in enumerate(records):
        if index % 2 == 0:
            lines.append(_band(y))
        parts = []
        x = MARGIN
        for column_index, column in enumerate(COLUMNS):
            value = str(record[column] if record[column] is not None else "")
            parts.append((x, value, COLUMN_W[column_index] - 8))
            x += COLUMN_W[column_index]
        lines.extend(_row(parts, y))
        y -= ROW_H
    lines.append(f"BT /F1 7 Tf {MUTED} rg {MARGIN} 24 Td ({_escape(f'Page {page_number} of {total_pages}')}) Tj ET")
    lines.append(
        f"BT /F1 7 Tf {MUTED} rg {PAGE_W - 210} 24 Td "
        f"({_escape('Nile of Hope Hospital  |  FileGuard audit trail')}) Tj ET"
    )
    return "\n".join(lines)


def _per_table_page(first):
    return int((PAGE_H - (88 if first else 66) - 40) / ROW_H)


def pdf_bytes(records, start=None, end=None):
    """Cover page, then the entries in readable groups. Page numbers on every page."""
    chunks, remaining, first = [], list(records), True
    while True:
        capacity = _per_table_page(first)
        chunks.append(remaining[:capacity])
        remaining = remaining[capacity:]
        first = False
        if not remaining:
            break
    total = 1 + len(chunks)
    streams = [(1, _cover(start, end, records))]
    for index, chunk in enumerate(chunks, start=1):
        streams.append((index + 1, _table_page(chunk, index + 1, total, index == 1, start, end)))
    # Streams take 5, 7, 9...; each page object follows its own stream.
    page_ids = [5 + 2 * index + 1 for index in range(len(streams))]
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{' '.join(f'{pid} 0 R' for pid in page_ids)}] /Count {len(page_ids)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = {}
    body = io.BytesIO()

    def write_object(number, text):
        offsets[number] = out.tell() + body.tell()
        body.write(f"{number} 0 obj\n{text}\nendobj\n".encode("latin-1", "replace"))

    for index, text in enumerate(objects, start=1):
        write_object(index, text)
    for stream_index, (_, content) in enumerate(streams):
        number = 5 + 2 * stream_index
        write_object(
            number,
            f"<< /Length {len(content.encode('latin-1', 'replace'))} >>\nstream\n{content}\nendstream",
        )
        write_object(
            number + 1,
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {number} 0 R >>",
        )
    out.write(body.getvalue())
    xref = out.tell()
    count = max(offsets) + 1
    out.write(f"xref\n0 {count}\n0000000000 65535 f \n".encode())
    for number in range(1, count):
        out.write(f"{offsets[number]:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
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
