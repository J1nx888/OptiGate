"""Whether a managed phone is protected, from its last report (internal #214
Phase 2, the internal design notes, "Heartbeat"). Shared by the
controller, which alerts the parents, and the dashboard, which shows it."""
from __future__ import annotations

import json

ON = "on"
OFF = "off"
# A parent's emergency bypass: lockdown is off on purpose.
BYPASSED = "bypassed"


def protection(heartbeat: str | None) -> str | None:
    """On only with always-on and lockdown both on. None: the phone never
    reported. A report that can't be read counts as off rather than
    stopping the caller."""
    if not heartbeat:
        return None

    try:
        report = json.loads(heartbeat)
    except ValueError:
        return OFF

    if not isinstance(report, dict):
        return OFF
    if report.get("bypass_since_ms") is not None:
        return BYPASSED

    return ON if report.get("always_on") and report.get("lockdown") else OFF
