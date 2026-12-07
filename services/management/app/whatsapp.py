"""WhatsApp for the alerts that cannot wait for an email.

A burst at 2 AM reaches a phone, not an inbox. Two providers sit behind one Settings switch, and
both ship off until someone chooses one:

- **Cloud API** - Meta's official WhatsApp Business Cloud API. Needs a business account, the phone
  number id, an approved utility template and an access token. Meta delivers the message, and the
  per-conversation fee applies.
- **Gateway** - a self-hosted WhatsApp gateway on the hospital network that accepts an HTTP POST.
  No template approval and no per-message fee, but it is an unofficial connection: WhatsApp can ban
  the number it runs on, silently and without appeal.

The provider is a switch, not a code change, so choosing one does not mean rebuilding. Tokens are
never stored in the database: the Cloud API token comes from FC_WHATSAPP_TOKEN and the gateway token
from FC_WHATSAPP_GATEWAY_TOKEN, both on the console host.

Nothing here replaces the email alert. It is the second channel for the two events where minutes
matter: a ransomware burst, and a signal that is damning on its own.
"""

import json
import os
import re
import urllib.error
import urllib.request

from . import audit, db, refusals

PROVIDERS = ("cloud_api", "gateway")
MAX_RECIPIENTS = 10
MIN_DIGITS, MAX_DIGITS = 8, 15
MAX_TEXT = 900
_PHONE_ID = re.compile(r"[0-9]{5,32}")
_TEMPLATE = re.compile(r"[a-z0-9_]{1,64}")
_LANGUAGE = re.compile(r"[a-z]{2,3}(_[A-Z]{2})?")
_API_VERSION = re.compile(r"v[0-9]{1,2}\.[0-9]{1,2}")
_LOG_KEEP = 200


class WhatsAppError(Exception):
    """A provider refused the message, or could not be reached."""


def _row():
    row = db.q("SELECT * FROM whatsapp_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO whatsapp_settings (id,enabled,provider,recipients,phone_number_id,"
            "template_name,template_language,api_version,gateway_url,notify_burst,notify_signals,"
            "updated_at,updated_by) VALUES (1,0,'cloud_api','','','fileguard_alert','ar','v21.0','',1,1,'','')"
        )
    except db.IntegrityError:
        pass  # another request created it first
    return db.q("SELECT * FROM whatsapp_settings WHERE id=1", one=True)


def _split(value):
    return [item.strip() for item in re.split(r"[,;\s]+", value or "") if item.strip()]


def _digits(value):
    """A phone number as the providers want it: digits only, country code first."""
    return re.sub(r"[^0-9]", "", str(value or ""))


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "provider": row["provider"],
        "recipients": _split(row["recipients"]),
        "phone_number_id": row["phone_number_id"],
        "template_name": row["template_name"],
        "template_language": row["template_language"],
        "api_version": row["api_version"],
        "gateway_url": row["gateway_url"],
        "notify_burst": bool(row["notify_burst"]),
        "notify_signals": bool(row["notify_signals"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "token_set": bool(os.environ.get("FC_WHATSAPP_TOKEN")),
        "gateway_token_set": bool(os.environ.get("FC_WHATSAPP_GATEWAY_TOKEN")),
    }


def enabled():
    return current()["enabled"]


def normalize(payload):
    """Validate a save. The values reach urllib directly, so check them here."""
    if not isinstance(payload, dict):
        raise ValueError("Send the WhatsApp settings as a JSON object.")
    for key in ("enabled", "notify_burst", "notify_signals"):
        if key in payload and not isinstance(payload[key], bool):
            raise refusals.Refusal("whatsapp.flag_not_boolean", f"{key} must be true or false.", field=key)
    enabled_flag = bool(payload.get("enabled", False))
    provider = str(payload.get("provider", "cloud_api")).strip().lower()
    if provider not in PROVIDERS:
        raise ValueError("Choose the Cloud API or the gateway.")

    raw_numbers = payload.get("recipients", "")
    if isinstance(raw_numbers, list):
        raw_numbers = [str(item) for item in raw_numbers]
    else:
        raw_numbers = _split(str(raw_numbers))
    numbers = []
    for raw in raw_numbers:
        digits = _digits(raw)
        if not MIN_DIGITS <= len(digits) <= MAX_DIGITS:
            raise refusals.Refusal(
                "whatsapp.number_invalid",
                f"'{raw}' is not a phone number. Include the country code, for example 201234567890.",
                number=raw,
            )
        if digits not in numbers:
            numbers.append(digits)
    if len(numbers) > MAX_RECIPIENTS:
        raise refusals.Refusal(
            "whatsapp.too_many_numbers", f"Keep at most {MAX_RECIPIENTS} WhatsApp numbers.", limit=MAX_RECIPIENTS
        )

    phone_number_id = str(payload.get("phone_number_id", "")).strip()
    template_name = str(payload.get("template_name", "fileguard_alert")).strip().lower()
    language = str(payload.get("template_language", "ar")).strip()
    api_version = str(payload.get("api_version", "v21.0")).strip()
    gateway_url = str(payload.get("gateway_url", "")).strip()[:400]

    if provider == "cloud_api":
        if enabled_flag and not _PHONE_ID.fullmatch(phone_number_id):
            raise ValueError("Enter the WhatsApp phone number id from the Meta dashboard (digits only).")
        if not _TEMPLATE.fullmatch(template_name):
            raise ValueError("The template name is lowercase letters, digits and underscores.")
        if not _LANGUAGE.fullmatch(language):
            raise ValueError("The template language looks like ar or en_US.")
        if not _API_VERSION.fullmatch(api_version):
            raise ValueError("The API version looks like v21.0.")
    else:
        if enabled_flag and not re.fullmatch(r"https?://[^\s/]+(/[^\s]*)?", gateway_url):
            raise ValueError("Enter the gateway address, for example http://10.0.0.20:3000/send.")

    if enabled_flag and not numbers:
        raise ValueError("Add at least one WhatsApp number.")

    return {
        "enabled": 1 if enabled_flag else 0,
        "provider": provider,
        "recipients": ",".join(numbers),
        "phone_number_id": phone_number_id,
        "template_name": template_name,
        "template_language": language,
        "api_version": api_version,
        "gateway_url": gateway_url,
        "notify_burst": 1 if payload.get("notify_burst", True) else 0,
        "notify_signals": 1 if payload.get("notify_signals", True) else 0,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE whatsapp_settings SET enabled=?,provider=?,recipients=?,phone_number_id=?,"
            "template_name=?,template_language=?,api_version=?,gateway_url=?,notify_burst=?,"
            "notify_signals=?,updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"], values["provider"], values["recipients"],
                values["phone_number_id"], values["template_name"], values["template_language"],
                values["api_version"], values["gateway_url"], values["notify_burst"],
                values["notify_signals"], audit.now(), actor,
            ),
        )
        audit.log(
            actor, "whatsapp.settings.save", "WhatsApp alerts",
            ("on" if values["enabled"] else "off")
            + f", {values['provider']}, {len(values['recipients'].split(',')) if values['recipients'] else 0} number(s)"
            + (", burst" if values["notify_burst"] else "")
            + (", signals" if values["notify_signals"] else ""),
        )
    return current()


def _trim(text, limit=MAX_TEXT):
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def message(title, detail="", device="", link=""):
    """The plain-text message. The gateway sends this as-is."""
    lines = [f"FileGuard: {_trim(title, 200)}"]
    if device:
        lines.append(f"Server: {device}")
    if detail:
        lines.append(_trim(detail))
    if link:
        lines.append(link)
    return "\n".join(lines)


def _cloud_payload(settings, to, params):
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "template",
        "template": {
            "name": settings["template_name"],
            "language": {"code": settings["template_language"]},
            "components": [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": _trim(param, 300)} for param in params],
                }
            ],
        },
    }


def _gateway_payload(settings, to, text):
    return {"to": to, "message": _trim(text)}


def _post(url, payload, token=""):
    """One JSON POST with the standard library. Returns the parsed reply, or raises."""
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            raw = reply.read(4096)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(400).decode("utf-8", "replace")
        except Exception:  # the body is a nicety; the status code is the fact
            detail = ""
        raise WhatsAppError(f"HTTP {exc.code}: {_trim(detail, 200) or 'no detail'}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise WhatsAppError(_trim(str(exc), 200)) from None
    try:
        return json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}


def _cloud_url(settings):
    return (
        f"https://graph.facebook.com/{settings['api_version']}/"
        f"{settings['phone_number_id']}/messages"
    )


def configured(settings=None):
    """(ok, reason): whether a message could be sent with these settings."""
    settings = settings or current()
    if not settings["enabled"]:
        return False, "WhatsApp alerts are off."
    if not settings["recipients"]:
        return False, "Add at least one WhatsApp number."
    if settings["provider"] == "cloud_api":
        if not settings["phone_number_id"] or not settings["template_name"]:
            return False, "Fill in the phone number id and the template name."
        if not settings["token_set"]:
            return False, "Set FC_WHATSAPP_TOKEN on the console host: the Cloud API token is not stored in the database."
        return True, ""
    if not settings["gateway_url"]:
        return False, "Enter the gateway address."
    return True, ""


# The console writes the sentence in its own language, so each refusal travels as a code beside the
# English text that the log and the alert record keep.
REASON_CODES = {
    "WhatsApp alerts are off.": "disabled",
    "Add at least one WhatsApp number.": "no_recipients",
    "Fill in the phone number id and the template name.": "missing_template",
    "Set FC_WHATSAPP_TOKEN on the console host: the Cloud API token is not stored in the database.": "missing_token",
    "Enter the gateway address.": "missing_gateway",
}


def reason_code(reason):
    """The stable code for a refusal, so the console never has to match on English prose."""
    return REASON_CODES.get(reason or "", "")


def deliver(settings, title, detail="", device="", link="", transport=None):
    """Send one alert to every number. Returns counts; never raises.

    An alert path that already sent its email must not fail because WhatsApp did. Every attempt is
    written to whatsapp_log, and the failures are named so the alert record can say what happened.
    """
    ok, reason = configured(settings)
    if not ok:
        return {"sent": 0, "failed": 0, "errors": [], "skipped": reason}
    send = transport or _send_one
    text = message(title, detail, device, link)
    params = [f"{title} on {device}" if device else title, device or "FileGuard", _trim(detail, 300)]
    sent = failed = 0
    errors = []
    for to in settings["recipients"]:
        try:
            send(settings, to, text, params)
        except Exception as exc:  # provider down, token expired, number not registered
            failed += 1
            errors.append(f"{to}: {_trim(str(exc), 120)}")
            _log("alert", device, to, "failed", str(exc)[:300])
            continue
        sent += 1
        _log("alert", device, to, "sent", _trim(title, 200))
    return {"sent": sent, "failed": failed, "errors": errors, "skipped": ""}


def _send_one(settings, to, text, params):
    if settings["provider"] == "cloud_api":
        token = os.environ.get("FC_WHATSAPP_TOKEN", "")
        return _post(_cloud_url(settings), _cloud_payload(settings, to, params), token)
    token = os.environ.get("FC_WHATSAPP_GATEWAY_TOKEN", "")
    return _post(settings["gateway_url"], _gateway_payload(settings, to, text), token)


def note(result):
    """What an alert record should say about the WhatsApp leg, or nothing."""
    if result.get("skipped"):
        return ""
    if result["sent"] and not result["failed"]:
        return f"; WhatsApp sent to {result['sent']}"
    if result["sent"] and result["failed"]:
        return f"; WhatsApp sent to {result['sent']}, failed for {result['failed']}"
    if result["failed"]:
        return f"; WhatsApp failed: {result['errors'][0] if result['errors'] else 'no detail'}"
    return ""


def _log(kind, device, recipient, state, detail):
    try:
        with db.transaction():
            db.q(
                "INSERT INTO whatsapp_log (ts,kind,device,recipient,state,detail) VALUES (?,?,?,?,?,?)",
                (audit.now(), kind, str(device or "")[:63], str(recipient or "")[:32], state,
                 str(detail or "")[:300]),
            )
            db.q(
                "DELETE FROM whatsapp_log WHERE id NOT IN "
                "(SELECT id FROM whatsapp_log ORDER BY id DESC LIMIT ?)",
                (_LOG_KEEP,),
            )
    except Exception:  # the log is a convenience; a log failure must not lose the alert
        pass


def recent(limit=20):
    return [dict(row) for row in db.q("SELECT * FROM whatsapp_log ORDER BY id DESC LIMIT ?", (limit,))]


def send_test(actor, transport=None):
    """Prove the configuration works before trusting it with a real incident."""
    settings = current()
    ok, reason = configured(settings)
    if not ok:
        raise ValueError(reason)
    result = deliver(
        settings,
        "Test message",
        "This is a test from the NileHope FileGuard console. Burst and signal alerts reach this number.",
        device="",
        link="",
        transport=transport,
    )
    if not result["sent"]:
        audit.log(actor, "whatsapp.test", "test message", "failed: " + (result["errors"][0] if result["errors"] else "no detail"))
        raise ValueError(
            "The test message could not be sent: "
            + (result["errors"][0] if result["errors"] else "no detail")
        )
    audit.log(actor, "whatsapp.test", "test message", f"sent to {result['sent']} number(s)")
    return {"ok": True, "sent": result["sent"], "provider": settings["provider"]}
