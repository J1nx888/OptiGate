"""Discord's access_log reasons for the Report page
(dashboard/services/report.py merges them; the SPA's wording is in
spa/src/integrations/discord/text.json under "report"). Constants only.

Written by proxy.py (decision.py). A refused join or preview of a known
server is approved from the Report (report_approve.py); the rest name
nothing to approve.
"""

REASON_LABELS = {
    "dc_server_approved": "this Discord server is approved for this person",
    "dc_server_not_approved": "this Discord server isn't approved for this person",
    "dc_preview_not_approved": "a preview of a Discord server that isn't approved for this person",
    "dc_invite_unknown": "a Discord invite that Discord doesn't know, or that isn't for a server",
    "dc_lookup_failed": "OptiGate couldn't check which Discord server this invite is for",
    "dc_unknown_join_route": "a Discord request that could join a server in a way OptiGate doesn't know -- "
                             "never allowed",
    "dc_app_can_join": "an app asked to be able to add this person to Discord servers -- never allowed",
}

UNAPPROVABLE_REASONS = {
    "dc_invite_unknown": "Discord doesn't know this invite: it may have expired. There's nothing to approve.",
    "dc_lookup_failed": "OptiGate couldn't check the invite at the time; try again. There's nothing to approve.",
    "dc_app_can_join": "An app with this permission could join servers without being checked; there's nothing to "
                       "approve.",
    "dc_unknown_join_route": "Discord may have changed how servers are joined; there's nothing to approve.",
}
