"""Ransomware signals that do not need a count threshold.

A burst needs hundreds of files before it is believed, which is the right shape for a machine
grinding through a share. Some things are damning on their own: shadow copies being deleted, or a
file renamed to a known ransomware extension. Others only mean more when something else is
happening: content turned random, and a known malicious process name doing the writes.

Two confidence classes:

- **high** - one occurrence alerts immediately, through the same path as a burst: console, email,
  audit, and the response chain when the account is known. `shadow_copy_delete`, `ransomware_extension`.
- **weight** - stored, counted, and added to what a burst alert says. It never alerts alone:
  `entropy`, `suspicious_process`. A process name is trivially spoofed, and one high-entropy file is
  a backup archive, not a crime.

Everything here is a signal about files, never proof of intent; the wording says so.
"""

from flask import current_app

from . import alerts, audit, db, refusals, response, whatsapp

HIGH = ("shadow_copy_delete", "ransomware_extension", "canary_touch")
WEIGHT = ("entropy", "suspicious_process")
KINDS = HIGH + WEIGHT

MAX_LIST = 60
DEFAULT_EXTENSIONS = [
    ".locky", ".encrypted", ".enc", ".crypt", ".crypto", ".cryptolocker", ".wcry", ".wncry",
    ".wncryt", ".ryk", ".ryuk", ".conti", ".lockbit", ".revil", ".sodinokibi", ".phobos",
    ".makop", ".basta", ".blackbit", ".mallox", ".readme", ".hive", ".akira",
]
DEFAULT_PROCESSES = [
    "vssadmin.exe", "wbadmin.exe", "bcdedit.exe", "cipher.exe", "wmic.exe",
    "psexec.exe", "mimikatz.exe", "cobaltstrike.exe",
]
MAX_ENTROPY = 8.0


def _row():
    row = db.q("SELECT * FROM signal_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO signal_settings (id,shadow_copy,entropy,extensions,processes,extension_list,"
            "process_list,entropy_threshold,version,updated_at,updated_by) "
            "VALUES (1,1,1,1,1,?,?,7.5,1,?,?)",
            (",".join(DEFAULT_EXTENSIONS), ",".join(DEFAULT_PROCESSES), audit.now(), "default"),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM signal_settings WHERE id=1", one=True)


def _split(value):
    return [item for item in (value or "").split(",") if item]


def current():
    row = _row()
    return {
        "shadow_copy": bool(row["shadow_copy"]),
        "entropy": bool(row["entropy"]),
        "extensions": bool(row["extensions"]),
        "processes": bool(row["processes"]),
        "extension_list": _split(row["extension_list"]),
        "process_list": _split(row["process_list"]),
        "entropy_threshold": float(row["entropy_threshold"]),
        "version": int(row["version"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "default_extensions": list(DEFAULT_EXTENSIONS),
        "default_processes": list(DEFAULT_PROCESSES),
    }


def _enabled(settings, kind):
    if kind == "canary_touch":
        from . import canary

        return canary.enabled()
    if kind == "shadow_copy_delete":
        return settings["shadow_copy"]
    if kind == "entropy":
        return settings["entropy"]
    if kind == "ransomware_extension":
        return settings["extensions"]
    return settings["processes"]


def _clean_list(values, name, not_a_list, not_text, dotted=False):
    if values is None:
        return None
    if not isinstance(values, list):
        raise refusals.Refusal(not_a_list, f"Send {name} as a list.")
    if len(values) > MAX_LIST:
        raise refusals.Refusal("signals.too_many_entries", f"List at most {MAX_LIST} entries.", limit=MAX_LIST)
    cleaned = []
    for raw in values:
        if not isinstance(raw, str):
            raise refusals.Refusal(not_text, f"Each entry in {name} must be text.")
        value = raw.strip().lower()
        if not value:
            continue
        if dotted:
            if not value.startswith(".") or len(value) > 24 or any(c in value for c in " \\/:"):
                raise ValueError("Write an extension like .locked, with the dot and no path.")
        elif len(value) > 64 or any(c in value for c in " \\/:"):
            raise ValueError("Write a process name like vssadmin.exe, with no path.")
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


def save(payload, actor):
    if not isinstance(payload, dict):
        raise ValueError("Send the signal settings as an object.")
    threshold = payload.get("entropy_threshold", 7.5)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        raise ValueError("The entropy threshold must be a number.") from None
    if not 5.0 <= threshold <= MAX_ENTROPY:
        raise ValueError("The entropy threshold must be between 5.0 and 8.0 bits per byte.")
    extensions = _clean_list(
        payload.get("extension_list"),
        "the extension list",
        "signals.extensions_not_a_list",
        "signals.extensions_not_text",
        dotted=True,
    )
    processes = _clean_list(
        payload.get("process_list"),
        "the process list",
        "signals.processes_not_a_list",
        "signals.processes_not_text",
    )
    row = _row()
    with db.transaction():
        db.q(
            "UPDATE signal_settings SET shadow_copy=?,entropy=?,extensions=?,processes=?,"
            "extension_list=?,process_list=?,entropy_threshold=?,version=?,updated_at=?,updated_by=? "
            "WHERE id=1",
            (
                1 if payload.get("shadow_copy") else 0,
                1 if payload.get("entropy") else 0,
                1 if payload.get("extensions") else 0,
                1 if payload.get("processes") else 0,
                ",".join(extensions if extensions is not None else _split(row["extension_list"])),
                ",".join(processes if processes is not None else _split(row["process_list"])),
                threshold,
                int(row["version"]) + 1,
                audit.now(),
                actor,
            ),
        )
        audit.log(
            actor,
            "signals.settings.save",
            "ransomware signals",
            "; ".join(
                f"{name} {'on' if payload.get(key) else 'off'}"
                for key, name in (
                    ("shadow_copy", "shadow copies"),
                    ("extensions", "extensions"),
                    ("entropy", "entropy"),
                    ("processes", "process names"),
                )
            )
            + f"; threshold {threshold}",
        )
    return current()


def _match_extension(path, settings):
    lowered = str(path or "").lower()
    for extension in settings["extension_list"]:
        if lowered.endswith(extension):
            return extension
    return None


def _process_hit(name, settings):
    lowered = str(name or "").lower().strip()
    if not lowered:
        return None
    for entry in settings["process_list"]:
        if lowered == entry or lowered.endswith("\\" + entry):
            return entry
    return None


def inspect_events(device, events):
    """Server-side signals from what the agent already reports: no extra agent work needed.

    The extension list is checked on every reported path, and the writing process against the
    process list. Both are cheap and both are honest about what they are: a name.
    """
    settings = current()
    found = []
    for event in events:
        if settings["extensions"]:
            extension = _match_extension(event["path"], settings)
            if extension:
                found.append(
                    {
                        "kind": "ransomware_extension",
                        "file": event["path"],
                        "account": event["user"],
                        "detail": f"file ends in {extension}, a known ransomware extension",
                    }
                )
        if settings["processes"]:
            hit = _process_hit(event["process"], settings)
            if hit:
                found.append(
                    {
                        "kind": "suspicious_process",
                        "file": event["path"],
                        "account": event["user"],
                        "detail": f"written by {hit}, on the suspicious process list",
                    }
                )
    return [item for item in found if record(device, item, source="agent-events")["stored"]]


def record(device, payload, sender=None, source="agent"):
    """Store one signal, and alert on it when it is damning on its own."""
    kind = str(payload.get("kind", "")).strip()
    if kind not in KINDS:
        raise ValueError("Unknown signal kind.")
    settings = current()
    if not _enabled(settings, kind):
        return {"stored": False, "reason": "that signal is turned off in Settings"}
    file_path = str(payload.get("file", ""))[:400]
    account = str(payload.get("account", "") or "")[:80]
    detail = str(payload.get("detail", "") or "")[:400] or kind
    confidence = float(payload.get("confidence", 1.0) or 1.0)
    if confidence > settings["entropy_threshold"] and kind == "entropy":
        detail = f"{detail}; entropy {confidence:.2f} bits per byte"

    # One alert per device and kind per cooldown, and one per file for the same reason: a burst of
    # renamed files is one event, not four hundred emails.
    with db.transaction():
        if kind in HIGH:
            duplicate = db.q(
                "SELECT id FROM signal_events WHERE device=? AND kind=? AND file=? AND ts>=? "
                "ORDER BY id DESC LIMIT 1",
                (device, kind, file_path, audit.since(3600)),
                one=True,
            )
            if duplicate:
                return {"stored": False, "reason": "already reported in the last hour"}
        row_id = db.q(
            "INSERT INTO signal_events (ts,device,kind,account,file,detail,confidence,source) "
            "VALUES (?,?,?,?,?,?,?,?) RETURNING id",
            (audit.now(), device, kind, account, file_path, detail, confidence, source),
            one=True,
        )["id"]

    result = {"stored": True, "id": row_id, "alerted": False}
    if kind not in HIGH:
        return result

    mail_settings = alerts.current()
    can_mail = bool(
        mail_settings["enabled"] and mail_settings["smtp_host"] and mail_settings["recipients"]
    )
    send = sender or alerts.deliver
    title = {
        "shadow_copy_delete": "Shadow copies were deleted or resized",
        "ransomware_extension": "A file was renamed to a known ransomware extension",
        "canary_touch": "A decoy file was opened",
    }[kind]
    notified = "console only"
    if can_mail:
        try:
            send(
                mail_settings,
                f"[FileGuard] {title} on {device}",
                _body(device, kind, title, detail, account, file_path),
            )
            notified = "console and email"
        except Exception as exc:  # keep the alert even when the mail server refuses
            notified = f"email failed: {str(exc)[:120]}"
            audit.log("alerting", "alert.failed", device, str(exc)[:200])
    # The phone leg: the same alert on a second channel. A failure here never loses the alert.
    wa_settings = whatsapp.current()
    if wa_settings["enabled"] and wa_settings["notify_signals"]:
        notified += whatsapp.note(
            whatsapp.deliver(
                wa_settings,
                title,
                detail + (f". Account: {account}" if account else ""),
                device=device,
                link=current_app.config.get("PUBLIC_CONSOLE_URL", ""),
            )
        )
    with db.transaction():
        alert_id = db.q(
            "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
            "VALUES (?,?,?,?,?,?,?) RETURNING id",
            (audit.now(), kind, device, detail, 1, 1, notified),
            one=True,
        )["id"]
        db.q("UPDATE signal_events SET alert_id=? WHERE id=?", (alert_id, row_id))
        audit.log("alerting", "signal.detected", device, f"{kind}: {detail} ({notified})")
    result.update({"alerted": True, "alert_id": alert_id})

    # A signal that names the account goes into the same response chain a burst does: the session
    # cut and the directory disable, under the same allowlists and the same off switches. A signal
    # with no attributable account cannot act on anyone, so it stays an alert and says why.
    acted = ""
    if account:
        outcome = response.respond(
            alert_id,
            device,
            account,
            file_path,
            1,
            1,
            reason=f"a {kind.replace('_', ' ')} signal on {device} from account {account}",
        )
        if outcome.get("skipped"):
            acted = f"; response not run: {outcome['skipped']}"
        else:
            acted = "; response started"
    else:
        acted = "; no account attributed, so no response ran"
    with db.transaction():
        db.q("UPDATE security_alerts SET detail=? WHERE id=?", (detail + acted, alert_id))
    result["response"] = acted.strip("; ")
    return result


def _body(device, kind, title, detail, account, file_path):
    lines = [
        f"{title} on {device}.",
        "",
        f"  What was seen: {detail}",
        f"  Account: {account or 'not reported by the agent'}",
        f"  File: {file_path or '-'}",
        "",
    ]
    if kind == "canary_touch":
        lines += [
            "This file exists only to be noticed: it holds nothing, and no one has a reason to open",
            "it. Someone or something read it, which is the decision you are being shown.",
        ]
    elif kind == "shadow_copy_delete":
        lines += [
            "Shadow copies are what a restore usually falls back on. Deleting them is what an",
            "operator does before encrypting, but it is also what a backup or storage job can do.",
            "Check who ran it on that server before treating this as an attack.",
        ]
    else:
        lines += [
            "A single file with one of these extensions is enough to report, because normal work",
            "does not produce them. Check the account and the folder it landed in.",
        ]
    lines += [
        "",
        "This is a signal about files, not proof of intent. The console shows it next to the",
        "burst alerts; nothing was cut or disabled by this message alone.",
    ]
    return "\n".join(lines)


def confidence(device, window_seconds):
    """What the weight-only signals add to a burst alert, as plain counts."""
    rows = db.q(
        "SELECT kind,COUNT(*) AS c FROM signal_events WHERE device=? AND ts>=? "
        "AND kind IN ('entropy','suspicious_process') GROUP BY kind",
        (device, audit.since(window_seconds)),
    )
    counts = {row["kind"]: int(row["c"]) for row in rows}
    if not counts:
        return ""
    parts = []
    if counts.get("entropy"):
        parts.append(f"{counts['entropy']} high-entropy file(s)")
    if counts.get("suspicious_process"):
        parts.append(f"{counts['suspicious_process']} write(s) by a listed process")
    return ", ".join(parts)


def recent(limit=20):
    return [
        dict(row)
        for row in db.q(
            "SELECT * FROM signal_events ORDER BY id DESC LIMIT ?", (limit,)
        )
    ]
