"""common/dns_resolver.py: the upstream resolver choice for Technitium. Its
defaults (Quad9 over DNS-over-HTTPS, DNSSEC on), reading the stored settings
with a fallback for every missing or invalid value, the validation the
dashboard's save path uses (message codes settings.resolver.*), and the
settings/set parameters it becomes."""
from __future__ import annotations

import json

import pytest

import backup
import db
from dns_resolver import (
    BACKUP_SETTING,
    DNSSEC_VALIDATION_SETTING,
    FORWARDER_PROTOCOL_SETTING,
    FORWARDERS_SETTING,
    PRESETS,
    UPSTREAM_MODE_SETTING,
    BackupResolver,
    ResolverPreset,
    ResolverSettings,
    ResolverSettingsError,
)

QUAD9_DOH = "https://dns10.quad9.net/dns-query (9.9.9.10)"


def _store(conn, **values: str) -> None:
    for key, value in values.items():
        db.set_setting(conn, key, value)
    conn.commit()


def test_defaults_are_quad9_over_doh_with_dnssec_validation_on():
    settings = ResolverSettings.defaults()
    assert (settings.mode, settings.forwarders, settings.protocol, settings.dnssec_validation) == (
        "forward", (QUAD9_DOH,), "Https", True)


def test_load_without_stored_settings_gives_the_defaults(conn):
    assert ResolverSettings.load(conn) == ResolverSettings.defaults()


def test_load_reads_valid_stored_settings(conn):
    _store(conn, **{
        UPSTREAM_MODE_SETTING: "forward",
        FORWARDERS_SETTING: json.dumps(["tls://dns.quad9.net:853 (9.9.9.9)"]),
        FORWARDER_PROTOCOL_SETTING: "Tls",
        DNSSEC_VALIDATION_SETTING: "0",
    })
    assert ResolverSettings.load(conn) == ResolverSettings(
        "forward", ["tls://dns.quad9.net:853 (9.9.9.9)"], "Tls", False)


def test_load_falls_back_per_value_when_a_stored_value_is_invalid(conn):
    _store(conn, **{
        UPSTREAM_MODE_SETTING: "sideways",
        FORWARDERS_SETTING: "not json",
        FORWARDER_PROTOCOL_SETTING: "Carrier-Pigeon",
        DNSSEC_VALIDATION_SETTING: "yes",
    })
    assert ResolverSettings.load(conn) == ResolverSettings.defaults()


def test_load_falls_back_to_quad9_when_stored_forwarders_do_not_fit_the_protocol(conn):
    _store(conn, **{
        UPSTREAM_MODE_SETTING: "recursive",
        FORWARDERS_SETTING: json.dumps(["9.9.9.9"]),
        FORWARDER_PROTOCOL_SETTING: "Https",
        DNSSEC_VALIDATION_SETTING: "0",
    })
    assert ResolverSettings.load(conn) == ResolverSettings("recursive", [QUAD9_DOH], "Https", False)


def test_save_then_load_gives_the_same_settings(conn):
    saved = ResolverSettings("recursive", ["192.0.2.53:5353"], "Tcp", False)
    saved.save(conn)
    conn.commit()
    assert db.get_setting(conn, FORWARDERS_SETTING) == '["192.0.2.53:5353"]'
    assert db.get_setting(conn, DNSSEC_VALIDATION_SETTING) == "0"
    assert ResolverSettings.load(conn) == saved


def test_an_unknown_mode_is_rejected_with_its_message_code():
    with pytest.raises(ResolverSettingsError) as excinfo:
        ResolverSettings("sideways", [QUAD9_DOH], "Https", True)
    assert (excinfo.value.code, excinfo.value.field) == ("settings.resolver.unknown_mode", UPSTREAM_MODE_SETTING)


def test_an_unknown_protocol_is_rejected_with_its_message_code():
    with pytest.raises(ResolverSettingsError) as excinfo:
        ResolverSettings("forward", [QUAD9_DOH], "Doh", True)
    assert (excinfo.value.code, excinfo.value.field) == ("settings.resolver.bad_protocol", FORWARDER_PROTOCOL_SETTING)


def test_forwarding_needs_at_least_one_forwarder():
    with pytest.raises(ResolverSettingsError) as excinfo:
        ResolverSettings("forward", [], "Https", True)
    assert (excinfo.value.code, excinfo.value.field) == ("settings.resolver.no_forwarder", FORWARDERS_SETTING)


def test_recursion_needs_no_forwarders():
    assert ResolverSettings("recursive", [], "Https", True).forwarders == ()


@pytest.mark.parametrize(("protocol", "value", "canonical"), [
    ("Https", QUAD9_DOH, QUAD9_DOH),
    ("Https", "https://Cloudflare-DNS.com/dns-query (1.1.1.1)", "https://cloudflare-dns.com/dns-query (1.1.1.1)"),
    ("Https", " https://dns.example:8443/dns-query (192.0.2.53) ", "https://dns.example:8443/dns-query (192.0.2.53)"),
    ("Tls", "tls://dns.quad9.net:853 (9.9.9.9)", "tls://dns.quad9.net:853 (9.9.9.9)"),
    ("Quic", "quic://dns.adguard-dns.com:853 (94.140.14.14)", "quic://dns.adguard-dns.com:853 (94.140.14.14)"),
    ("Udp", "9.9.9.9", "9.9.9.9"),
    ("Udp", "9.9.9.9:53", "9.9.9.9"),
    ("Tcp", "192.0.2.53:5353", "192.0.2.53:5353"),
])
def test_accepted_forwarder_forms_are_kept_canonical(protocol, value, canonical):
    assert ResolverSettings("forward", [value], protocol, True).forwarders == (canonical,)


@pytest.mark.parametrize(("protocol", "value"), [
    ("Https", "https://dns10.quad9.net/dns-query"),
    ("Https", "9.9.9.10"),
    ("Https", "https://dns.example:853/dns-query (192.0.2.53)"),
    ("Tls", "tls://dns.quad9.net (9.9.9.9)"),
    ("Tls", "quic://dns.quad9.net:853 (9.9.9.9)"),
    ("Udp", "9.9.9.9:853"),
    ("Udp", "999.1.1.1"),
    ("Tcp", "dns.quad9.net"),
    ("Https", "https://a.example/q (192.0.2.53),https://b.example/q (192.0.2.54)"),
    ("Udp", ""),
])
def test_rejected_forwarder_forms_name_the_value(protocol, value):
    with pytest.raises(ResolverSettingsError) as excinfo:
        ResolverSettings("forward", [value], protocol, True)
    assert excinfo.value.code == "settings.resolver.bad_forwarder"
    assert excinfo.value.params == {"value": value}
    assert excinfo.value.field == FORWARDERS_SETTING


def test_technitium_params_send_forwarders_and_protocol_together():
    settings = ResolverSettings(
        "forward", ["tls://dns.quad9.net:853 (9.9.9.9)", "tls://dns.quad9.net:853 (149.112.112.112)"], "Tls", True)
    assert settings.technitium_params() == {
        "forwarders": "tls://dns.quad9.net:853 (9.9.9.9),tls://dns.quad9.net:853 (149.112.112.112)",
        "forwarderProtocol": "Tls",
        "dnssecValidation": "true",
    }


def test_technitium_params_for_recursion_clear_the_forwarders():
    assert ResolverSettings("recursive", [QUAD9_DOH], "Https", False).technitium_params() == {
        "forwarders": "false",
        "dnssecValidation": "false",
    }


def test_the_resolver_settings_are_backed_up():
    """Admin configuration (docs/database/schema.md, "Configuration keys (backed up)")."""
    keys = {UPSTREAM_MODE_SETTING, FORWARDERS_SETTING, FORWARDER_PROTOCOL_SETTING, DNSSEC_VALIDATION_SETTING,
            BACKUP_SETTING}
    assert keys <= set(backup.SETTINGS_ALLOWLIST)


def test_the_presets_are_quad9_cloudflare_and_google_over_doh():
    assert [preset.to_json() for preset in PRESETS] == [
        {"id": "quad9", "forwarders": ["https://dns10.quad9.net/dns-query (9.9.9.10)",
                                       "https://dns10.quad9.net/dns-query (149.112.112.10)"], "protocol": "Https"},
        {"id": "cloudflare", "forwarders": ["https://cloudflare-dns.com/dns-query (1.1.1.1)",
                                            "https://cloudflare-dns.com/dns-query (1.0.0.1)"], "protocol": "Https"},
        {"id": "google", "forwarders": ["https://dns.google/dns-query (8.8.8.8)",
                                        "https://dns.google/dns-query (8.8.4.4)"], "protocol": "Https"},
    ]


def test_every_preset_is_an_accepted_forwarding_choice_kept_as_written():
    for preset in PRESETS:
        assert ResolverSettings("forward", preset.forwarders, preset.protocol, True).forwarders == preset.forwarders


@pytest.mark.parametrize(("settings", "preset_id"), [
    (ResolverSettings.defaults(), "quad9"),
    (ResolverSettings("forward", ["https://cloudflare-dns.com/dns-query (1.0.0.1)"], "Https", True), "cloudflare"),
    (ResolverSettings("recursive", ["https://dns.google/dns-query (8.8.8.8)",
                                    "https://dns.google/dns-query (8.8.4.4)"], "Https", False), "google"),
    (ResolverSettings("forward", ["https://cloudflare-dns.com/dns-query (1.1.1.1)",
                                  "https://dns.google/dns-query (8.8.8.8)"], "Https", True), None),
    (ResolverSettings("forward", ["9.9.9.10"], "Udp", True), None),
    (ResolverSettings("recursive", [], "Https", True), None),
])
def test_a_preset_matches_when_every_saved_forwarder_is_its_own(settings, preset_id):
    assert next((preset.id for preset in PRESETS if preset.matches(settings)), None) == preset_id


def test_a_preset_that_is_not_an_accepted_choice_fails_when_built():
    with pytest.raises(ResolverSettingsError):
        ResolverPreset("broken", ["https://dns.example/dns-query"], "Https")


GOOGLE_DOH = ("https://dns.google/dns-query (8.8.8.8)", "https://dns.google/dns-query (8.8.4.4)")
CLOUDFLARE_DOH = ("https://cloudflare-dns.com/dns-query (1.1.1.1)", "https://cloudflare-dns.com/dns-query (1.0.0.1)")


def test_the_backup_resolvers_default_to_cloudflare_and_google_over_doh(conn):
    assert BackupResolver.load(conn) == BackupResolver.defaults() == BackupResolver(["google", "cloudflare"])
    assert BackupResolver.defaults().choices == ("cloudflare", "google")
    assert BackupResolver.defaults().servers == CLOUDFLARE_DOH + GOOGLE_DOH


@pytest.mark.parametrize("choices", [[], ["google"], ["cloudflare"], ["quad9", "google"], ["quad9", "cloudflare", "google"]])
def test_a_saved_backup_choice_loads_back(conn, choices):
    BackupResolver(choices).save(conn)
    conn.commit()

    assert BackupResolver.load(conn).choices == tuple(choices)


def test_choices_are_kept_once_in_preset_order():
    backup = BackupResolver(["google", "cloudflare", "google"])

    assert backup.choices == ("cloudflare", "google")
    assert backup.servers == CLOUDFLARE_DOH + GOOGLE_DOH


@pytest.mark.parametrize("stored, choices", [("off", ()), ("google", ("google",)), ("quad9", ("quad9",))])
def test_a_row_in_the_first_single_value_form_keeps_its_meaning(conn, stored, choices):
    _store(conn, **{BACKUP_SETTING: stored})

    assert BackupResolver.load(conn).choices == choices


def test_no_backup_has_no_servers():
    assert BackupResolver([]).servers == ()


@pytest.mark.parametrize("stored", ["", "Google", "{}", '"google"', "[1]", '["Google"]', "[nope"])
def test_a_damaged_backup_row_loads_as_the_default_never_as_off(conn, stored):
    _store(conn, **{BACKUP_SETTING: stored})

    assert BackupResolver.load(conn) == BackupResolver.defaults()


@pytest.mark.parametrize("choices", [["Google"], ["dns.google"], [""], ["off"], ["google", "nextdns"]])
def test_an_unknown_backup_choice_is_rejected_with_its_message_code(choices):
    with pytest.raises(ResolverSettingsError) as excinfo:
        BackupResolver(choices)

    assert (excinfo.value.code, excinfo.value.field) == ("settings.resolver.bad_backup", BACKUP_SETTING)


def test_every_backup_choice_uses_doh_the_only_protocol_the_dns_app_asks():
    """The DNS App refuses a policy whose backup servers aren't https:// (BackupResolver.cs)."""
    for preset in PRESETS:
        assert preset.protocol == "Https"
        assert all(server.startswith("https://") for server in BackupResolver([preset.id]).servers)
