"""What a backup carries of Twitch (common/backup.py's FolderBackup).

What a parent decided: approvals, label settings, standing exceptions,
the block list, the kids' requests and the settings. Not what the poll
rebuilds or what only describes the past (design "Data model").
Constants only: common/stored_secrets.py reads this file.
"""

TABLES = (
    "tw_channels", "tw_channel_users", "tw_channel_groups", "tw_channel_devices",
    "tw_user_labels", "tw_label_exceptions", "tw_blocked", "tw_requests", "tw_people", "tw_broadcast_approvals",
)
SETTINGS = (
    "twitch_enabled", "tw_client_id", "tw_client_secret", "tw_poll_seconds", "tw_state_max_age_seconds",
    "tw_alert_streams", "tw_alert_days", "tw_category_skips",
)
# The Client ID is not secret by itself, but it is half of one credential:
# restoring it without its secret would break a working connection.
ENCRYPTED_SETTINGS = ("tw_client_id", "tw_client_secret")
SECRET_SETTINGS = ("tw_client_secret", "tw_app_token")
EXCLUDED_TABLES = {
    "tw_live": "what the live poll last saw; it looks again",
    "tw_labels": "Twitch's label names; re-read daily",
    "tw_stream_exceptions": "each ends with its stream",
    "tw_stream_flags": "the summary's history; low value, rebuilt by the poll",
    "tw_stream_categories": "the categories each live stream was seen in; rebuilt by the poll",
    "tw_watch_events": "watch history",
    "tw_api_calls": "Twitch API usage log",
    "tw_searches": "search history",
    "tw_search_items": "channels search showed; searched again",
    "tw_alerts": "when the summarised alert was last raised",
    "tw_assets": "OptiGate's copy of Twitch's embed script; fetched again",
    "tw_broadcasts": "each channel's past broadcasts; read again daily",
    "tw_broadcast_wont_play": "which past broadcasts didn't start for whom; found again",
    "tw_broadcast_reads": "when each channel's past broadcasts were last read",
}
EXCLUDED_SETTINGS = {
    "tw_app_token": "a token OptiGate obtains again from the Client ID and secret",
    "tw_rate_limit": "what Twitch last said about its per-minute bucket",
    "tw_credentials_check": "whether the Client ID and secret in use worked last time",
}
