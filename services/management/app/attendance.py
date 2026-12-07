"""Attendance, read from the fingerprint system's own export.

After-hours watching needs to know when each person is actually at work. A hospital-wide 08:00-19:00
is a guess: the night nurse, the radiologist on an evening clinic and the porter on a split shift all
work outside it and all look suspicious because of it.

The FingerTec terminals already know the truth. Their software (TCMS V3, or Ingress) writes an
attendance export on a schedule; this module reads that folder, stores the punches, and turns them
into one working window per person per day. No database credentials, no SDK, no polling of the
terminal itself - one folder the hospital already writes.

Two things it deliberately does not do: it never writes to the attendance system, and it never
guesses who a clocking ID belongs to. An unmapped ID is kept and counted, and it waits in a list
for a person to name it.
"""

import csv
import fnmatch
import hashlib
import io
import os
import re
from datetime import datetime, timedelta, timezone

from . import audit, db, refusals

DEFAULT_PATTERN = "*.csv,*.txt"
MAX_FILES = 200
MAX_ROWS_PER_FILE = 200000
CLOCK_KEYS = ("user id", "userid", "employee id", "emp id", "emp code", "id", "no", "pin", "staff id")
DATE_KEYS = ("date", "punch date", "att date")
TIME_KEYS = ("time", "punch time", "att time", "clock time")
DATETIME_KEYS = ("datetime", "date time", "punch datetime", "timestamp", "log time")
DIRECTION_KEYS = ("in/out", "in out", "direction", "state", "type", "mode")
NAME_KEYS = ("name", "employee name", "user name")


def _row():
    row = db.q("SELECT * FROM attendance_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO attendance_settings (id,enabled,folder,pattern,keep_days,last_import_at,"
            "last_result,updated_at,updated_by) VALUES (1,0,'',?,90,'','','','')",
            (DEFAULT_PATTERN,),
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM attendance_settings WHERE id=1", one=True)


def current():
    row = _row()
    return {
        "enabled": bool(row["enabled"]),
        "folder": row["folder"] or "",
        "pattern": row["pattern"] or DEFAULT_PATTERN,
        "keep_days": int(row["keep_days"]),
        "last_import_at": row["last_import_at"],
        "last_result": row["last_result"],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
    }


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the attendance settings as a JSON object.")
    enabled = payload.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    folder = str(payload.get("folder") or "").strip()
    if enabled and not folder:
        raise ValueError("Name the folder the attendance export is written to before switching this on.")
    if folder and not re.match(r"^(\\\\[^\\]+\\|[A-Za-z]:\\)", folder):
        raise ValueError("The folder must be a full path, like \\\\SRV01\\Attendance or D:\\Exports.")
    pattern = str(payload.get("pattern") or DEFAULT_PATTERN).strip() or DEFAULT_PATTERN
    if len(pattern) > 200:
        raise ValueError("Keep the file pattern short.")
    try:
        keep = int(payload.get("keep_days", 90))
    except (TypeError, ValueError):
        raise ValueError("The keep-days value must be a whole number.") from None
    if not 7 <= keep <= 3650:
        raise ValueError("Keep attendance between 7 and 3650 days.")
    return {"enabled": 1 if enabled else 0, "folder": folder, "pattern": pattern, "keep_days": keep}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE attendance_settings SET enabled=?,folder=?,pattern=?,keep_days=?,updated_at=?,"
            "updated_by=? WHERE id=1",
            (values["enabled"], values["folder"], values["pattern"], values["keep_days"], audit.now(), actor),
        )
        audit.log(
            actor, "attendance.settings.save", "attendance feed",
            ("on" if values["enabled"] else "off") + f", {values['folder'] or 'no folder'} ({values['pattern']})",
        )
    return current()


def _norm(value):
    return re.sub(r"[^a-z0-9/ ]+", "", str(value or "").strip().lower())


def _pick(header, keys):
    normalised = {_norm(name): index for index, name in enumerate(header)}
    for key in keys:
        if key in normalised:
            return normalised[key]
    return None


def _when(text):
    text = str(text or "").strip()
    for shape in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M",
                  "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M",
                  "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %I:%M:%S %p", "%Y-%m-%d %I:%M:%S %p"):
        try:
            return datetime.strptime(text, shape).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _direction(text):
    value = str(text or "").strip().lower()
    if value in ("i", "in", "0", "check in", "checkin", "entry"):
        return "in"
    if value in ("o", "out", "1", "check out", "checkout", "exit"):
        return "out"
    return ""


def parse(text):
    """Read one export file. Tolerant on purpose: headers by name, or the two-column terminal dump."""
    punches = []
    if not text or not text.strip():
        return punches
    sample = text[:4096]
    delimiter = "\t" if "\t" in sample.split("\n")[0] else ("," if "," in sample.split("\n")[0] else None)
    if delimiter:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    else:
        rows = [line.split() for line in text.splitlines() if line.strip()]
    if not rows:
        return punches
    header = rows[0]
    clock_index = _pick(header, CLOCK_KEYS)
    if clock_index is not None:
        date_index = _pick(header, DATE_KEYS)
        time_index = _pick(header, TIME_KEYS)
        stamp_index = _pick(header, DATETIME_KEYS)
        direction_index = _pick(header, DIRECTION_KEYS)
        for row in rows[1:MAX_ROWS_PER_FILE]:
            if not row or len(row) <= clock_index:
                continue
            clock = str(row[clock_index]).strip()
            if not clock:
                continue
            when = None
            if stamp_index is not None and len(row) > stamp_index:
                when = _when(row[stamp_index])
            if when is None and date_index is not None and time_index is not None:
                if len(row) > max(date_index, time_index):
                    when = _when(f"{row[date_index]} {row[time_index]}")
            if when is None:
                continue
            punches.append({
                "clock_id": clock[:64],
                "punched_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "direction": _direction(row[direction_index]) if direction_index is not None and len(row) > direction_index else "",
            })
        return punches

    # The terminal's own dump: "1234\t2026-11-30 07:58:12" or "1234 2026-11-30 07:58:12 0 1".
    for row in rows[:MAX_ROWS_PER_FILE]:
        if len(row) < 2:
            continue
        clock = str(row[0]).strip()
        if not clock or not re.match(r"^[A-Za-z0-9._-]{1,64}$", clock):
            continue
        when = _when(row[1]) or (_when(" ".join(row[1:3])) if len(row) > 2 else None)
        if when is None:
            continue
        punches.append({
            "clock_id": clock[:64],
            "punched_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "direction": _direction(row[3]) if len(row) > 3 else "",
        })
    return punches


def _key(punch):
    return hashlib.sha256(
        f"{punch['clock_id']}|{punch['punched_at']}|{punch['direction']}".encode()
    ).hexdigest()


def _files(folder, pattern):
    names = []
    for part in re.split(r"[,;\s]+", pattern or DEFAULT_PATTERN):
        part = part.strip()
        if not part:
            continue
        if "*" in part or "?" in part:
            names.extend(sorted(name for name in os.listdir(folder) if _match(name, part)))
        elif os.path.isfile(os.path.join(folder, part)):
            names.append(part)
    seen, unique = set(), []
    for name in names:
        if name not in seen:
            seen.add(name)
            unique.append(name)
    return unique[:MAX_FILES]


def _match(name, pattern):
    return fnmatch.fnmatch(name.lower(), pattern.lower())


def import_folder(folder=None, pattern=None, now=None):
    """Read every new export in the folder. Unchanged files are skipped, so a rerun costs nothing."""
    settings = current()
    folder = folder or settings["folder"]
    if not folder:
        raise ValueError("Name the folder the attendance export is written to first.")
    if not os.path.isdir(folder):
        raise refusals.Refusal(
            "attendance.folder_unreachable",
            f"The folder {folder} is not reachable from the management server.",
            folder=folder,
        )
    pattern = pattern or settings["pattern"]
    seen = 0
    stored = 0
    files = 0
    for name in _files(folder, pattern):
        path = os.path.join(folder, name)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        mark = f"{name}|{int(stat.st_size)}|{int(stat.st_mtime)}"
        done = db.q("SELECT 1 FROM attendance_files WHERE mark=?", (mark,), one=True)
        if done:
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        punches = parse(text)
        files += 1
        for punch in punches:
            seen += 1
            try:
                db.q(
                    "INSERT INTO attendance_punches (event_key,clock_id,punched_at,direction,source_file,"
                    "imported_at) VALUES (?,?,?,?,?,?)",
                    (_key(punch), punch["clock_id"], punch["punched_at"], punch["direction"], name,
                     audit.now()),
                )
            except db.IntegrityError:
                continue
            stored += 1
        db.q(
            "INSERT INTO attendance_files (mark,file_name,imported_at,punches) VALUES (?,?,?,?)",
            (mark, name, audit.now(), len(punches)),
        )
    result = f"{stored} new punch(es) from {files} file(s)" if files else "no new files"
    with db.transaction():
        db.q("UPDATE attendance_settings SET last_import_at=?,last_result=? WHERE id=1", (audit.now(), result))
        audit.log("attendance", "attendance.import", folder, result)
    return {"files": files, "punches": stored, "result": result}


def mapping():
    rows = db.q("SELECT clock_id,account,updated_at,updated_by FROM attendance_map ORDER BY clock_id")
    return [dict(row) for row in rows]


def map_clock(clock_id, account, actor):
    clock_id = str(clock_id or "").strip()
    account = str(account or "").strip()
    if not clock_id:
        raise ValueError("Name the clocking ID.")
    if not account:
        raise ValueError("Name the Windows account this clocking ID belongs to.")
    with db.transaction():
        db.q("DELETE FROM attendance_map WHERE clock_id=?", (clock_id,))
        db.q(
            "INSERT INTO attendance_map (clock_id,account,updated_at,updated_by) VALUES (?,?,?,?)",
            (clock_id[:64], account[:160], audit.now(), actor),
        )
        db.q("UPDATE attendance_punches SET account=? WHERE clock_id=?", (account[:160], clock_id[:64]))
        audit.log(actor, "attendance.map", clock_id, f"-> {account}")
    return {"clock_id": clock_id, "account": account}


def unmapped(limit=50):
    rows = db.q(
        "SELECT clock_id,COUNT(*) AS punches,MAX(punched_at) AS last FROM attendance_punches "
        "WHERE account='' GROUP BY clock_id ORDER BY last DESC LIMIT ?",
        (min(int(limit), 200),),
    )
    return [dict(row) for row in rows]


def windows(account, day, grace_minutes=0, band_hours=0):
    """First in and last out for one person on one day. Empty when nothing was clocked.

    `band_hours` widens the day by that many hours on both sides, which is what a night shift needs:
    someone who clocks in at 19:00 and out at 07:00 has one shift, not two half days. One punch on
    its own is not a window, so it is reported as no window rather than a zero-length day.
    """
    account = str(account or "").strip()
    day = str(day or "").strip()[:10]
    if not account or not day:
        return {"account": account, "day": day, "in": "", "out": "", "punches": 0}
    if band_hours:
        rows = db.q(
            "SELECT punched_at,direction FROM attendance_punches WHERE account=? AND punched_at>=? "
            "AND punched_at<=? ORDER BY punched_at",
            (account, _shift(f"{day}T00:00:00Z", -int(band_hours) * 60),
             _shift(f"{day}T23:59:59Z", int(band_hours) * 60)),
        )
    else:
        rows = db.q(
            "SELECT punched_at,direction FROM attendance_punches WHERE account=? AND punched_at LIKE ? "
            "ORDER BY punched_at",
            (account, f"{day}%"),
        )
    if len(rows) < 2:
        return {"account": account, "day": day, "in": "", "out": "", "punches": len(rows)}
    first = rows[0]["punched_at"]
    last = rows[-1]["punched_at"]
    if grace_minutes:
        first = _shift(first, -int(grace_minutes))
        last = _shift(last, int(grace_minutes))
    return {"account": account, "day": day, "in": first, "out": last, "punches": len(rows)}


def _shift(stamp, minutes):
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return stamp
    return (moment + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def import_once():
    """Called from the management worker loop: imports when the feed is on and the folder is set."""
    settings = current()
    if not settings["enabled"] or not settings["folder"]:
        return {"skipped": "the attendance feed is off"}
    try:
        return import_folder()
    except ValueError as exc:
        audit.log("attendance", "attendance.import_failed", settings["folder"], str(exc)[:200])
        return {"skipped": str(exc)}
