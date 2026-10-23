"""When an Always Allow change reaches AdGuard (the internal planning notes §2a)."""
from __future__ import annotations

from services import health
from services.result import Notice


def apply_note(conn) -> Notice:
    """(Was dashboard._adguard_apply_note.) Only controller/adguard_sync.py
    writes AdGuard's rules -- deliberately the single writer, so an admin
    click and the periodic sync never race -- and only while the
    interception profile runs. Says which of the two applies, using the
    Health page's own liveness check, instead of always promising "soon".
    The text keeps its leading space: the legacy flash appends it."""
    if health.interception_controller_is_up(conn):
        return Notice("adguard.apply.soon", " Usually takes effect within about a minute.")
    return Notice(
        "adguard.apply.not_running",
        " Won't take effect until interception is started (docker compose --profile interception up -d).",
        level="warning",
    )
