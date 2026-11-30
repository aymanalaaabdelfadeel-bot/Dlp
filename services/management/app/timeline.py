"""One account or one machine, everything FileGuard knows, in the order it happened.

After an incident the facts are already here, spread across six tables: the file events, the recovery
copies, the alerts, the responses, the restores and the directory changes. Reading them one table at
a time is how a timeline gets rebuilt by hand at midnight, and how a step gets missed.

This puts them in one list, oldest first, with the source named on every row so nothing is taken on
trust. It reads only. It never decides anything and it never changes anything.
"""

from datetime import datetime, timedelta, timezone

from . import audit, db

MAX_ROWS = 500
MAX_HOURS = 24 * 30
DEFAULT_HOURS = 24
SOURCES = ("files", "recovery", "alerts", "responses", "restores", "directory", "console")


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _window(hours=DEFAULT_HOURS, start=None, end=None):
    hours = max(1, min(int(hours or DEFAULT_HOURS), MAX_HOURS))
    end_at = end or datetime.now(timezone.utc)
    start_at = start or (end_at - timedelta(hours=hours))
    return _iso(start_at), _iso(end_at)


def events(subject, hours=DEFAULT_HOURS, start=None, end=None, limit=MAX_ROWS, sources=None):
    """Everything that names this account or this machine, oldest first.

    `subject` is matched against the account name (as the agents write it) and against the machine
    name. Both are matched exactly after trimming, plus a domain-stripped comparison for accounts,
    because the same person appears as NILEHOPE\\ahmed and as ahmed.
    """
    subject = str(subject or "").strip()
    if not subject:
        raise ValueError("Name an account or a machine to build a timeline for.")
    start_ts, end_ts = _window(hours, start, end)
    limit = max(1, min(int(limit or MAX_ROWS), MAX_ROWS))
    wanted = set(sources or SOURCES)
    bare = subject.split("\\")[-1].split("@")[0].strip().lower()
    rows = []

    def add(source, kind, ts, summary, detail="", device="", **extra):
        rows.append(
            {
                "source": source,
                "kind": kind,
                "ts": ts,
                "summary": summary,
                "detail": detail or "",
                "device": device or "",
                **extra,
            }
        )

    if "files" in wanted:
        for row in db.q(
            "SELECT ts,win_user,device,action,file,result FROM file_events "
            "WHERE ts>=? AND ts<? AND (win_user=? OR device=? OR LOWER(win_user) LIKE ?) "
            "ORDER BY ts LIMIT ?",
            (start_ts, end_ts, subject, subject, f"%{bare}", limit),
        ):
            add(
                "files",
                row["result"] or "file",
                row["ts"],
                f"{row['action']} {row['file'] or ''}".strip(),
                f"by {row['win_user'] or 'unknown'} on {row['device'] or 'unknown'}",
                row["device"] or "",
                action=row["action"] or "",
                file=row["file"] or "",
                user=row["win_user"] or "",
            )

    if "recovery" in wanted:
        for row in db.q(
            "SELECT r.ts,r.kind,r.relative_path,r.message,d.hostname FROM recovery_events r "
            "LEFT JOIN devices d ON d.id=r.device_id "
            "WHERE r.ts>=? AND r.ts<? AND d.hostname=? ORDER BY r.ts LIMIT ?",
            (start_ts, end_ts, subject, limit),
        ):
            add(
                "recovery",
                row["kind"],
                row["ts"],
                f"{row['kind']}: {row['relative_path']}",
                row["message"] or "",
                row["hostname"] or "",
                path=row["relative_path"] or "",
                message=row["message"] or "",
            )

    if "alerts" in wanted:
        for row in db.q(
            "SELECT ts,kind,device,detail,acknowledged_by FROM security_alerts "
            "WHERE ts>=? AND ts<? AND (device=? OR detail LIKE ?) ORDER BY ts LIMIT ?",
            (start_ts, end_ts, subject, f"%{subject}%", limit),
        ):
            add(
                "alerts",
                row["kind"],
                row["ts"],
                row["detail"],
                f"acknowledged by {row['acknowledged_by']}" if row["acknowledged_by"] else "not acknowledged",
                row["device"] or "",
                text=row["detail"] or "",
                acknowledged_by=row["acknowledged_by"] or "",
            )

    if "responses" in wanted:
        for row in db.q(
            "SELECT ts,device,account,file_count,ad_state,smb_state,trigger_file FROM security_responses "
            "WHERE ts>=? AND ts<? AND (account=? OR device=?) ORDER BY ts LIMIT ?",
            (start_ts, end_ts, subject, subject, limit),
        ):
            add(
                "responses",
                "response",
                row["ts"],
                f"Response on {row['device']}: account {row['account']}",
                f"{row['file_count']} file(s), SMB {row['smb_state']}, AD {row['ad_state']}, "
                f"first file {row['trigger_file']}",
                row["device"] or "",
                account=row["account"] or "",
                file_count=row["file_count"],
                smb_state=row["smb_state"] or "",
                ad_state=row["ad_state"] or "",
                trigger_file=row["trigger_file"] or "",
            )

    if "restores" in wanted:
        for row in db.q(
            "SELECT created_at,requested_by,relative_path,status,decided_by FROM restore_requests "
            "WHERE created_at>=? AND created_at<? AND (requested_by=? OR relative_path LIKE ?) "
            "ORDER BY created_at LIMIT ?",
            (start_ts, end_ts, subject, f"%{bare}%", limit),
        ):
            add(
                "restores",
                "restore",
                row["created_at"],
                f"Restore of {row['relative_path']}: {row['status']}",
                f"asked for by {row['requested_by']}"
                + (f", decided by {row['decided_by']}" if row["decided_by"] else ""),
                path=row["relative_path"] or "",
                status=row["status"] or "",
                requested_by=row["requested_by"] or "",
                decided_by=row["decided_by"] or "",
            )

    if "directory" in wanted:
        for row in db.q(
            "SELECT ts,event_id,host,actor,target,detail,alerted FROM ad_events "
            "WHERE ts>=? AND ts<? AND (actor LIKE ? OR target LIKE ? OR host=?) ORDER BY ts LIMIT ?",
            (start_ts, end_ts, f"%{bare}%", f"%{bare}%", subject, limit),
        ):
            add(
                "directory",
                f"event {row['event_id']}",
                row["ts"],
                f"{row['actor'] or 'unknown'} -> {row['target'] or 'unknown'}",
                (row["detail"] or "") + (" (alerted)" if row["alerted"] else " (stored only)"),
                row["host"] or "",
                actor=row["actor"] or "",
                target=row["target"] or "",
                note=row["detail"] or "",
                alerted=bool(row["alerted"]),
            )

    if "console" in wanted:
        for row in db.q(
            "SELECT ts,actor,action,target,outcome FROM audit "
            "WHERE ts>=? AND ts<? AND (actor=? OR target LIKE ?) ORDER BY ts LIMIT ?",
            (start_ts, end_ts, subject, f"%{subject}%", limit),
        ):
            add(
                "console",
                row["action"],
                row["ts"],
                f"{row['action']}: {row['target']}",
                row["outcome"] or "",
                action=row["action"] or "",
                target=row["target"] or "",
                outcome=row["outcome"] or "",
            )

    rows.sort(key=lambda row: str(row["ts"]))
    return rows[:limit]


def summary(rows, subject=""):
    """The one-line shape of a timeline: how much, from where, over what period."""
    counts = {}
    for row in rows:
        counts[row["source"]] = counts.get(row["source"], 0) + 1
    return {
        "subject": subject,
        "total": len(rows),
        "by_source": counts,
        "first": rows[0]["ts"] if rows else "",
        "last": rows[-1]["ts"] if rows else "",
        "empty": not rows,
    }


def text(rows, subject=""):
    """The same timeline as plain text, for a case file or an email."""
    head = summary(rows, subject)
    lines = [f"FileGuard timeline for {subject}", f"{head['first']} to {head['last']}", ""]
    if head["empty"]:
        lines.append("Nothing recorded for this name in the period.")
    for row in rows:
        lines.append(
            f"{row['ts']}  [{row['source']}]  {row['summary']}"
            + (f"  ({row['detail']})" if row["detail"] else "")
        )
    lines += ["", "Every line names its source. File events are permissions evaluated, not content read."]
    return "\n".join(lines) + "\n"


def now_stamp():
    return audit.now()
