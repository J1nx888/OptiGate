"""What an admin phone away from home may change (internal #247,
the internal design notes, "At home only").

Every write endpoint of the API is in exactly one of the two lists below,
or, for an integration folder's own endpoints, in the REMOTE_OK or
AT_HOME_ONLY its webapi.py declares (common/integration_folders.py);
tests/test_api_remote_admin.py fails when one is in neither, and an
endpoint in neither is refused remotely, so a new endpoint can't become
reachable from away by accident. Reads are all remote-OK: no API read
returns a secret (a device's private key is only ever in the response
to the at-home POST that makes it).

Names are the view functions' endpoint names on the API blueprint.
"""
from __future__ import annotations

import integration_folders

# Each can lock the admin out, expose a secret, widen remote access or
# take the house offline with no way back in from away.
AT_HOME_ONLY: dict[str, str] = {
    # The admin password and account: a lockout from away can't be fixed
    # from away.
    "settings_update_admin": "account",
    # Away from home's settings: each can cut off every phone at once.
    "put_away_setup": "away_from_home",
    "post_away_box_key": "away_from_home",
    "put_away_alerts": "away_from_home",
    "put_away_ddns": "away_from_home",
    # Adding an admin phone, a new QR code for one, or turning admin
    # phones on: a stolen session must not add a second way in.
    "post_admin_phone": "admin_phones",
    "post_admin_phone_new_qr": "admin_phones",
    "post_admin_phones_on": "admin_phones",
    # Protecting a device, or a new QR code for one: shows a private key.
    "post_device_away": "device_key",
    "post_device_away_new_qr": "device_key",
    # The OptiGate app on a managed phone (internal #214 Phase 2): an enrolment
    # code puts a phone under the box's control, removing management lifts
    # every restriction on one, and forgetting one cuts it off (internal #819).
    "post_device_managed_enrolment": "managed",
    "delete_device_managed": "managed",
    "post_device_managed_forget": "managed",
    # A managed phone's parent code (internal #484) opens Parent options on it,
    # and its authenticator QR code is the secret itself.
    "post_device_managed_parent_code": "managed",
    # Turning a phone's location sharing on, off or unlocked (internal #532):
    # a stolen session must not start tracking a child.
    "put_device_managed_location": "location",
    # USB debugging on a managed phone for an hour (internal #549): anyone with
    # a computer and the phone could change it while it's open.
    "put_device_managed_debugging": "debugging",
    # Safety scanning on a managed phone (internal #534): off stops checking a
    # child's photos, and on gives the app access to them.
    "put_device_managed_safety": "safety",
    "put_device_managed_safety_category": "safety",
    "put_device_managed_safety_searches": "safety",
    # Install approvals on or off for a person's managed phones (slice 3):
    # off lifts a restriction on every one of them.
    "put_device_managed_approvals": "managed",
    # The app every managed phone installs, and the key it must be signed
    # with: a stolen session must not push or pull it.
    "post_away_app": "managed",
    "delete_away_app": "managed",
    # Backups: an export holds everything, a restore replaces everything.
    "settings_backup": "backup",
    "settings_restore": "backup",
    "settings_restore_preview": "backup",
    # The CA can mint certificates every device trusts.
    "settings_regenerate_ca": "ca",
    "settings_upload_ca": "ca",
    # Network, interception and DNS server settings: a mistake can take
    # the whole house offline.
    "settings_update_network": "network",
    "post_interception_off": "network",
    "post_interception_on": "network",
    "settings_update_resolver": "network",
    "settings_update_filtering": "network",
    "settings_update_protections": "network",
    "post_dns_pinning": "network",
    # A local DNS name is answered before SafeSearch and the filter lists,
    # for every device: one for a search engine turns SafeSearch off.
    "local_names_add": "network",
    "local_names_delete": "network",
    "dns_versions_switch": "network",
    # Replacing the box's software, or putting the old one back (internal #749):
    # a failed upgrade is fixed at the box.
    "post_updates_upgrade": "network",
    "post_updates_go_back": "network",
}

REMOTE_OK: frozenset[str] = frozenset({
    # Answering a child's app request (internal #214 Phase 2 slice 3): the ntfy
    # alert reaches a parent wherever they are.
    "post_device_managed_app_decisions",
    # Screen time on managed phones (slice 4): like the schedules they
    # come from, changed from anywhere.
    "put_device_managed_bedtime_apps", "put_schedule_apps",
    # Limits on managed phones (slice 5): a child asks for more time from
    # anywhere, so a parent answers, adds time or sets limits from anywhere.
    "patch_device_managed_limits", "post_device_managed_extra_time", "delete_device_managed_extra_time", "post_device_managed_time_request",
    # Pausing or locking a managed phone (internal #449, #448): a parent acts on
    # it from wherever they are; likewise turning bedtime back on after a
    # parent turned it off on the phone itself.
    "put_device_managed_hold", "delete_device_managed_screen_time_off",
    # Ending a phone's emergency bypass: it only turns filtering back on.
    "post_device_managed_bypass_restore",
    # Ending a phone's single-app mode (internal #716): it only gives the phone back.
    "post_device_managed_single_app_end",
    # Check in now: it only asks the phone for a fresh report.
    "post_device_managed_check_in",
    # Looking at where a phone is, and Locate now (internal #532): mostly from
    # away, at work. The look is a POST only because Events records it.
    "post_device_managed_location_view", "post_device_managed_location_locate",
    # Safety alerts (internal #534, design note 7.4): opened and marked from
    # anywhere, like Show where it is. Turning scanning on is at home only.
    "post_device_managed_safety_alert_open", "put_safety_alert_marks",
    "post_device_managed_safety_photo", "delete_device_managed_safety_photo",
    "delete_device_managed_safety_alert", "post_device_managed_safety_alerts_clear",
    # Messages to the children's phones (internal #532): "Time to come home" is
    # sent from wherever the parent is.
    "post_device_managed_message", "post_user_message", "post_managed_message",
    # Removing admin phones and turning them off: how a lost phone is cut
    # off from another one.
    "delete_admin_phone", "delete_admin_phones", "post_admin_phones_off",
    "add_category_domain", "add_category_to_schedule", "add_holiday_dates", "add_path", "add_show",
    "approve_page", "auth_login", "bulk_access", "bulk_access_categories",
    "bulk_access_schedules", "bulk_add_category_domains", "bulk_delete", "bulk_delete_categories",
    "bulk_delete_schedules", "bulk_pause_users", "bulk_resume_users", "bulk_sync_categories",
    "clear_spoof_quarantine", "copy_holiday_dates_to_next_year", "copy_schedule", "create_category",
    "create_device", "create_domain", "create_entry", "create_holiday", "create_override", "create_schedule",
    "create_user", "crunchyroll_approve", "crunchyroll_keep_unwatched", "crunchyroll_remove_all",
    "crunchyroll_remove_one", "delete_category", "delete_category_domain", "delete_device", "delete_device_alerts",
    "delete_device_away", "delete_dns_pinning_expected", "delete_domain", "delete_entry", "delete_entry_group",
    "delete_filter_list", "delete_group", "delete_holiday", "delete_holiday_dates", "delete_override",
    "delete_path", "delete_schedule", "delete_user", "device_bypass_login", "device_dismiss_pending",
    "device_group_add_group_devices", "device_group_create_group", "device_group_delete_group",
    "device_group_pause_group", "device_group_put_group_bypass_login", "device_group_put_group_ignored",
    "device_group_remove_group_device", "device_group_resume_group", "device_pause", "device_resume",
    "devices_bulk_assign_group", "devices_bulk_delete", "devices_bulk_ignore", "devices_bulk_pause",
    "devices_bulk_resume", "devices_pause_all", "devices_resume_all", "dns_versions_check",
    "put_updates_check", "post_updates_check",
    "import_devices", "integration_set_enabled", "integration_set_person",
    "logout", "patch_device", "patch_domain", "patch_entry", "patch_filter_list", "patch_group", "pause",
    "post_away_alerts_test", "post_device_away_acknowledge", "post_device_managed_safety_acknowledge",
    "post_dns_pinning_expected", "post_filter_list",
    "post_filter_list_rules_check", "post_filter_lists_update", "put_filter_list_rules",
    "put_filter_lists_rewrite_scope", "patch_blocked_service", "post_blocked_services_update",
    "post_nic_baseline", "post_nic_live", "put_access", "put_category_access", "put_category_subscription",
    "put_device_dns_pinning", "put_entry_access", "put_entry_group", "put_group_access", "put_holiday",
    "put_kids_alerts", "put_password", "put_safesearch", "put_schedule", "put_user_dns_pinning",
    "put_user_kids_alerts", "remove_category_from_schedule", "remove_group_domain", "remove_show", "remove_user_domain",
    "report_approve", "report_dismiss",
    "report_dns_cache_clear",
    "resume", "settings_cleanup_stale", "settings_refresh_catalog",
    "settings_run_sweep", "settings_update_catalog", "settings_update_household", "settings_update_stale_days",
    "start_holiday_today", "sync_all_categories", "sync_category", "youtube_add_channel", "youtube_add_video",
    "youtube_block", "youtube_categories", "youtube_channel_access", "youtube_channel_content", "youtube_channel_live",
    "youtube_clear_key", "youtube_decide", "youtube_keep_unwatched", "youtube_person",
    "youtube_person_live", "youtube_remove_approvals", "youtube_remove_channel", "youtube_remove_video",
    "youtube_search_bonus", "youtube_set_enabled", "youtube_set_key", "youtube_settings", "youtube_sync",
    "youtube_unblock", "youtube_video_access",
})

# For the Events entry when one is refused.
AREA_TEXT: dict[str, str] = {
    "account": "changing the admin account",
    "admin_phones": "adding an admin phone, a new QR code for one, or turning admin phones on",
    "away_from_home": "changing away from home's settings",
    "device_key": "protecting a device or making a new QR code",
    "managed": "putting the OptiGate app on a phone, removing management or showing its parent code",
    "location": "turning a phone's location sharing on or off",
    "debugging": "turning on USB debugging on a phone",
    "safety": "changing a phone's safety scanning",
    "backup": "backups",
    "ca": "changing the certificate authority",
    "network": "changing network, interception or DNS server settings",
}

_BLUEPRINT_PREFIX = "api."


def _folder_lists() -> tuple[frozenset[str], dict[str, str]]:
    remote_ok: set[str] = set()
    at_home: dict[str, str] = {}
    for _name, module in integration_folders.FOLDERS.modules("webapi"):
        remote_ok |= set(getattr(module, "REMOTE_OK", ()))
        at_home.update(getattr(module, "AT_HOME_ONLY", {}))
    return frozenset(remote_ok), at_home


def remote_ok() -> frozenset[str]:
    """Every remote-OK write: this module's and each integration folder's."""
    return REMOTE_OK | _folder_lists()[0]


def at_home_only() -> dict[str, str]:
    """Every at-home-only write, with its area."""
    return {**AT_HOME_ONLY, **_folder_lists()[1]}


def allowed_remotely(endpoint: str | None) -> bool:
    """Whether an admin phone may call this write endpoint. Anything not
    listed as remote-OK is refused, at-home-only or not."""
    if not endpoint or not endpoint.startswith(_BLUEPRINT_PREFIX):
        return False
    name = endpoint[len(_BLUEPRINT_PREFIX):]
    return name in REMOTE_OK or name in _folder_lists()[0]


def refused_text(endpoint: str | None) -> str:
    """What was refused, in words, for the Events entry."""
    name = (endpoint or "")[len(_BLUEPRINT_PREFIX):]
    area = at_home_only().get(name)
    return AREA_TEXT[area] if area else f"this action ({name or 'unknown'})"
