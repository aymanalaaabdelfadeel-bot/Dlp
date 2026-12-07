"""Veeam backup jobs, read from the Veeam server and shown with everything else.

A hospital that runs Veeam has two backup stories: the job scheduler's, and FileGuard's file-level
recovery. The accreditation file wants one page where a job's schedule and its last result sit
beside the rest of the evidence, and the IT office wants to be told when a job failed without
opening another console.

This module is the read side only. It asks the Veeam REST API for the job list and each job's last
result, keeps what it got, and reports the fields it did not recognise instead of guessing at them:
the same discipline as the attendance feed, where a column nobody has seen is listed, not invented.

The service account's password is never stored here. It comes from the environment, like the mail
password, so the console can hold the address and the account name without holding the secret.
"""

import base64
import json
import os
import urllib.error
import urllib.request

from . import audit, db, refusals

MIN_POLL, MAX_POLL = 5, 1440
DEFAULT_POLL = 30
PASSWORD_ENV = "FC_VEEAM_PASSWORD"

# What a job record carries once it is stored. Anything else the API sends is kept in raw and
# reported as an unrecognised field, so a new Veeam version cannot silently change what we show.
FIELDS = {
    "name": "job name",
    "type": "job type",
    "status": "status",
    "last_result": "last result",
    "last_run": "when it last ran",
    "duration_seconds": "how long it took",
    "next_run": "when it is next due",
    "schedule": "schedule",
}

RESULT_ORDER = {"Success": 0, "Warning": 1, "Failed": 2, "None": 3, "InProgress": 4}


def _row():
    row = db.q("SELECT * FROM veeam_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO veeam_settings (id,enabled,base_url,username,verify_tls,poll_minutes,"
            "updated_at,updated_by) VALUES (1,0,'','',1,?,'','')",
            (DEFAULT_POLL,),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM veeam_settings WHERE id=1", one=True)


def current():
    row = _row()
    last = db.q("SELECT MAX(polled_at) AS ts FROM veeam_jobs", one=True)
    return {
        "enabled": bool(row["enabled"]),
        "base_url": row["base_url"],
        "username": row["username"],
        "verify_tls": bool(row["verify_tls"]),
        "poll_minutes": int(row["poll_minutes"]),
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_poll": MIN_POLL,
        "max_poll": MAX_POLL,
        "password_set": bool(os.environ.get(PASSWORD_ENV)),
        "last_poll": (last["ts"] if last and last["ts"] else ""),
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the Veeam settings as a JSON object.")
    url = str(payload.get("base_url", "")).strip().rstrip("/")
    if url and not (url.startswith("https://") or url.startswith("http://")):
        raise ValueError("The Veeam address must start with https:// (or http:// on a lab network).")
    if len(url) > 300:
        raise ValueError("The Veeam address is too long.")
    username = str(payload.get("username", "")).strip()[:120]
    try:
        poll = int(payload.get("poll_minutes", DEFAULT_POLL))
    except (TypeError, ValueError):
        raise ValueError("The poll interval must be a whole number of minutes.") from None
    if not MIN_POLL <= poll <= MAX_POLL:
        raise refusals.Refusal(
            "veeam.poll_out_of_range", f"The poll interval must be {MIN_POLL}-{MAX_POLL} minutes.",
            low=MIN_POLL, high=MAX_POLL,
        )
    enabled = 1 if payload.get("enabled") else 0
    if enabled and not url:
        raise ValueError("Give the Veeam server address before switching the feed on.")
    return {
        "enabled": enabled,
        "base_url": url,
        "username": username,
        "verify_tls": 1 if payload.get("verify_tls", True) else 0,
        "poll_minutes": poll,
    }


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE veeam_settings SET enabled=?,base_url=?,username=?,verify_tls=?,poll_minutes=?,"
            "updated_at=?,updated_by=? WHERE id=1",
            (
                values["enabled"],
                values["base_url"],
                values["username"],
                values["verify_tls"],
                values["poll_minutes"],
                audit.now(),
                actor,
            ),
        )
        audit.log(
            actor,
            "veeam.settings.save",
            "on" if values["enabled"] else "off",
            f"{values['base_url'] or 'no address'}, every {values['poll_minutes']}m",
        )
    return current()


def _pick(value, *names):
    """The first of these keys that exists, so two Veeam versions can be read by one parser."""
    if not isinstance(value, dict):
        return None
    for name in names:
        if name in value and value[name] not in (None, ""):
            return value[name]
    return None


def _seconds(start, end):
    from datetime import datetime

    if not start or not end:
        return 0
    try:
        first = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        second = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
    except ValueError:
        return 0
    return max(0, int((second - first).total_seconds()))


def parse_jobs(payload):
    """One job record per job, plus the fields this parser did not recognise."""
    if isinstance(payload, dict):
        rows = payload.get("data") or payload.get("jobs") or []
    elif isinstance(payload, list):
        rows = payload
    else:
        raise ValueError("Veeam answered with something that is not a job list.")
    jobs, unknown = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = _pick(row, "name", "Name")
        if not name:
            continue
        result = _pick(row, "lastResult", "last_result", "result")
        if isinstance(result, dict):
            status = _pick(result, "status", "Status", "result")
            start = _pick(result, "startTime", "start_time", "creationTime")
            end = _pick(result, "endTime", "end_time")
        else:
            status = result
            start = _pick(row, "lastRun", "last_run")
            end = None
        schedule = _pick(row, "schedule", "Schedule")
        jobs.append(
            {
                "name": str(name)[:200],
                "type": str(_pick(row, "type", "Type") or "")[:60],
                "status": str(_pick(row, "status", "Status") or "")[:40],
                "last_result": str(status or "None")[:40],
                "last_run": str(start or "")[:40],
                "duration_seconds": _seconds(start, end),
                "next_run": str(_pick(row, "nextRun", "next_run") or "")[:40],
                "schedule": json.dumps(schedule, sort_keys=True)[:2000] if schedule else "",
                "raw": json.dumps(row, sort_keys=True)[:8000],
            }
        )
        unknown.update(str(key) for key in row if key not in {
            "id", "name", "Name", "type", "Type", "status", "Status", "lastResult", "last_result",
            "result", "schedule", "Schedule", "nextRun", "next_run", "lastRun", "last_run",
            "description", "Description", "uid", "instanceUid", "platformName", "isDisabled",
            "workload", "objectsCount", "vMachine", "repositoryUid", "virtualMachines",
        })
    return jobs, sorted(unknown)


def store(jobs, unknown):
    """Write what the poll found, keeping the previous result when Veeam sends none."""
    now = audit.now()
    with db.transaction():
        for job in jobs:
            existing = db.q("SELECT name FROM veeam_jobs WHERE name=?", (job["name"],), one=True)
            if existing:
                db.q(
                    "UPDATE veeam_jobs SET type=?,status=?,last_result=?,last_run=?,duration_seconds=?,"
                    "next_run=?,schedule=?,raw=?,polled_at=? WHERE name=?",
                    (
                        job["type"],
                        job["status"],
                        job["last_result"],
                        job["last_run"],
                        job["duration_seconds"],
                        job["next_run"],
                        job["schedule"],
                        job["raw"],
                        now,
                        job["name"],
                    ),
                )
            else:
                db.q(
                    "INSERT INTO veeam_jobs (name,type,status,last_result,last_run,duration_seconds,"
                    "next_run,schedule,raw,polled_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        job["name"],
                        job["type"],
                        job["status"],
                        job["last_result"],
                        job["last_run"],
                        job["duration_seconds"],
                        job["next_run"],
                        job["schedule"],
                        job["raw"],
                        now,
                    ),
                )
        fields = ",".join(unknown)
        if db.q("SELECT value FROM settings WHERE key_name='veeam_unknown_fields'", one=True):
            db.q("UPDATE settings SET value=? WHERE key_name='veeam_unknown_fields'", (fields,))
        else:
            db.q("INSERT INTO settings (key_name,value) VALUES ('veeam_unknown_fields',?)", (fields,))
    return len(jobs)


def fetch(settings=None):
    """Ask the Veeam server for its job states. Returns (payload, error)."""
    settings = settings or current()
    password = os.environ.get(PASSWORD_ENV, "")
    if not settings["base_url"]:
        return None, "No Veeam address is set."
    if not password:
        return None, f"The Veeam service account password is not in {PASSWORD_ENV} on the console host."
    url = settings["base_url"] + "/api/v1/jobs/states"
    token = base64.b64encode(f"{settings['username']}:{password}".encode()).decode()
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": "Basic " + token,
            "Accept": "application/json",
            "x-api-version": "1.1-rev1",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - the address is set in the console
            return json.loads(response.read().decode("utf-8", "replace")), None
    except urllib.error.HTTPError as error:
        return None, f"Veeam answered HTTP {error.code}."
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        return None, f"Veeam could not be reached: {error}."


def poll_once(force=False):
    """Called from the background worker on the console's cadence, or now when a person asks."""
    settings = current()
    if not settings["enabled"] and not force:
        return None
    if settings["last_poll"] and not force:
        from datetime import datetime, timedelta

        try:
            last = datetime.fromisoformat(str(settings["last_poll"]).replace("Z", "+00:00"))
        except ValueError:
            last = None
        if last is not None:
            from datetime import datetime as clock

            now = clock.now(last.tzinfo) if last.tzinfo else clock.utcnow()
            if now - last < timedelta(minutes=int(settings["poll_minutes"])):
                return None
    payload, error = fetch(settings)
    if error:
        audit.log("veeam", "veeam.poll", "failed", error[:300])
        return {"error": error}
    jobs, unknown = parse_jobs(payload)
    store(jobs, unknown)
    audit.log("veeam", "veeam.poll", f"{len(jobs)} job(s)", ",".join(unknown)[:300] or "no unknown fields")
    return {"jobs": len(jobs), "unknown": unknown}


STATUS_WORDS = {
    "success": "Success",
    "warning": "Warning",
    "warnings": "Warning",
    "failed": "Failed",
    "failure": "Failed",
    "error": "Failed",
    "in progress": "InProgress",
    "working": "InProgress",
}


def _status(value):
    text = str(value or "").strip().lower()
    for word, status in STATUS_WORDS.items():
        if word in text:
            return status
    return "None"


def parse_report(subject, body):
    """One job record from a Veeam job-report email.

    Veeam's report body is a list of "Label: value" lines, and the subject carries the result in
    brackets. Both are read here, and a line nobody recognises is reported rather than ignored.
    """
    text = str(body or "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    values, unknown = {}, []
    known = {
        "job name": "name",
        "job": "name",
        "job status": "last_result",
        "status": "last_result",
        "result": "last_result",
        "start time": "start",
        "end time": "end",
        "duration": "duration",
        "next run": "next_run",
    }
    for line in lines:
        if ":" not in line:
            continue
        label, value = line.split(":", 1)
        key = known.get(label.strip().lower())
        if key:
            values[key] = value.strip()
        elif len(label) < 40 and not label.strip().lower().startswith("http"):
            unknown.append(label.strip())
    name = values.get("name") or ""
    subject_text = str(subject or "")
    if not name and subject_text:
        # "Job 'File servers nightly' finished with Success" / "[Success] File servers nightly"
        quoted = subject_text.split("'")
        if len(quoted) >= 3:
            name = quoted[1].strip()
        elif subject_text.startswith("[") and "]" in subject_text:
            name = subject_text.split("]", 1)[1].strip(" :-")
        else:
            name = subject_text.strip()
    if not name:
        raise ValueError("That report does not name the job.")
    status = _status(values.get("last_result")) if values.get("last_result") else "None"
    if status == "None" and subject_text:
        status = _status(subject_text)
    duration = 0
    raw_duration = values.get("duration", "")
    if raw_duration:
        parts = [part for part in raw_duration.replace(".", ":").split(":") if part.strip().isdigit()]
        if len(parts) == 3:
            hours, minutes, seconds = (int(part) for part in parts)
            duration = hours * 3600 + minutes * 60 + seconds
        elif len(parts) == 2:
            minutes, seconds = (int(part) for part in parts)
            duration = minutes * 60 + seconds
    return [
        {
            "name": name[:200],
            "type": "",
            "status": "",
            "last_result": status,
            "last_run": values.get("start", "")[:40],
            "duration_seconds": duration,
            "next_run": values.get("next_run", "")[:40],
            "schedule": "",
            "raw": json.dumps({"subject": subject_text[:300], "body": text[:4000]}, sort_keys=True),
        }
    ], sorted(set(unknown))


def ingest_report(subject, body, actor="veeam report"):
    """Take one job-report email and keep what it says. The email path for a hospital without the API."""
    jobs, unknown = parse_report(subject, body)
    store(jobs, unknown)
    audit.log(
        actor,
        "veeam.report",
        jobs[0]["name"],
        f"{jobs[0]['last_result']}; unrecognised: {','.join(unknown)[:200] or 'none'}",
    )
    return {"job": jobs[0]["name"], "result": jobs[0]["last_result"], "unknown": unknown}


def check_once():
    """Raise one alert when a job turns failed, and clear it when the job comes back."""
    from . import alerts as alerts_module

    if not current()["enabled"]:
        return None
    settings = alerts_module.current()
    can_mail = bool(settings["enabled"] and os.environ.get("FC_SMTP_PASSWORD", ""))
    raised = 0
    for row in db.q("SELECT name,last_result,last_run,alerted_result FROM veeam_jobs"):
        failed = row["last_result"] == "Failed"
        if failed and row["alerted_result"] != "Failed":
            detail = (
                f"Veeam job '{row['name']}' failed"
                + (f" (last run {str(row['last_run'])[:16]})" if row["last_run"] else "")
                + ". The file-level copies are unaffected; check the job before the next window."
            )
            notified = "console only"
            if can_mail:
                try:
                    alerts_module.deliver(
                        settings,
                        f"[FileGuard] Veeam job failed: {row['name']}",
                        detail + "\n\nThe console holds the job list and its last result.",
                    )
                    notified = "console and email"
                except Exception as exc:  # SMTP, DNS, TLS, auth: keep the alert, record the failure
                    notified = f"email failed: {str(exc)[:120]}"
                    audit.log("veeam", "veeam.alert.failed", row["name"], str(exc)[:200])
            db.q(
                "INSERT INTO security_alerts (ts,kind,device,detail,file_count,event_count,notified) "
                "VALUES (?,?,?,?,0,0,?)",
                (audit.now(), "veeam_job_failed", "VEEAM", detail[:400], notified),
            )
            db.q("UPDATE veeam_jobs SET alerted_result='Failed' WHERE name=?", (row["name"],))
            audit.log("veeam", "veeam.alert", row["name"], "failed job alerted")
            raised += 1
        elif not failed and row["alerted_result"]:
            # Back to a good result: a later failure is news again.
            db.q("UPDATE veeam_jobs SET alerted_result='' WHERE name=?", (row["name"],))
    return raised


def jobs():
    return [
        dict(row)
        for row in db.q(
            "SELECT name,type,status,last_result,last_run,duration_seconds,next_run,polled_at "
            "FROM veeam_jobs ORDER BY CASE last_result WHEN 'Failed' THEN 0 WHEN 'Warning' THEN 1 ELSE 2 END, name"
        )
    ]


def failed():
    return [job for job in jobs() if job["last_result"] == "Failed"]


def summary():
    rows = jobs()
    last = db.q("SELECT MAX(polled_at) AS ts FROM veeam_jobs", one=True)
    return {
        "jobs": len(rows),
        "failed": sum(1 for job in rows if job["last_result"] == "Failed"),
        "warning": sum(1 for job in rows if job["last_result"] == "Warning"),
        "success": sum(1 for job in rows if job["last_result"] == "Success"),
        "last_poll": (last["ts"] if last and last["ts"] else ""),
        "unknown_fields": unknown_fields(),
        "rows": rows,
    }


def unknown_fields():
    row = db.q("SELECT value FROM settings WHERE key_name='veeam_unknown_fields'", one=True)
    return [item for item in str(row["value"] if row else "").split(",") if item]
