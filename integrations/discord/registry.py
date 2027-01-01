"""Discord's registry entry (internal #140, the internal design notes).

A parent approves which Discord servers a child may join; messages,
channels and voice are not controlled. Used on Discord's own website,
whose host OptiGate decrypts only for the devices of the people it is
switched on for (Site; design Q1). Off by default; while it is off, or on
for nobody, nothing on the network differs from an install without this
folder.

Its people are rows of integration_people, switched with
integration_switch.set_enabled() / set_person(), which keep the site's
domain row in step.
"""
from __future__ import annotations

import integration_registry as r

from . import config

INTEGRATION = r.Integration(
    key="discord",
    name="Discord",
    content_type="chat",
    enabled_setting=config.ENABLED_SETTING,
    person_sql="SELECT 1 FROM integration_people WHERE integration = 'discord' AND user_id = ?",
    people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'discord'",
    tile_kind=r.TILE_SITE,
    site_url="https://discord.com/app",
    # A server by its id: opens in Discord only for an admin who is a
    # member of it (owner's choice, 2026-11-27).
    admin_links=(("server", "https://discord.com/channels/{id}"),),
    admin_path="integrations/discord",
    site=r.Site(
        host="discord.com",
        domain_pattern=r"discord\.com",
        domain_note=(
            "Discord's website: decrypted only for the people Discord is switched on for, "
            "so OptiGate can check which servers they join (Integrations > Discord)."
        ),
        denied_hosts=config.OLD_HOSTS,
    ),
)
