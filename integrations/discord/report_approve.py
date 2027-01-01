"""The Report's Approve on a refused Discord join or preview (internal #140 step
B4c; design "Telling the parent, asking"; dashboard/services/report.py's
FOLDER_APPROVERS). The row's series_id is the server's id, from the proxy
check (proxy.py).

Approvals are per person (design Q2): "for this person" approves the
server for the person the row is theirs; "for everyone" for every person
Discord is switched on for. A device has no Discord approval.
Approving never joins for the child: they try the invite again.

On the Kids Dashboard's "Blocked lately" (dashboard/services/kid_home.py),
kid_block() says the server is still refused, until it is approved for the
child or Discord is switched off for them.
"""
from __future__ import annotations

import integration_registry as registry
from services.result import Notice, ServiceError

from og_integrations.discord.admin import KEY, DiscordAdmin
from og_integrations.discord.decision import PREVIEW_NOT_APPROVED, SERVER_NOT_APPROVED, Approvals
from og_integrations.discord.lookup import Server

REASONS = frozenset({SERVER_NOT_APPROVED, PREVIEW_NOT_APPROVED})


def approve(conn, row, scope: str) -> Notice:
    server_id = row["series_id"]
    if not Server.is_id(server_id):
        raise ServiceError("discord.report.no_server",
                           "This refusal doesn't name a Discord server; there's nothing to approve.")

    if scope == "user":
        return DiscordAdmin(conn).approve_server(server_id, {row["user_id"]})
    if scope == "global":
        people = set(registry.people_switched_on(conn, KEY))
        if not people:
            raise ServiceError("discord.report.nobody_on", "Discord isn't switched on for anyone.")
        return DiscordAdmin(conn).approve_server(server_id, people)
    raise ServiceError("discord.report.needs_person",
                       "Discord servers are approved for a person, not a device.")


def kid_block(conn, row, user_id: int | None) -> dict | None:
    """The cause a refused server still shows on the Kids Dashboard, or
    None once nothing refuses it. `name` is empty for a server Discord
    hasn't named; `detail` says whether it was a join or a preview (opened
    from Discover), which the folder's text words."""
    if not registry.enabled_for_user(conn, KEY, user_id):
        return None
    if Approvals(conn).approved(user_id, row["series_id"]):
        return None
    detail = "preview" if row["reason"] == PREVIEW_NOT_APPROVED else "join"
    return {"kind": "integration", "integration": KEY, "name": row["series_name"] or "", "detail": detail}
