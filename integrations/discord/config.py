"""Discord's settings and fixed numbers (internal #140, design "Data model" and
"Naming the server").

A fresh install stores none of the settings until a parent changes
something. The Client ID, its secret and the bot token are pasted on the
Discord admin page and nowhere else; the secret and the bot token are
stored encrypted (common/stored_secrets.py, listed in backup.py) and are
never read with db.get_setting().
"""
from __future__ import annotations

from datetime import timedelta

ENABLED_SETTING = "discord_enabled"
CLIENT_ID_SETTING = "dc_client_id"
CLIENT_SECRET_SETTING = "dc_client_secret"
# The integration's own bot, used only to name a server known by its id
# (Discord's guild preview; design Q4, check V3).
BOT_TOKEN_SETTING = "dc_bot_token"

API_BASE = "https://discord.com/api/v10"
# A lookup slower than this fails, and the join it was for is refused
# (design Q3).
LOOKUP_TIMEOUT_SECONDS = 3.0
# An invite's server is remembered until the invite expires, never longer
# than this; a code Discord doesn't know, for UNKNOWN_KEEP.
INVITE_KEEP = timedelta(days=1)
UNKNOWN_KEEP = timedelta(minutes=10)
# The box's own cap on invite lookups: Discord sends no rate-limit headers
# for them (capture D8).
LOOKUP_CAP = 30
LOOKUP_CAP_WINDOW = timedelta(minutes=10)

# A child's connected account (design "Servers already joined (O3)"):
# the scopes asked for, how long a connect may take, and how often the
# server list is read again.
# Discord's old address: its pages only lead to discord.com, but it still
# takes the same requests, where the join check wouldn't see them (internal #823).
OLD_HOSTS = ("discordapp.com", "www.discordapp.com", "ptb.discordapp.com", "canary.discordapp.com")

OAUTH_AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
OAUTH_SCOPES = ("identify", "guilds")
CONNECT_KEEP = timedelta(minutes=10)
# Connects a device may have on their way at once.
CONNECTS_PER_DEVICE = 5
CHECK_EVERY = timedelta(days=1)
# The name refresh tokens are encrypted under (stored_secrets.protect).
REFRESH_TOKEN_SECRET = "dc_refresh_token"
