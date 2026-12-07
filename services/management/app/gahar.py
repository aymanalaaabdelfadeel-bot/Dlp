"""The GAHAR evidence pack: one PDF a surveyor can read, per period.

GAHAR (the Egyptian hospital accreditation authority) asks for evidence, not assurance. Its handbook
names the standards and, under each one, the evidence a surveyor looks for. This module collects what
FileGuard already recorded in a period and prints it against those standards, section by section,
with the hospital's own policy reference on each page where one has been entered.

What it will not do is claim a standard is met. The pack shows what was recorded, says what the
standard asks in one line, and leaves the judgement where it belongs.
"""

from datetime import datetime, timezone

from . import audit, db, drill, refusals

DEFAULT_DAYS = 30
MIN_DAYS, MAX_DAYS = 1, 366
MAX_POLICY_LINES = 40
SECTIONS = (
    "IMT.05",
    "IMT.06",
    "IMT.07",
    "IMT.08",
    "IMT.10",
    "IMT.11",
    "IMT.12",
    "QPI.08",
    "QPI.10",
    "QPI.11",
)

# The hospital's information-management policy set runs EHA-IMT-01 to EHA-IMT-12. Each standard in this
# pack is answered by the policy with the same number, so the pack starts with those references already
# written in; the hospital replaces a line when its own numbering differs.
POLICY_CODES = tuple(f"EHA-IMT-{number:02d}" for number in range(1, 13))
DEFAULT_POLICY_REFS = {
    standard: f"EHA-IMT-{standard.split('.', 1)[1]}" for standard in SECTIONS if standard.startswith("IMT.")
}

# The one line each standard asks for, in GAHAR's own words (Handbook 2025 v3).
ASKS = {
    "IMT.05": "Data and information confidentiality and security are maintained.",
    "IMT.06": "Patient records are protected from loss, destruction, tampering and unauthorized access.",
    "IMT.07": "Retention of records, data and information complies with laws and regulations.",
    "IMT.08": "The patient's medical record is managed to ensure its effectiveness.",
    "IMT.10": "Information technology in healthcare is planned, tested and effective.",
    "IMT.11": "Response to planned and unplanned downtime of data systems is tested and evaluated.",
    "IMT.12": "The data backup process is defined, scheduled and reviewed.",
    "QPI.08": "Data are aggregated, analysed and validated.",
    "QPI.10": "The hospital has an incident-reporting system.",
    "QPI.11": "Sentinel events are defined, reported and investigated.",
}

# Where the numbers on each page come from. A surveyor who wants to see the raw record should be
# able to find it from the page itself, not from a manual.
SOURCES = {
    "IMT.05": "Windows file-access audit events collected by the FileGuard agent; security alert record.",
    "IMT.06": "Recovery repository (one version kept per changed file); ransomware signals; decoy files. "
    "The paper-file borrow register stays the medical records department's; the movement log printed "
    "under IMT.08 is its electronic equivalent for the files on the servers.",
    "IMT.07": "Recovery repository storage; console-approved deletions with approver, reason and expiry.",
    "IMT.08": "File event trail per file and per account, with server, time and action.",
    "IMT.10": "Fire drills run against the real alarm chain, each with its steps recorded; every test the "
    "system ran in the period is listed on the test summary page that follows the standard pages.",
    "IMT.11": "Server heartbeat history and offline alerts recorded by the management console, "
    "and the fire drills run against the alarm chain.",
    "IMT.12": "File-level protection and restore evidence supporting EHA-IMT-12: restores performed from "
    "the recovery repository, copies that could not be made, restores that failed, and restore requests "
    "with their decisions. The hospital's own system backup "
    "(Oracle RMAN and datapump, run by DXC, 15-day retention) is the backup of record; this page is the "
    "file-level layer that sits under it and does not replace it.",
    "QPI.08": "Alert record and per-server activity, as also printed in the weekly report.",
    "QPI.10": "Security alert record with acknowledgement and, once filed, the OVR reference; each "
    "alert also prints as a one-page incident sheet for the quality department.",
    "QPI.11": "Confirmed ransomware bursts and the automatic responses taken.",
}


def _row():
    row = db.q("SELECT * FROM gahar_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO gahar_settings (id,hospital_name,policy_refs,period_days,updated_at,updated_by) "
            "VALUES (1,'Nile of Hope Hospital','',30,'','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM gahar_settings WHERE id=1", one=True)


def _lines(value):
    return [line.strip() for line in (value or "").splitlines() if line.strip()]


def _default_refs():
    return [f"{standard}={reference}" for standard, reference in DEFAULT_POLICY_REFS.items()]


def current():
    row = _row()
    stored = _lines(row["policy_refs"])
    refs = stored or _default_refs()
    covered = [DEFAULT_POLICY_REFS[standard] for standard in SECTIONS if standard in DEFAULT_POLICY_REFS]
    return {
        "hospital_name": row["hospital_name"],
        "policy_refs": refs,
        "policy_refs_prefilled": not stored,
        "policy_codes": list(POLICY_CODES),
        "policy_set": {
            "covered": covered,
            "elsewhere": [code for code in POLICY_CODES if code not in covered],
        },
        "period_days": int(row["period_days"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "sections": list(SECTIONS),
        "asks": dict(ASKS),
        "sources": dict(SOURCES),
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the GAHAR pack settings as a JSON object.")
    hospital = str(payload.get("hospital_name", "Nile of Hope Hospital")).strip()[:120]
    if not hospital:
        raise ValueError("Enter the hospital name as it should appear on the pack.")
    refs = payload.get("policy_refs", [])
    if isinstance(refs, str):
        refs = _lines(refs)
    if not isinstance(refs, list):
        raise ValueError("Send the policy references as a list of lines.")
    if len(refs) > MAX_POLICY_LINES:
        raise refusals.Refusal(
            "gahar.too_many_policy_lines", f"Keep at most {MAX_POLICY_LINES} policy reference lines.",
            limit=MAX_POLICY_LINES,
        )
    cleaned = []
    for raw in refs:
        line = str(raw).strip()[:160]
        if not line:
            continue
        if "=" not in line:
            raise ValueError(
                "Write each policy reference as STANDARD=your reference, for example IMT.05=QM-07."
            )
        standard, reference = line.split("=", 1)
        standard = standard.strip().upper()
        reference = reference.strip()
        if standard not in SECTIONS:
            raise ValueError(
                f"'{standard}' is not one of the standards in the pack: {', '.join(SECTIONS)}."
            )
        if not reference:
            raise refusals.Refusal(
                "gahar.policy_reference_missing",
                f"Give the policy reference for {standard}, or remove the line.",
                standard=standard,
            )
        cleaned.append(f"{standard}={reference}")
    try:
        days = int(payload.get("period_days", DEFAULT_DAYS))
    except (TypeError, ValueError):
        raise ValueError("The period must be a whole number of days.") from None
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise refusals.Refusal(
            "gahar.period_out_of_range", f"The period must be {MIN_DAYS}-{MAX_DAYS} days.",
            low=MIN_DAYS, high=MAX_DAYS,
        )
    return {"hospital_name": hospital, "policy_refs": "\n".join(cleaned), "period_days": days}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE gahar_settings SET hospital_name=?,policy_refs=?,period_days=?,updated_at=?,"
            "updated_by=? WHERE id=1",
            (
                values["hospital_name"],
                values["policy_refs"],
                values["period_days"],
                audit.now(),
                actor,
            ),
        )
        audit.log(
            actor,
            "gahar.settings.save",
            f"{values['hospital_name']}, {values['period_days']} days, "
            f"{len(values['policy_refs'].splitlines())} policy reference(s)",
        )
    return current()


def _count(table, since, where="", params=(), column="ts"):
    clause = f" AND {where}" if where else ""
    row = db.q(
        f"SELECT COUNT(*) AS c FROM {table} WHERE {column}>=?{clause}",
        (since,) + tuple(params),
        one=True,
    )
    return int(row["c"])


def _one(sql, params=()):
    row = db.q(sql, params, one=True)
    return int(row["c"]) if row else 0


def _storage():
    try:
        row = db.q(
            "SELECT COUNT(*) AS files,COALESCE(SUM(bytes),0) AS total FROM recovery_events", one=True
        )
        total = int(row["total"]) / (1024 ** 3)
        return f"{total:,.1f} GB"
    except Exception:
        return "-"


def _when(value):
    return str(value or "-")[:16].replace("T", " ")


def evidence(days=None):
    """Everything the pack prints, as plain data. No formatting here."""
    settings = current()
    days = int(days or settings["period_days"])
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise refusals.Refusal(
            "gahar.period_out_of_range", f"The period must be {MIN_DAYS}-{MAX_DAYS} days.",
            low=MIN_DAYS, high=MAX_DAYS,
        )
    since = audit.since(days * 86400)
    refs = dict(line.split("=", 1) for line in settings["policy_refs"] if "=" in line)

    def count(table, where="", column="ts", params=()):
        return _count(table, since, where, params, column)

    def alert_count(where=""):
        """Alerts raised by real activity. A fire drill is evidence, not an incident."""
        clause = f"{where} AND drill=0" if where else "drill=0"
        return _count("security_alerts", since, clause)

    # IMT.05 - who reached the files, and what looked wrong.
    events = count("file_events")
    accounts = _one(
        "SELECT COUNT(DISTINCT win_user) AS c FROM file_events WHERE ts>=? "
        "AND win_user IS NOT NULL AND win_user<>''",
        (since,),
    )
    after_hours = alert_count("kind='afterhours'")
    sensitive = alert_count("kind='sensitive_access'")
    removable = alert_count("kind LIKE 'removable%'")
    by_account = [
        dict(row)
        for row in db.q(
            "SELECT win_user,COUNT(*) AS c FROM file_events WHERE ts>=? "
            "AND win_user IS NOT NULL AND win_user<>'' GROUP BY win_user ORDER BY c DESC LIMIT 8",
            (since,),
        )
    ]

    # IMT.06 - what was protected, and what tried to destroy it.
    versions = count("recovery_events", "kind='version_captured'")
    restored = count("recovery_events", "kind='restored'")
    bursts = alert_count("kind='burst'")
    signals = alert_count(
        "kind IN ('shadow_copy_delete','ransomware_extension','canary_touch')"
    )
    decoys = _one("SELECT COUNT(*) AS c FROM canaries WHERE state='planted'")
    canary_rows = [
        dict(row)
        for row in db.q("SELECT device,path,state FROM canaries ORDER BY device,path LIMIT 12")
    ]

    # IMT.07 - what was destroyed, and only with a name against it.
    from . import retention

    retention_row = retention.current()
    retention_line = retention.statement()
    purges = count("recovery_purges")
    refused = count("recovery_purges", "state='refused'")
    purge_rows = [
        dict(row)
        for row in db.q(
            "SELECT ts,relative_path,actor,reason,state FROM recovery_purges "
            "WHERE ts>=? ORDER BY id DESC LIMIT 10",
            (since,),
        )
    ]

    # IMT.08 - the movement logbook.
    distinct_files = _one(
        "SELECT COUNT(DISTINCT file) AS c FROM file_events WHERE ts>=? AND file IS NOT NULL", (since,)
    )
    by_action = [
        dict(row)
        for row in db.q(
            "SELECT action,COUNT(*) AS c FROM file_events WHERE ts>=? GROUP BY action "
            "ORDER BY c DESC LIMIT 10",
            (since,),
        )
    ]

    # IMT.11 - did the monitoring itself stay awake.
    devices = _one("SELECT COUNT(*) AS c FROM devices")
    reporting = _one("SELECT COUNT(*) AS c FROM devices WHERE last_seen>=?", (audit.since(900),))
    offline = alert_count("kind='offline'")
    recovered = count("audit", "action='alert.recovered'")
    drills = drill.summary(days)
    drill_rows = [
        dict(row)
        for row in db.q(
            "SELECT ts,actor,file_count,detected,alerted,mailed,responded,result FROM drill_runs "
            "WHERE ts>=? ORDER BY id DESC LIMIT 12",
            (since,),
        )
    ]
    heartbeat_rows = [
        dict(row)
        for row in db.q("SELECT hostname,last_seen FROM devices ORDER BY hostname LIMIT 20")
    ]

    # IMT.12 - the backup path, proven by restores and by the scheduled verification.
    from . import verify as verification

    verifications = verification.summary(days)
    verification_runs = db.q(
        "SELECT r.created_at, r.completed_at, r.status, r.relative_path, d.hostname "
        "FROM restore_requests r LEFT JOIN devices d ON d.id=r.device_id "
        "WHERE r.kind='verification' AND r.created_at>=? ORDER BY r.id DESC LIMIT 12",
        (since,),
    )
    restore_rows = [
        dict(row)
        for row in db.q(
            "SELECT r.ts,d.hostname AS device,r.relative_path,r.message FROM recovery_events r "
            "JOIN devices d ON d.id=r.device_id WHERE r.ts>=? AND r.kind='restored' "
            "ORDER BY r.id DESC LIMIT 10",
            (since,),
        )
    ]
    restore_requests = count("requests", column="created_at")
    # The three things that go wrong quietly: a copy that could not be made, a restore that did not
    # finish, and a machine that has stopped reporting at all.
    failed_copies = count("recovery_events", "kind='scan_failed'")
    failed_restores = count("recovery_events", "kind IN ('restore_failed','restore_conflict')")
    silent_devices = _one(
        "SELECT COUNT(*) AS c FROM devices WHERE last_seen IS NULL OR last_seen<?", (audit.since(900),)
    )

    # QPI.08 / QPI.10 / QPI.11 - the incident record.
    alerts = alert_count()
    acknowledged = _one(
        "SELECT COUNT(*) AS c FROM security_alerts WHERE ts>=? AND drill=0 "
        "AND acknowledged_by IS NOT NULL AND acknowledged_by<>''",
        (since,),
    )
    alert_rows = [
        dict(row)
        for row in db.q(
            "SELECT ts,kind,device,detail,notified,acknowledged_by,ovr_ref FROM security_alerts "
            "WHERE ts>=? AND drill=0 ORDER BY id DESC LIMIT 12",
            (since,),
        )
    ]
    by_device = [
        dict(row)
        for row in db.q(
            "SELECT device,COUNT(*) AS c FROM file_events WHERE ts>=? GROUP BY device "
            "ORDER BY c DESC LIMIT 10",
            (since,),
        )
    ]
    responses = count("security_responses", "drill=0")
    response_rows = [
        dict(row)
        for row in db.q(
            "SELECT ts,account,device,smb_state,ad_state FROM security_responses "
            "WHERE ts>=? AND drill=0 ORDER BY id DESC LIMIT 10",
            (since,),
        )
    ]

    tests = {
        "kinds": [
            {
                "name": "Restore verification",
                "what": "One stored copy is brought back to a verification folder on the file server "
                "and the result is recorded here; a copy nobody has restored is a promise, not evidence.",
                "runs": verifications["runs"],
                "passed": verifications["passed"],
                "last": verifications["last_when"] or "not run",
            },
            {
                "name": "Alarm chain (fire drill)",
                "what": "Detection at the threshold, the alert, the mail and the response decision, run "
                "against decoy files on a drill machine so no real file or account is touched.",
                "runs": drills["total"],
                "passed": drills["passed"],
                "last": _when(drills["last_ts"]),
            },
        ],
        "runs": [
            {
                "when": _when(row["ts"]),
                "who": str(row["actor"])[:24],
                "what": "Alarm chain (fire drill)",
                "scope": f"{row['file_count']:,} decoy files",
                "result": row["result"],
            }
            for row in drill_rows
        ]
        + [
            {
                "when": str(row["completed_at"] or row["created_at"])[:16].replace("T", " "),
                "who": row["hostname"] or "-",
                "what": "Restore verification",
                "scope": str(row["relative_path"])[-44:],
                "result": row["status"],
            }
            for row in verification_runs
        ],
    }

    data = {
        "hospital": settings["hospital_name"],
        "days": days,
        "since": since,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "refs": refs,
        "policy_set": settings["policy_set"],
        "tests": tests,
        "sections": [
            {
                "standard": "IMT.05",
                "asks": ASKS["IMT.05"],
                "source": SOURCES["IMT.05"],
                "ref": refs.get("IMT.05", ""),
                "metrics": [
                    ("File events recorded", f"{events:,}"),
                    ("Accounts seen", f"{accounts:,}"),
                    ("After-hours alerts", f"{after_hours:,}"),
                    ("Sensitive-name alerts", f"{sensitive:,}"),
                    ("Removable-media alerts", f"{removable:,}"),
                ],
                "table": (
                    "WHO ACTUALLY ACCESSED FILES (TOP 8)",
                    ("ACCOUNT", "EVENTS"),
                    [(row["win_user"] or "-", f"{row['c']:,}") for row in by_account],
                ),
            },
            {
                "standard": "IMT.06",
                "asks": ASKS["IMT.06"],
                "source": SOURCES["IMT.06"],
                "ref": refs.get("IMT.06", ""),
                "metrics": [
                    ("Versions kept", f"{versions:,}"),
                    ("Restores performed", f"{restored:,}"),
                    ("Burst alerts", f"{bursts:,}"),
                    ("Wipe-shape alerts", f"{signals:,}"),
                    ("Decoy files planted", f"{decoys:,}"),
                ],
                "table": (
                    "DECOY FILES ON THE FILE SERVERS",
                    ("SERVER", "DECOY FILE", "STATE"),
                    [
                        (row["device"], str(row["path"]).rsplit("\\", 1)[-1], row["state"])
                        for row in canary_rows
                    ],
                ),
            },
            {
                "standard": "IMT.07",
                "asks": ASKS["IMT.07"],
                "source": SOURCES["IMT.07"] + " " + retention_line,
                "ref": refs.get("IMT.07", ""),
                "metrics": [
                    ("Retention", "forever" if retention_row["mode"] == retention.FOREVER else f"{retention_row['days']:,} days"),
                    ("Approved deletions", f"{purges:,}"),
                    ("Deletions refused", f"{refused:,}"),
                    ("Recovery storage", _storage()),
                ],
                "table": (
                    "DELETIONS APPROVED IN THIS PERIOD",
                    ("WHEN (UTC)", "PATH", "APPROVED BY", "REASON"),
                    [
                        (
                            _when(row["ts"]),
                            str(row["relative_path"])[-52:],
                            row["actor"],
                            str(row["reason"])[:40],
                        )
                        for row in purge_rows
                    ],
                ),
            },
            {
                "standard": "IMT.08",
                "asks": ASKS["IMT.08"],
                "source": SOURCES["IMT.08"],
                "ref": refs.get("IMT.08", ""),
                "metrics": [
                    ("File events in the period", f"{events:,}"),
                    ("Distinct files touched", f"{distinct_files:,}"),
                    ("Accounts seen", f"{accounts:,}"),
                ],
                "table": (
                    "MOVEMENT BY ACTION",
                    ("ACTION", "EVENTS"),
                    [(row["action"] or "-", f"{row['c']:,}") for row in by_action],
                ),
            },
            {
                "standard": "IMT.10",
                "asks": ASKS["IMT.10"],
                "source": SOURCES["IMT.10"],
                "ref": refs.get("IMT.10", ""),
                "metrics": [
                    ("Tests run", f"{drills['total']:,}"),
                    ("Passed", f"{drills['passed']:,}/{drills['total']:,}"),
                    ("Last test", _when(drills["last_ts"])),
                ],
                "table": (
                    "TESTS RUN IN THIS PERIOD",
                    ("WHEN (UTC)", "RUN BY", "FILES", "DETECTED", "RESULT"),
                    [
                        (
                            _when(row["ts"]),
                            str(row["actor"])[:24],
                            f"{row['file_count']:,}",
                            "yes" if row["detected"] else "no",
                            row["result"],
                        )
                        for row in drill_rows
                    ],
                ),
            },
            {
                "standard": "IMT.11",
                "asks": ASKS["IMT.11"],
                "source": SOURCES["IMT.11"],
                "ref": refs.get("IMT.11", ""),
                "metrics": [
                    ("Machines reporting now", f"{reporting:,}"),
                    ("Machines registered", f"{devices:,}"),
                    ("Offline alerts", f"{offline:,}"),
                    ("Recoveries recorded", f"{recovered:,}"),
                    ("Fire drills run", f"{drills['passed']}/{drills['total']} passed"),
                ],
                "table": (
                    "SERVER HEARTBEATS NOW",
                    ("SERVER", "LAST SEEN (UTC)", "STATE"),
                    [
                        (
                            row["hostname"],
                            _when(row["last_seen"]),
                            "reporting" if str(row["last_seen"] or "") >= audit.since(900) else "silent",
                        )
                        for row in heartbeat_rows
                    ],
                ),
            },
            {
                "standard": "IMT.12",
                "asks": ASKS["IMT.12"],
                "source": SOURCES["IMT.12"],
                "ref": refs.get("IMT.12", ""),
                "metrics": [
                    ("Restores performed", f"{restored:,}"),
                    ("Restores that failed", f"{failed_restores:,}"),
                    ("Copies that failed", f"{failed_copies:,}"),
                    ("Machines silent now", f"{silent_devices:,}"),
                    ("Restore verifications", f"{verifications['passed']:,}/{verifications['runs']:,}"),
                ],
                "table": (
                    f"RECENT RESTORES ({restore_requests} requests in the period)",
                    ("WHEN (UTC)", "SERVER", "FILE", "NOTE"),
                    [
                        (
                            _when(row["ts"]),
                            row["device"],
                            str(row["relative_path"])[-44:],
                            str(row["message"])[:36],
                        )
                        for row in restore_rows
                    ],
                ),
            },
            {
                "standard": "QPI.08",
                "asks": ASKS["QPI.08"],
                "source": SOURCES["QPI.08"],
                "ref": refs.get("QPI.08", ""),
                "metrics": [
                    ("Alerts in the period", f"{alerts:,}"),
                    ("Acknowledged", f"{acknowledged:,}"),
                    ("File events aggregated", f"{events:,}"),
                ],
                "table": (
                    "ACTIVITY BY SERVER",
                    ("SERVER", "EVENTS"),
                    [(row["device"] or "-", f"{row['c']:,}") for row in by_device],
                ),
            },
            {
                "standard": "QPI.10",
                "asks": ASKS["QPI.10"],
                "source": SOURCES["QPI.10"],
                "ref": refs.get("QPI.10", ""),
                "metrics": [
                    ("Security alerts recorded", f"{alerts:,}"),
                    ("Acknowledged", f"{acknowledged:,}"),
                    ("Automatic responses", f"{responses:,}"),
                ],
                "table": (
                    "INCIDENT RECORD (MOST RECENT 12)",
                    ("WHEN (UTC)", "WHAT", "SERVER", "NOTIFIED", "OVR"),
                    [
                        (
                            _when(a["ts"]),
                            a["kind"],
                            a["device"],
                            str(a["notified"])[:40],
                            a["ovr_ref"] or "not filed",
                        )
                        for a in alert_rows
                    ],
                ),
            },
            {
                "standard": "QPI.11",
                "asks": ASKS["QPI.11"],
                "source": SOURCES["QPI.11"],
                "ref": refs.get("QPI.11", ""),
                "metrics": [
                    ("Confirmed bursts", f"{bursts:,}"),
                    ("Automatic responses", f"{responses:,}"),
                ],
                "table": (
                    "RESPONSES TAKEN",
                    ("WHEN (UTC)", "ACCOUNT", "SERVER", "SESSIONS", "DIRECTORY"),
                    [
                        (_when(row["ts"]), row["account"], row["device"], row["smb_state"], row["ad_state"])
                        for row in response_rows
                    ],
                ),
            },
        ],
    }
    return data
