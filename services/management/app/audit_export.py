"""Audit trail export: CSV for a spreadsheet, PDF for a folder someone files.

The audit table is hash-chained; this module only reads it. A PDF is built here with the standard
library because the console container carries no PDF toolkit, and a text-table PDF is enough for a
document that has to exist on paper. Every export is itself written to the audit trail, with the
filters that were used, so an export cannot be quiet.
"""

import csv
import io
import re
from datetime import date, datetime, timedelta, timezone

from . import audit, db, refusals

MAX_ROWS = 50000
DEFAULT_ROWS = 5000
COLUMNS = ("id", "ts", "actor", "source_machine", "source_ip", "action", "target", "outcome")
FORMATS = ("csv", "pdf")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day(value, label, not_a_date, not_real):
    text = str(value or "").strip()
    if not text:
        return None
    if not _DATE.fullmatch(text):
        raise refusals.Refusal(not_a_date, f"{label} must be a date, for example 2026-11-30.")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise refusals.Refusal(not_real, f"{label} is not a real date.") from None


def filters(payload):
    """Validate the range and filters. Everything reaches SQL as a parameter."""
    if not isinstance(payload, dict):
        raise ValueError("Send the export filters as a JSON object.")
    start = _day(
        payload.get("from"),
        "The start date",
        "audit_export.start_not_a_date",
        "audit_export.start_not_real",
    )
    end = _day(
        payload.get("to"), "The end date", "audit_export.end_not_a_date", "audit_export.end_not_real"
    )
    if start and end and start > end:
        raise ValueError("The start date is after the end date.")
    try:
        limit = int(payload.get("limit", DEFAULT_ROWS))
    except (TypeError, ValueError):
        raise ValueError("The row limit must be a whole number.") from None
    if not 1 <= limit <= MAX_ROWS:
        raise refusals.Refusal(
            "audit_export.row_limit_out_of_range", f"The row limit must be 1-{MAX_ROWS}.", high=MAX_ROWS
        )
    actor = str(payload.get("actor", "")).strip()[:64]
    action = str(payload.get("action", "")).strip()[:64]
    return {"from": start, "to": end, "actor": actor, "action": action, "limit": limit}


def rows(filters_):
    where, params = [], []
    if filters_["from"]:
        where.append("ts >= ?")
        params.append(filters_["from"].isoformat() + "T00:00:00Z")
    if filters_["to"]:
        # Exclusive bound at the next midnight, not "T23:59:59": an event at 23:59:59.5 on the last
        # day is inside the range, and a string bound of 23:59:59 silently dropped it from the report.
        where.append("ts < ?")
        params.append(((filters_["to"] + timedelta(days=1)).isoformat() + "T00:00:00Z"))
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


def pdf_bytes(records, start=None, end=None, charts=None):
    """The register, set as a document. The drawing lives in :mod:`audit_doc`.

    ``charts`` is still accepted so callers did not have to change; the summary page now counts the
    records it was given, which is the same evidence and one source fewer.
    """
    from . import audit_doc

    return audit_doc.build(records, start, end)


def export(payload, actor):
    """Return (bytes, mimetype, filename, count). Records the export in the audit trail."""
    filters_ = filters(payload)
    fmt = str(payload.get("format", "csv")).strip().lower()
    if fmt not in FORMATS:
        raise ValueError("Choose csv or pdf.")
    records = rows(filters_)
    start = filters_["from"].isoformat() if filters_["from"] else ""
    end = filters_["to"].isoformat() if filters_["to"] else ""
    charts = None
    if fmt == "pdf":
        from . import usage

        charts = usage.delete_series(
            filters_["from"].isoformat() if filters_["from"] else "0000",
            filters_["to"].isoformat() if filters_["to"] else "9999",
        )
    if fmt == "csv":
        body = csv_text(records).encode("utf-8")
        mimetype, extension = "text/csv", "csv"
    else:
        body = pdf_bytes(records, start or None, end or None, charts)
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
