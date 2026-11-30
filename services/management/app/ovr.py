"""The one-page incident sheet the quality department files an OVR from.

An OVR (occurrence/variance report) is how the hospital tells its quality department that something
happened. Writing one by hand means reading an alert off a screen and retyping it. This module prints
the same facts on one page, in the order a quality officer asks for them, and leaves a line for the
OVR reference number so the sheet, the pack and the quality file all point at each other.

It prints what the record holds. Where a field is empty the sheet says so rather than filling it.
"""

import io

from . import audit, db
from .audit_export import INK, MARGIN, MUTED, PAGE_H, PAGE_W, RULE, _escape, _fit

ACCENT = "0.60 0.10 0.37"
MAX_REFERENCE = 64
ROW_H = 14


def _text(x, y, value, size=9, bold=False, color=INK, width=None):
    shown = _fit(str(value), width, size) if width else str(value)
    font = "F2" if bold else "F1"
    return f"BT /{font} {size} Tf {color} rg {x} {y} Td ({_escape(shown)}) Tj ET"


def _rule(y, width=PAGE_W - 2 * MARGIN, color=RULE):
    return f"{color} RG 0.6 w {MARGIN} {y} m {MARGIN + width} {y} l S"


def _wrap(value, width, size):
    words = str(value).split()
    lines, line = [], ""
    for word in words:
        candidate = (line + " " + word).strip()
        if _fit(candidate, width, size) != candidate and line:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines or [""]


def _when(value):
    return str(value or "-")[:16].replace("T", " ")


def _alert(alert_id):
    row = db.q("SELECT * FROM security_alerts WHERE id=?", (alert_id,), one=True)
    if not row:
        raise ValueError("That alert is not here anymore.")
    return dict(row)


def _responses(alert):
    """What the response chain did around this alert, on this machine."""
    return [
        dict(row)
        for row in db.q(
            "SELECT ts,account,smb_state,ad_state FROM security_responses "
            "WHERE device=? AND ts>=? AND ts<=? ORDER BY id",
            (alert["device"], _shift(alert["ts"], -1800), _shift(alert["ts"], 3600)),
        )
    ]


def _shift(value, seconds):
    from datetime import datetime, timedelta, timezone

    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    return (moment + timedelta(seconds=seconds)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hospital():
    try:
        row = db.q("SELECT hospital_name FROM gahar_settings WHERE id=1", one=True)
        return row["hospital_name"] if row else "Nile of Hope Hospital"
    except Exception:
        return "Nile of Hope Hospital"


def set_reference(alert_id, reference, actor):
    """The OVR number the quality department gave the report. Empty clears it."""
    row = _alert(alert_id)
    value = str(reference or "").strip()
    if len(value) > MAX_REFERENCE:
        raise ValueError(f"An OVR reference is at most {MAX_REFERENCE} characters.")
    if value and not all(character.isalnum() or character in " -_/." for character in value):
        raise ValueError("An OVR reference uses letters, digits, spaces and - _ / . only.")
    with db.transaction():
        db.q("UPDATE security_alerts SET ovr_ref=? WHERE id=?", (value, alert_id))
        audit.log(
            actor,
            "alert.ovr",
            f"alert #{alert_id} on {row['device']}",
            value or "cleared",
        )
    return dict(db.q("SELECT * FROM security_alerts WHERE id=?", (alert_id,), one=True))


def data(alert_id):
    """Everything the sheet prints, as plain values."""
    alert = _alert(alert_id)
    return {
        "hospital": _hospital(),
        "alert": alert,
        "responses": _responses(alert),
        "generated": audit.now()[:16].replace("T", " "),
    }


def build(payload):
    """One page. Facts first, then what was done, then the OVR line and the signature."""
    alert = payload["alert"]
    lines = [
        f"{ACCENT} rg {MARGIN} {PAGE_H - 74} 4 34 re f",
        _text(MARGIN + 16, PAGE_H - 56, "Incident report for the quality department (OVR)", 17, True),
        _text(
            MARGIN + 16,
            PAGE_H - 72,
            f"{payload['hospital']}  |  printed {payload['generated']} UTC from the FileGuard record",
            8,
            False,
            MUTED,
        ),
    ]
    y = PAGE_H - 104
    facts = [
        ("Alert", f"#{alert['id']}  ({'fire drill' if alert['drill'] else 'real event'})"),
        ("When (UTC)", _when(alert["ts"])),
        ("Server", alert["device"]),
        ("What happened", str(alert["detail"])[:300]),
        ("What was detected", str(alert["kind"]).replace("_", " ")),
        ("Delivered to", str(alert["notified"] or "nothing recorded")),
        ("Acknowledged by", f"{alert['acknowledged_by'] or 'not yet'}  {_when(alert['acknowledged_at']) if alert['acknowledged_at'] else ''}".strip()),
        ("OVR reference", alert["ovr_ref"] or "not entered yet"),
    ]
    for label, value in facts:
        lines.append(_text(MARGIN, y, label.upper(), 7, True, MUTED, 150))
        for line in _wrap(value, PAGE_W - 2 * MARGIN - 170, 9):
            lines.append(_text(MARGIN + 170, y, line, 9))
            y -= 12
        y -= 6
    y -= 6
    lines.append(_rule(y))
    y -= 18
    lines.append(_text(MARGIN, y, "What was done", 9, True))
    y -= 14
    responses = payload["responses"]
    if responses:
        for row in responses:
            text = (
                f"{_when(row['ts'])}  {row['account']}  sessions: {row['smb_state']}  "
                f"account: {row['ad_state']}"
            )
            lines.append(_text(MARGIN, y, text, 8))
            y -= 12
    else:
        lines.append(
            _text(
                MARGIN,
                y,
                "No automatic response was recorded around this alert. Say here what a person did.",
                8,
                False,
                MUTED,
            )
        )
        y -= 12
    for _ in range(3):
        y -= 14
        lines.append(_rule(y, color=MUTED))
    y -= 24
    lines.append(_text(MARGIN, y, "Root cause and action taken", 9, True))
    for _ in range(3):
        y -= 16
        lines.append(_rule(y, color=MUTED))
    # signature strip
    box_w = (PAGE_W - 2 * MARGIN - 24) / 3
    y -= 22
    for index, label in enumerate(("NAME", "ROLE", "DATE")):
        x = MARGIN + index * (box_w + 12)
        lines.append(f"{RULE} RG 0.6 w {x} {y - 20} m {x + box_w} {y - 20} l S")
        lines.append(_text(x, y, label, 7, False, MUTED))
    lines.append(
        _text(
            MARGIN,
            MARGIN,
            "Printed from the FileGuard record. It states what the system recorded, not what caused it.",
            7,
            False,
            MUTED,
        )
    )
    return lines


def sheet(alert_id):
    """Return (bytes, filename, data). Printing the sheet is itself audited."""
    payload = data(alert_id)
    body = _pdf(build(payload))
    audit.log(
        "console",
        "alert.ovr.sheet",
        f"alert #{alert_id} on {payload['alert']['device']}",
        f"{len(body)} bytes",
    )
    return body, f"ovr-alert-{alert_id}.pdf", payload


def _pdf(lines):
    out = io.BytesIO()
    text = "\n".join(lines)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [5 0 R] /Count 1 >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
        f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents 6 0 R >>",
        f"<< /Length {len(text.encode('latin-1', 'replace'))} >>\nstream\n{text}\nendstream",
    ]
    out.write(b"%PDF-1.4\n")
    body = io.BytesIO()
    offsets = {}
    for number, content in enumerate(objects, start=1):
        offsets[number] = out.tell() + body.tell()
        body.write(f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1", "replace"))
    out.write(body.getvalue())
    xref = out.tell()
    count = len(objects) + 1
    out.write(f"xref\n0 {count}\n0000000000 65535 f \n".encode())
    for number in range(1, count):
        out.write(f"{offsets[number]:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()
