"""Per-account behavioural baseline: what a normal day looks like, and what a day that is not.

The fixed burst threshold answers "how many files is too many for anyone". This answers the sharper
question: "how many is too many for *this account*". A radiologist at 900 files is a Tuesday; the
receptionist at 900 files is not. So each account's own daily volume is learned, and a day that
stands far outside it raises its own alert, beside the fixed threshold rather than instead of it.

Two rules keep it honest:

- Nothing is learned from a day that has not finished, and nothing is compared against a baseline the
  account does not have. An account in its first weeks stays quiet instead of alerting on its own
  history being short.
- The comparison is a median, not a mean: one already-unusual day must not raise the bar for the next.
"""

from datetime import date, datetime, timedelta, timezone

from . import alerts, audit, db, refusals

DEFAULT_LEARNING_DAYS = 14
MIN_LEARNING_DAYS, MAX_LEARNING_DAYS = 3, 90
DEFAULT_MULTIPLIER = 8.0
MIN_MULTIPLIER, MAX_MULTIPLIER = 2.0, 50.0
DEFAULT_MIN_FILES = 200
MIN_FILES, MAX_FILES = 20, 200000


def _row():
    row = db.q("SELECT * FROM baseline_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO baseline_settings (id,enabled,learning_days,multiplier,min_files,"
            "updated_at,updated_by) VALUES (1,1,?,?,?,'','')",
            (DEFAULT_LEARNING_DAYS, DEFAULT_MULTIPLIER, DEFAULT_MIN_FILES),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM baseline_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "learning_days": int(row["learning_days"]),
        "multiplier": float(row["multiplier"]),
        "min_files": int(row["min_files"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_learning_days": MIN_LEARNING_DAYS,
        "max_learning_days": MAX_LEARNING_DAYS,
        "min_multiplier": MIN_MULTIPLIER,
        "max_multiplier": MAX_MULTIPLIER,
        "min_files_floor": MIN_FILES,
        "max_files_ceiling": MAX_FILES,
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the baseline settings as a JSON object.")
    try:
        days = int(payload.get("learning_days", DEFAULT_LEARNING_DAYS))
    except (TypeError, ValueError):
        raise ValueError("The learning window must be a whole number of days.") from None
    if not MIN_LEARNING_DAYS <= days <= MAX_LEARNING_DAYS:
        raise refusals.Refusal(
            "baseline.learning_window_out_of_range",
            f"The learning window must be {MIN_LEARNING_DAYS}-{MAX_LEARNING_DAYS} days.",
            low=MIN_LEARNING_DAYS, high=MAX_LEARNING_DAYS,
        )
    try:
        multiplier = float(payload.get("multiplier", DEFAULT_MULTIPLIER))
    except (TypeError, ValueError):
        raise ValueError("The sensitivity must be a number.") from None
    if not MIN_MULTIPLIER <= multiplier <= MAX_MULTIPLIER:
        raise ValueError(
            f"The sensitivity must be between {MIN_MULTIPLIER:g} and {MAX_MULTIPLIER:g} times the "
            "account's usual day."
        )
    try:
        min_files = int(payload.get("min_files", DEFAULT_MIN_FILES))
    except (TypeError, ValueError):
        raise ValueError("The file floor must be a whole number.") from None
    if not MIN_FILES <= min_files <= MAX_FILES:
        raise refusals.Refusal(
            "baseline.file_floor_out_of_range", f"The file floor must be {MIN_FILES}-{MAX_FILES}.",
            low=MIN_FILES, high=MAX_FILES,
        )
    return {
        "enabled": 1 if payload.get("enabled") else 0,
        "learning_days": days,
        "multiplier": multiplier,
        "min_files": min_files,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE baseline_settings SET enabled=?,learning_days=?,multiplier=?,min_files=?,"
            "updated_at=?,updated_by=? WHERE id=1",
            (values["enabled"], values["learning_days"], values["multiplier"], values["min_files"],
             audit.now(), actor),
        )
        audit.log(
            actor,
            "baseline.settings.save",
            f"{'on' if values['enabled'] else 'off'}, {values['learning_days']} days, "
            f"x{values['multiplier']:g}, floor {values['min_files']}",
        )
    return current()


def _next_day(day):
    """The midnight after a day: the end of a day is exclusive, so nothing in its last second is lost."""
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat() + "T00:00:00Z"


def _day(offset=0):
    return (datetime.now(timezone.utc) - timedelta(days=offset)).strftime("%Y-%m-%d")


def rollup(day=None):
    """Store one finished day per account: distinct files touched, and events.

    Today is deliberately not rolled up. A day still in progress compared with whole days would alert
    every morning at ten o'clock.
    """
    day = day or _day(1)
    if day >= _day(0):
        raise ValueError("Only finished days are learned.")
    rows = db.q(
        "SELECT win_user AS account, COUNT(DISTINCT file) AS files, COUNT(*) AS events "
        "FROM file_events WHERE ts>=? AND ts<? AND win_user IS NOT NULL AND win_user<>'' "
        "AND result IN ('allowed','observed') GROUP BY win_user",
        (day + "T00:00:00Z", _next_day(day)),
    )
    with db.transaction():
        for row in rows:
            existing = db.q(
                "SELECT id FROM baseline_days WHERE account=? AND day=?", (row["account"], day), one=True
            )
            if existing:
                db.q(
                    "UPDATE baseline_days SET files=?,events=? WHERE id=?",
                    (int(row["files"]), int(row["events"]), existing["id"]),
                )
            else:
                db.q(
                    "INSERT INTO baseline_days (account,day,files,events) VALUES (?,?,?,?)",
                    (row["account"], day, int(row["files"]), int(row["events"])),
                )
    return {"day": day, "accounts": len(rows)}


def _baseline(account, days):
    rows = db.q(
        "SELECT files FROM baseline_days WHERE account=? AND day>=? AND day<? ORDER BY day",
        (account, _day(days), _day(0)),
    )
    values = sorted(int(row["files"]) for row in rows)
    if not values:
        return None
    middle = len(values) // 2
    median = values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2
    return {"days": len(values), "median": median, "peak": values[-1]}


def profiles(limit=10):
    """Today so far against each account's own usual day, for the console."""
    settings = current()
    _ensure_rollup()
    rows = db.q(
        "SELECT win_user AS account, COUNT(DISTINCT file) AS files FROM file_events "
        "WHERE ts>=? AND win_user IS NOT NULL AND win_user<>'' "
        "AND result IN ('allowed','observed') GROUP BY win_user ORDER BY files DESC LIMIT 50",
        (_day(0) + "T00:00:00Z",),
    )
    out = []
    for row in rows:
        base = _baseline(row["account"], settings["learning_days"])
        if not base or base["days"] < MIN_LEARNING_DAYS:
            continue
        ratio = (row["files"] / base["median"]) if base["median"] else 0.0
        out.append(
            {
                "account": row["account"],
                "today": int(row["files"]),
                "usual": base["median"],
                "peak": base["peak"],
                "days": base["days"],
                "times": round(ratio, 1),
            }
        )
    out.sort(key=lambda item: item["times"], reverse=True)
    return out[:limit]


def recent(limit=10):
    return [
        dict(row)
        for row in db.q(
            "SELECT id,ts,device,detail,notified FROM security_alerts "
            "WHERE kind='baseline_deviation' AND drill=0 ORDER BY id DESC LIMIT ?",
            (limit,),
        )
    ]


def _ensure_rollup():
    """Learn every finished day in the window once.

    A fresh install has history in the event table but nothing learned yet, so the first pass fills
    the whole window rather than one day. The marker row keeps the worker from redoing it every 30
    seconds.
    """
    for offset in range(1, current()["learning_days"] + 1):
        finished = _day(offset)
        if db.q("SELECT id FROM baseline_state WHERE account='*' AND day=?", (finished,), one=True):
            continue
        try:
            rollup(finished)
        finally:
            db.q(
                "INSERT INTO baseline_state (account,day,alerted_at,detail) VALUES ('*',?,?,?)",
                (finished, audit.now(), "daily rollup"),
            )


def check_once(sender=None):
    """One pass over today's volume against each account's learned day."""
    settings = current()
    if not settings["enabled"]:
        return {"alerts": 0, "skipped": "the behavioural baseline is off"}
    _ensure_rollup()
    day = _day(0)
    rows = db.q(
        "SELECT win_user AS account, COUNT(DISTINCT file) AS files, COUNT(*) AS events, "
        "MIN(device) AS device FROM file_events WHERE ts>=? AND win_user IS NOT NULL "
        "AND win_user<>'' AND result IN ('allowed','observed') GROUP BY win_user",
        (day + "T00:00:00Z",),
    )
    raised = 0
    for row in rows:
        base = _baseline(row["account"], settings["learning_days"])
        if not base or base["days"] < MIN_LEARNING_DAYS or base["median"] <= 0:
            continue  # no history worth comparing against: stay quiet rather than guess
        threshold = max(settings["min_files"], base["median"] * settings["multiplier"])
        if int(row["files"]) < threshold:
            continue
        already = db.q(
            "SELECT id FROM baseline_state WHERE account=? AND day=?", (row["account"], day), one=True
        )
        if already:
            continue
        detail = (
            f"{row['account']} touched {int(row['files']):,} files today; their usual day is "
            f"{base['median']:g} (median of {base['days']} days), which is "
            f"{int(row['files']) / base['median']:,.1f} times their normal"
        )
        notified = "console only"
        mail = alerts.current()
        if mail["enabled"] and mail["smtp_host"] and mail["recipients"]:
            try:
                (sender or alerts.deliver)(
                    mail,
                    f"[FileGuard] {row['account']} is far above their normal file activity",
                    detail + "\n\nThis is a volume comparison against the account's own history, not a "
                    "count of what anyone else did.\n",
                )
                notified = "console and email"
            except Exception as exc:  # a mail problem must not lose the alert
                notified = f"email failed: {str(exc)[:120]}"
        with db.transaction():
            db.q(
                "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
                "VALUES (?,?,?,?,?,?,?)",
                (audit.now(), "baseline_deviation", row["device"] or "-", detail,
                 int(row["files"]), int(row["events"]), notified),
            )
            db.q(
                "INSERT INTO baseline_state (account,day,alerted_at,detail) VALUES (?,?,?,?)",
                (row["account"], day, audit.now(), detail[:300]),
            )
            audit.log("alerting", "baseline.detected", row["account"], f"{detail} ({notified})")
        raised += 1
    return {"alerts": raised}


def summary(days=1):
    row = db.q(
        "SELECT COUNT(*) AS c FROM security_alerts WHERE kind='baseline_deviation' AND drill=0 "
        "AND ts>=?",
        (audit.since(days * 86400),),
        one=True,
    )
    return {"alerts": int(row["c"] or 0), "day": date.today().isoformat()}
