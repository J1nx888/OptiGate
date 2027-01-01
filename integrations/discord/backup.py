"""What a backup carries of Discord (common/backup.py's FolderBackup).

What a parent decided: the named servers, approvals and the settings
(kids' asks are the Report's, on access_log rows). Not what a lookup or a
daily read rebuilds, and never a child's account token (design "Data
model").
Constants only: common/stored_secrets.py reads this file.
"""

TABLES = ("dc_servers", "dc_approvals")
SETTINGS = ("discord_enabled", "dc_client_id", "dc_client_secret", "dc_bot_token")
# The Client ID is not secret by itself, but it is half of one credential:
# restoring it without its secret would break a working connection.
ENCRYPTED_SETTINGS = ("dc_client_id", "dc_client_secret", "dc_bot_token")
SECRET_SETTINGS = ("dc_client_secret", "dc_bot_token")
EXCLUDED_TABLES = {
    "dc_invites": "the invite lookup's cache; short-lived invite codes",
    "dc_accounts": "a child's account token never leaves the box; the child connects again",
    "dc_memberships": "the servers a connected account is in; read again daily",
    "dc_lookups": "the lookup cap's counter",
    "dc_connect_states": "a connect on its way through Discord's consent screen, for minutes",
}
