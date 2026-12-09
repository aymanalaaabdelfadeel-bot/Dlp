"""Allow-lists for what the device API accepts.

A field the console does not know is a field it cannot store, log, or protect. Rather than dropping
it silently, the console refuses the request with a 400 and names the fields: an agent that sends a
patient name in a field nobody defined gets told so at once, instead of the console quietly
discarding it and nobody noticing that the data ever left the device.

Each set is the exact shape the shipped agents send (``agents/windows-monitor`` for file events,
``agents/windows-recovery`` for recovery events), so a new agent field has to be added here on
purpose, with the code that handles it.
"""

FILE_EVENT = frozenset(
    {
        "event_id",
        "source_event_id",
        "record_id",
        "logon_id",
        "handle_id",
        "access_mask",
        "share_name",
        "ts",
        "win_user",
        "ip",
        "action",
        "file",
        "process",
        "result",
    }
)

RECOVERY_EVENT = frozenset(
    {
        "eventId",
        "ts",
        "kind",
        "relativePath",
        "versionId",
        "sha256",
        "bytes",
        "message",
        "grantId",
        "entropy",
    }
)

SIGNAL = frozenset({"kind", "file", "account", "detail", "confidence"})
PROBE = frozenset({"folder", "result"})
COMMAND_RESULT = frozenset({"command_id", "output", "success"})
RESTORE_RESULT = frozenset({"request_id", "status", "message"})
PROBE_RESULT = frozenset({"probe_id", "status", "output"})


def strict(payload, allowed, label):
    """Return the payload, or raise ValueError naming every field the console does not accept."""
    if not isinstance(payload, dict):
        raise ValueError(f"The {label} must be a JSON object.")
    unexpected = [key for key in payload if key not in allowed]
    if unexpected:
        shown = ", ".join(str(key)[:40] for key in sorted(unexpected)[:5])
        raise ValueError(f"The {label} carries fields this console does not accept: {shown}.")
    return payload


def strict_all(items, allowed, label):
    for item in items:
        strict(item, allowed, label)
    return items
