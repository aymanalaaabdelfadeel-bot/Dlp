"""Per-user file-share usage: what the recovery worker reports, and how the console reads it.

The worker walks the protected root on its own schedule, totals files and bytes per NTFS owner, and
posts one summary per scan. Walking a 25 TB share is expensive, so it happens on the worker's clock,
never on the watcher's, and only the per-owner totals travel: a scan of a million files posts a few
hundred rows, not a million.

Owners are whatever NTFS reports: `NILEHOPE\\ahmed`, `BUILTIN\\Administrators`, `S-1-5-21-...` when the
account no longer resolves. The console shows them as they came, because guessing a display name would
be inventing data.
"""

from flask import jsonify

from . import audit, db, refusals

MAX_OWNERS = 5000
MAX_SCANS_KEPT = 20  # scans kept per device; older ones are pruned as new ones arrive


def ingest(device, payload):
    """One scan result from a worker. Totals only, validated, then stored as a new scan."""
    scan = payload.get("scan")
    owners = payload.get("owners")
    if not isinstance(scan, dict) or not isinstance(owners, list):
        return jsonify(error="Expected {scan: {...}, owners: [...]}."), 400
    root = scan.get("root")
    if not isinstance(root, str) or not 1 < len(root) <= 400 or any(ord(c) < 32 for c in root):
        return jsonify(error="Invalid share root."), 400
    started = str(scan.get("startedAt", ""))[:40]
    finished = str(scan.get("finishedAt", ""))[:40]
    if not started or not finished:
        return jsonify(error="A scan needs startedAt and finishedAt."), 400
    errors = str(scan.get("errors", ""))[:500]
    if len(owners) > MAX_OWNERS:
        return jsonify(
            **refusals.refused("usage.too_many_owners", f"At most {MAX_OWNERS} owners per scan.", limit=MAX_OWNERS)
        ), 400
    cleaned = []
    for row in owners:
        if not isinstance(row, dict):
            return jsonify(error="Each owner row must be an object."), 400
        owner = str(row.get("owner", "")).strip()[:160]
        if not owner:
            continue
        try:
            files = int(row.get("files", 0))
            size = int(row.get("bytes", 0))
        except (TypeError, ValueError):
            return jsonify(
                **refusals.refused(
                    "usage.counts_not_whole", f"Counts for '{owner}' must be whole numbers.", owner=owner
                )
            ), 400
        if files < 0 or size < 0:
            return jsonify(
                **refusals.refused(
                    "usage.counts_negative", f"Counts for '{owner}' cannot be negative.", owner=owner
                )
            ), 400
        cleaned.append((owner, files, size))
    with db.transaction():
        scan_id = db.q(
            "INSERT INTO usage_scans (device_id,root,started_at,finished_at,errors,owner_count,"
            "file_count,byte_count) VALUES (?,?,?,?,?,?,?,?) RETURNING id",
            (
                device["id"], root, started, finished, errors, len(cleaned),
                sum(row[1] for row in cleaned), sum(row[2] for row in cleaned),
            ),
            one=True,
        )["id"]
        for owner, files, size in cleaned:
            db.q(
                "INSERT INTO usage_owners (scan_id,owner,files,bytes) VALUES (?,?,?,?)",
                (scan_id, owner, files, size),
            )
        keep = [
            row["id"]
            for row in db.q(
                "SELECT id FROM usage_scans WHERE device_id=? ORDER BY id DESC LIMIT ?",
                (device["id"], MAX_SCANS_KEPT),
            )
        ]
        if keep:
            marks = ",".join("?" for _ in keep)
            db.q(f"DELETE FROM usage_owners WHERE scan_id NOT IN ({marks})", tuple(keep))
            db.q(f"DELETE FROM usage_scans WHERE id NOT IN ({marks})", tuple(keep))
        audit.log(device["hostname"], "usage.scan", root, f"{len(cleaned)} owners")
    return jsonify(stored=len(cleaned), scan_id=scan_id)


def latest(device_id=None):
    """The newest completed scan per device, as one list."""
    where, params = ("WHERE device_id=?", (device_id,)) if device_id else ("", ())
    scans = db.q(
        f"SELECT s.*,d.hostname AS device FROM usage_scans s JOIN devices d ON d.id=s.device_id "
        f"{where} AND s.id IN (SELECT MAX(id) FROM usage_scans GROUP BY device_id) "
        f"ORDER BY s.finished_at DESC",
        params,
    )
    return [dict(row) for row in scans]


def owners(scan_id, limit=200):
    return [
        dict(row)
        for row in db.q(
            "SELECT owner,files,bytes FROM usage_owners WHERE scan_id=? ORDER BY bytes DESC LIMIT ?",
            (scan_id, limit),
        )
    ]


def summary(top=20, device_id=None):
    """Totals per owner across the newest scan of each device: what the console page and the weekly
    report both need."""
    totals = {}
    for scan in latest(device_id):
        for row in owners(scan["id"], MAX_OWNERS):
            entry = totals.setdefault(row["owner"], {"owner": row["owner"], "files": 0, "bytes": 0, "machines": 0})
            entry["files"] += int(row["files"])
            entry["bytes"] += int(row["bytes"])
            entry["machines"] += 1
    ranked = sorted(totals.values(), key=lambda row: row["bytes"], reverse=True)
    return {
        "top": ranked[:top],
        "owners": len(ranked),
        "files": sum(row["files"] for row in ranked),
        "bytes": sum(row["bytes"] for row in ranked),
        "scans": latest(device_id),
    }


def delete_series(start, end, top=8):
    """The two pictures a manager reads first: deletes per day, and who did the most of them."""
    daily = [
        dict(row)
        for row in db.q(
            "SELECT substr(ts,1,10) AS day, COUNT(DISTINCT file) AS files FROM file_events "
            "WHERE ts>=? AND ts<? AND result IN ('allowed','observed') AND action LIKE '%Delete%' "
            "GROUP BY 1 ORDER BY 1",
            (start, end),
        )
    ]
    accounts = delete_attempts(start, end, top)
    return {
        "daily": [{"label": row["day"], "value": int(row["files"] or 0)} for row in daily],
        "accounts": [
            {"label": row["owner"] or "unknown", "value": int(row["files"] or 0)} for row in accounts
        ],
    }


def delete_attempts(start, end, top=20):
    """The busiest accounts by delete activity in a window: who, how many files, where."""
    return [
        dict(row)
        for row in db.q(
            "SELECT win_user AS owner, COUNT(DISTINCT file) AS files, COUNT(*) AS events, "
            "MAX(device) AS device, MAX(ts) AS last_seen FROM file_events "
            "WHERE ts>=? AND ts<? AND result IN ('allowed','observed') AND action LIKE '%Delete%' "
            "GROUP BY win_user ORDER BY files DESC LIMIT ?",
            (start, end, top),
        )
    ]
