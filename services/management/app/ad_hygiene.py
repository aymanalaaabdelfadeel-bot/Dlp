"""What is wrong with the directory side of FileGuard, said plainly.

FileGuard depends on Active Directory in three ways: a group decides who may sign in to the
console, an account is what the response disables, and an owner is what the share scan attributes
files to. Each of those can rot quietly. A mapped group gets deleted, and nobody can sign in. An
account leaves the hospital, and its console row stays active. A share scan names an account the
directory has never heard of, and every report built on it is wrong.

This module turns those three into findings an operator can act on. It reads; it never writes to
the directory. The pure part takes a snapshot, so it is tested without a domain controller.
"""

from datetime import UTC, datetime

SEVERITY = {"high": 0, "medium": 1, "low": 2}


def _sam(name):
    """The account name without its domain, lower case, for comparing two spellings of one person."""
    text = str(name or "").strip()
    if "\\" in text:
        text = text.split("\\")[-1]
    if "@" in text:
        text = text.split("@")[0]
    return text.strip().lower()


def _finding(code, severity, title, detail, items=()):
    return {
        "code": code,
        "severity": severity,
        "title": title,
        "detail": detail,
        "items": [str(item) for item in items][:50],
        "count": len(items),
    }


def findings(snapshot, group_map, console_accounts=(), seen_accounts=()):
    """Everything worth telling an operator, worst first.

    snapshot: {"users": [{"sam", "disabled", "groups"}], "groups": [str]}
    group_map: the console's group-to-role map, {group: role}
    console_accounts: [{"username", "role", "source", "active"}]
    seen_accounts: account names FileGuard has seen in its own data
    """
    users = snapshot.get("users") or []
    directory_groups = {str(name).strip().lower(): str(name) for name in (snapshot.get("groups") or [])}
    by_sam = {}
    for user in users:
        by_sam[_sam(user.get("sam"))] = user
    found = []

    missing = [group for group in group_map if str(group).strip().lower() not in directory_groups]
    if missing:
        found.append(_finding(
            "missing_group", "high",
            "A group the console trusts no longer exists",
            "These groups are mapped to a console role, so the people in them are expected to sign in. "
            "The directory does not have them: either the group was renamed or deleted, or the mapping "
            "names a group that never existed. Until it is fixed, the people who should have that role "
            "cannot get it.",
            missing,
        ))

    empty = []
    for group, role in sorted(group_map.items()):
        key = str(group).strip().lower()
        if key not in directory_groups:
            continue
        members = [
            user for user in users
            if any(key in str(member).lower() for member in (user.get("groups") or []))
        ]
        if not members:
            empty.append(f"{group} ({role})")
    if empty:
        found.append(_finding(
            "empty_group", "low",
            "A role nobody holds",
            "The group is mapped and exists, but no account in the directory is in it. That is fine if it "
            "is a break-glass role, and a problem if someone was supposed to be in it.",
            empty,
        ))

    orphaned = []
    for account in console_accounts:
        if str(account.get("source") or "") != "ad" or not account.get("active", True):
            continue
        user = by_sam.get(_sam(account.get("username")))
        if user is None:
            orphaned.append(f"{account['username']} ({account.get('role')})")
        elif user.get("disabled"):
            orphaned.append(f"{account['username']} ({account.get('role')}, disabled in the directory)")
    if orphaned:
        found.append(_finding(
            "orphaned_console_account", "high",
            "Console access that the directory no longer backs",
            "These console accounts came from the directory and are still active here, but the account is "
            "gone or disabled there. Sign-in through the directory would fail, so this is access that only "
            "exists inside FileGuard. Disable them in the console, or restore the account.",
            orphaned,
        ))

    unknown = sorted({
        name for name in seen_accounts
        if name and _sam(name) not in by_sam and _sam(name) not in ("", "-")
    })
    if unknown:
        found.append(_finding(
            "unknown_account", "medium",
            "Accounts FileGuard sees that the directory does not know",
            "These names appear in FileGuard's own data: share scans, alerts, devices. The directory has no "
            "such account. Either the account was deleted and its files still carry it, or the name is "
            "written differently in one of the two systems, which quietly breaks per-person reporting.",
            unknown,
        ))

    known = {_sam(name) for name in seen_accounts}
    disabled_with_files = [
        str(user.get("sam")) for user in users
        if user.get("disabled") and _sam(user.get("sam")) in known
    ]
    if disabled_with_files:
        found.append(_finding(
            "disabled_account_with_files", "medium",
            "Disabled accounts that still own files",
            "The account is disabled in the directory and FileGuard still attributes files to it. That is "
            "expected for a person who left, and worth a look when those files are still being changed.",
            disabled_with_files,
        ))

    found.sort(key=lambda item: SEVERITY.get(item["severity"], 9))
    return found


def summary(found):
    counts = {"high": 0, "medium": 0, "low": 0}
    for item in found:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1
    return {
        "findings": len(found),
        "high": counts["high"],
        "medium": counts["medium"],
        "low": counts["low"],
        "clean": not found,
        "checked_at": datetime.now(UTC).isoformat(),
    }


def seen_accounts():
    """Account names FileGuard already knows from its own data."""
    from . import db

    names = set()
    for row in db.q("SELECT owner FROM usage_owners WHERE owner <> '' LIMIT 5000"):
        names.add(str(row["owner"]))
    for row in db.q("SELECT win_user FROM devices WHERE win_user IS NOT NULL AND win_user <> '' LIMIT 5000"):
        names.add(str(row["win_user"]))
    return sorted(names)


def console_accounts():
    from . import db

    return [dict(row) for row in db.q("SELECT username, role, source, active FROM admins")]
