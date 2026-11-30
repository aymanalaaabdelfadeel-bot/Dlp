"""The GAHAR evidence pack: the entry point the console and the other sheets call.

The drawing lives in :mod:`gahar_doc`, which sets the pack as an Arabic-first document and prints it
with WeasyPrint. This module keeps the two names the rest of the code uses - ``build`` and
``render`` - so callers did not have to change when the renderer did.
"""

from datetime import datetime, timezone


def build(data):
    """Return the pack as PDF bytes."""
    from . import gahar_doc

    return gahar_doc.build(data)


def render(actor, days=None):
    """Return (bytes, filename, data). Rendering is itself an audited act."""
    from . import audit, gahar

    data = gahar.evidence(days)
    body = build(data)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    audit.log(
        actor,
        "gahar.pack.export",
        f"GAHAR evidence pack {data['since'][:10]}..{stamp}, "
        f"{len(data['sections'])} standards, {data['days']} days, {len(body)} bytes",
    )
    return body, f"gahar-evidence-{stamp}.pdf", data
