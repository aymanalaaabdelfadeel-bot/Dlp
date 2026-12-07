"""The one-page incident sheet the quality department files an OVR from.

An OVR (occurrence/variance report) is how the hospital tells its quality department that something
happened. Writing one by hand means reading an alert off a screen and retyping it. This module prints
the same facts on one page, in the order a quality officer asks for them, and leaves a line for the
OVR reference number so the sheet, the pack and the quality file all point at each other.

It prints what the record holds. Where a field is empty the sheet says so rather than filling it.
"""

from . import audit, db, refusals

MAX_REFERENCE = 64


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
        raise refusals.Refusal(
            "ovr.reference_too_long", f"An OVR reference is at most {MAX_REFERENCE} characters.",
            limit=MAX_REFERENCE,
        )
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


def sheet(alert_id):
    """Return (bytes, filename, data). Printing the sheet is itself audited."""
    payload = data(alert_id)
    from . import ovr_doc

    body = ovr_doc.build(payload)
    audit.log(
        "console",
        "alert.ovr.sheet",
        f"alert #{alert_id} on {payload['alert']['device']}",
        f"{len(body)} bytes",
    )
    return body, f"ovr-alert-{alert_id}.pdf", payload


