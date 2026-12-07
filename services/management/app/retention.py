"""How long a recovery copy is kept: forever for records, a long period only elsewhere.

EHA-IMT-07 keeps the electronic medical record and never disposes of it, while a share that holds no
patient record may be kept for a defined period. So the console's default is forever, a period is
something a person switches on deliberately, and a period below the record floor is refused while a
declared record path is protected.

The console owns the policy and refuses the values that would lose a record. Delivering it to the
worker on its heartbeat, and the expiry the worker runs from it, is the next step and needs the
Windows lab to verify; until then this module states the policy in force and nothing more.
"""

from . import audit, db, refusals

FOREVER, DAYS = "forever", "days"
MODES = (FOREVER, DAYS)
MIN_DAYS, MAX_DAYS = 365, 36500
RECORD_FLOOR_DAYS = 3650  # ten years: the shortest period a record folder may be given
MAX_RECORD_PATHS = 20


def _row():
    row = db.q("SELECT * FROM retention_settings WHERE id=1", one=True)
    if row:
        return row
    try:
        db.q(
            "INSERT INTO retention_settings (id,mode,days,record_paths,updated_at,updated_by) "
            "VALUES (1,'forever',0,'','','')"
        )
    except db.IntegrityError:
        pass
    return db.q("SELECT * FROM retention_settings WHERE id=1", one=True)


def _paths(value):
    """A path list from a textarea or a JSON list, one prefix per line, backslashes normalised."""
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, (list, tuple)):
        raise ValueError("Send the record paths as a list of folders.")
    cleaned = []
    for raw in value:
        path = str(raw or "").strip().replace("/", "\\")
        if not path:
            continue
        if len(path) > 400:
            raise ValueError("A record path must be shorter than 400 characters.")
        if len(path) < 3 or path[1] != ":":
            raise refusals.Refusal(
                "retention.path_not_absolute",
                f"'{path}' is not an absolute folder such as D:\\Shares\\Medical Records.",
                path=path,
            )
        cleaned.append(path.rstrip("\\") or path)
    if len(cleaned) > MAX_RECORD_PATHS:
        raise refusals.Refusal(
            "retention.too_many_paths",
            f"Keep the record paths to {MAX_RECORD_PATHS} folders or fewer.",
            limit=MAX_RECORD_PATHS,
        )
    return sorted(set(cleaned))


def protected_paths():
    """Every folder the workers are told to protect: what a retention period would apply to."""
    paths = set()
    for row in db.q("SELECT path FROM folders"):
        if row["path"]:
            paths.add(str(row["path"]).replace("/", "\\").rstrip("\\"))
    for row in db.q("SELECT protected_root FROM recovery_agents"):
        if row["protected_root"]:
            paths.add(str(row["protected_root"]).replace("/", "\\").rstrip("\\"))
    return sorted(paths)


def _under(path, prefix):
    path = path.rstrip("\\").lower()
    prefix = prefix.rstrip("\\").lower()
    return path == prefix or path.startswith(prefix + "\\")


def current():
    row = _row()
    record_paths = [line for line in str(row["record_paths"] or "").splitlines() if line.strip()]
    protected = protected_paths()
    return {
        "mode": row["mode"],
        "days": int(row["days"]),
        "record_paths": record_paths,
        "protected_paths": protected,
        "record_folders_protected": [
            path for path in protected if any(_under(path, record) for record in record_paths)
        ],
        "updated_at": row["updated_at"],
        "updated_by": row["updated_by"],
        "min_days": MIN_DAYS,
        "max_days": MAX_DAYS,
        "record_floor_days": RECORD_FLOOR_DAYS,
    }


def normalize(payload, protected=None):
    if not isinstance(payload, dict):
        raise ValueError("Send the retention policy as a JSON object.")
    mode = str(payload.get("mode", FOREVER)).strip().lower()
    if mode not in MODES:
        raise ValueError("Choose either keep forever or a number of days.")
    record_paths = _paths(payload.get("record_paths", []))
    days = 0
    if mode == DAYS:
        try:
            days = int(payload.get("days", 0))
        except (TypeError, ValueError):
            raise ValueError("The retention period must be a whole number of days.") from None
        if not MIN_DAYS <= days <= MAX_DAYS:
            raise refusals.Refusal(
            "retention.period_out_of_range", f"The period must be {MIN_DAYS}-{MAX_DAYS} days.",
            low=MIN_DAYS, high=MAX_DAYS,
        )
        protected = protected_paths() if protected is None else protected
        if days < RECORD_FLOOR_DAYS:
            holding = [path for path in protected if any(_under(path, record) for record in record_paths)]
            if holding:
                raise ValueError(
                    "These folders hold medical records and cannot be given a period shorter than "
                    f"{RECORD_FLOOR_DAYS} days: " + ", ".join(holding) + "."
                )
    return {"mode": mode, "days": days, "record_paths": "\n".join(record_paths)}


def save(payload, actor):
    values = normalize(payload)
    _row()
    with db.transaction():
        db.q(
            "UPDATE retention_settings SET mode=?,days=?,record_paths=?,updated_at=?,updated_by=? "
            "WHERE id=1",
            (values["mode"], values["days"], values["record_paths"], audit.now(), actor),
        )
        audit.log(
            actor,
            "retention.settings.save",
            values["mode"],
            "keep forever"
            if values["mode"] == FOREVER
            else f"{values['days']} days; {len(values['record_paths'].splitlines())} record path(s)",
        )
    return current()


def for_agent():
    """What a worker receives on its heartbeat. Forever is spelled out, never left to a default."""
    row = _row()
    return {"mode": row["mode"], "days": int(row["days"])}


def statement():
    """One sentence for the evidence pack: the policy, where the copies are, and how they leave."""
    row = _row()
    from . import offsite

    where = "Recovery copies stay in the worker's own repository on the file server; the console keeps only their metadata."
    if row["mode"] == FOREVER:
        policy = "The retention policy in force keeps every recovery copy without a disposal date."
    else:
        policy = (
            "The retention policy in force keeps copies on shares that hold no patient record for "
            f"{int(row['days']):,} days."
        )
    try:
        copy = offsite.current()
    except Exception:
        copy = {"enabled": False}
    if copy.get("enabled"):
        leaving = (
            "The off-site copy is encrypted on the file server before it leaves, with the key kept "
            "on that server and never sent to the console."
        )
    else:
        leaving = "No off-site copy is switched on, so every copy stays on the file server."
    return " ".join((policy, where, leaving))
