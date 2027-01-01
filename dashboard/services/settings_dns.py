"""Rules > Filters' DNS cards: Technitium's upstream resolver and the DNS protections. Both reach
Technitium through the controller, so each save's notice carries apply_note()."""
from __future__ import annotations

import db
import dns_protections
import dns_resolver
from services.dns_apply import apply_note
from services.result import Notice, ServiceError


class ResolverCard:
    """Forward to chosen servers or resolve recursively, DNSSEC validation, and the backup presets."""

    # ResolverSettingsError names the setting at fault; the API names the request field.
    FIELDS = {
        dns_resolver.UPSTREAM_MODE_SETTING: "mode",
        dns_resolver.FORWARDERS_SETTING: "forwarders",
        dns_resolver.FORWARDER_PROTOCOL_SETTING: "protocol",
        dns_resolver.BACKUP_SETTING: "backup",
    }

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        """The stored choice, the preset it matches (None for custom forwarders) and every preset, so the
        SPA keeps no list of its own."""
        settings = dns_resolver.ResolverSettings.load(self._conn)
        return {
            "mode": settings.mode,
            "forwarders": list(settings.forwarders),
            "protocol": settings.protocol,
            "dnssec_validation": settings.dnssec_validation,
            "preset": next((preset.id for preset in dns_resolver.PRESETS if preset.matches(settings)), None),
            "presets": [preset.to_json() for preset in dns_resolver.PRESETS],
            "backup": list(dns_resolver.BackupResolver.load(self._conn).choices),
        }

    def update(
        self, *, mode: str, forwarders: list[str], protocol: str, dnssec_validation: bool,
        backup: list[str] | None = None,
    ) -> Notice:
        """With `backup`, the presets asked only when the upstream fails ([] for none). The controller's
        technitium_sync.py applies the upstream on its next cycle (60 s), only while the interception profile
        runs; the follow-up says which. The controller writes the backup into policy.json."""
        try:
            settings = dns_resolver.ResolverSettings(mode, forwarders, protocol, dnssec_validation)
            backup_settings = dns_resolver.BackupResolver(backup) if backup is not None else None
        except dns_resolver.ResolverSettingsError as exc:
            raise ServiceError(exc.code, exc.text, params=exc.params, field=self.FIELDS.get(exc.field)) from None

        with db.transaction(self._conn):
            settings.save(self._conn)
            if backup_settings is not None:
                backup_settings.save(self._conn)
        return Notice("settings.resolver.saved", "Saved.", followup=apply_note(self._conn))


class ProtectionsCard:
    """AAAA filtering, rebinding protection and its exceptions. They reach the DNS plugin with the next
    policy the controller writes."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        return dns_protections.ProtectionSettings.load(self._conn).to_json()

    def update(self, *, aaaa_filter: bool, rebinding: bool, rebinding_allowed: list[str]) -> Notice:
        try:
            protections = dns_protections.ProtectionSettings(aaaa_filter, rebinding, rebinding_allowed)
        except dns_protections.ProtectionSettingsError as exc:
            raise ServiceError(exc.code, exc.text, params=exc.params, field=exc.field) from None

        with db.transaction(self._conn):
            protections.save(self._conn)
        return Notice("settings.protections.saved", "Saved.", followup=apply_note(self._conn))
