"""Twitch's registry entry (internal #152, the internal design notes).

A parent approves Twitch channels; a child watches their live streams
only on the Watch page, through Twitch's embedded player. Off by
default; while it is off, or on for nobody, nothing on the network
differs from an install without this folder.

Its people are rows of integration_people, switched with
integration_switch.set_enabled() / set_person(), which keep the player
host's domain row in step (sync_embed_domain()).
"""
from __future__ import annotations

import integration_registry as r

from . import config

INTEGRATION = r.Integration(
    key="twitch",
    name="Twitch",
    content_type="live",
    enabled_setting=config.ENABLED_SETTING,
    person_sql="SELECT 1 FROM integration_people WHERE integration = 'twitch' AND user_id = ?",
    people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'twitch'",
    tile_kind=r.TILE_WATCH_PAGE,
    site_url=None,
    admin_path="integrations/twitch",
    # Channel pictures (capture C4).
    image_hosts=("static-cdn.jtvnw.net",),
    embed=r.Embed(
        host="player.twitch.tv",
        domain_pattern=r"player\.twitch\.tv",
        domain_note=(
            "Twitch's embedded player: the only Twitch host OptiGate decrypts, so the "
            "Watch page can check each stream (Integrations > Twitch)."
        ),
        # The site, the all-in-one embed (which carries chat), clips, and
        # chat's two documented connection hosts (WebSocket and IRC)
        # (design "Network rules"); the player plays without any of them
        # (capture C5). Not denied: hermes (live notifications; denied, the
        # player retries it every two seconds), pubsub-edge and eventsub,
        # which aren't chat. Video, playlists and pictures are never named.
        site_hosts=("twitch.tv", "www.twitch.tv", "m.twitch.tv", "embed.twitch.tv", "clips.twitch.tv",
                    "irc-ws.chat.twitch.tv", "irc.chat.twitch.tv"),
        blocking_hosts=("www.twitch.tv", "player.twitch.tv"),
        # Social Media and Entertainment carry these too; a parent can
        # untick them on Integrations > Twitch (design "Categories that
        # block it"). The player's hosts are capture C4's: the player, its
        # API and scripts, playlists and video, pictures, and its CDN.
        owned_domains=("twitch.tv", "ttvnw.net", "jtvnw.net", "twitchcdn.net"),
        playback_hosts=("player.twitch.tv", "gql.twitch.tv", "assets.twitch.tv", "ttvnw.net", "jtvnw.net",
                        "twitchcdn.net"),
        category_skips_setting="tw_category_skips",
    ),
)
