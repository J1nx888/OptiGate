"""The Settings page: its cards wired together for one request, and everything the page shows.

Each card lives in its own module (settings_ca, settings_backup, settings_restore, settings_accounts,
settings_filtering, settings_dns, settings_cards).

Security: nothing here ever returns the admin password hash, the YouTube API key, the session secret
or the CA private key to a caller in plain form. A full backup carries the
credentials and the CA private key only inside a passphrase-encrypted envelope (internal #176)."""
from __future__ import annotations

from services.settings_accounts import AdminLogin
from services.settings_backup import BackupAudit, BackupExport
from services.settings_ca import CaPaths, CaStore
from services.settings_cards import CatalogCard, HouseholdCard, NetworkCard, StaleDevicesCard
from services.settings_dns import ProtectionsCard, ResolverCard
from services.settings_filtering import FilteringSettings, OptiGateRewrite
from services.settings_restore import BackupRestore


class SettingsPage:
    """Every Settings card on one connection."""

    def __init__(self, conn, ca_paths: CaPaths) -> None:
        self.ca = CaStore(ca_paths)
        self.admin = AdminLogin(conn)
        self.rewrite = OptiGateRewrite(conn)
        self.filtering = FilteringSettings(conn)
        self.resolver = ResolverCard(conn)
        self.protections = ProtectionsCard(conn)
        self.catalog = CatalogCard(conn)
        self.network = NetworkCard(conn)
        self.household = HouseholdCard(conn)
        self.devices = StaleDevicesCard(conn)
        self.backup = BackupExport(conn, self.ca)
        self.backup_audit = BackupAudit(conn)
        self.restore = BackupRestore(conn, self.ca)

    def view(self) -> dict:
        """Everything the page shows except the troubleshooting status (its own request,
        GET /settings/optigate-rewrite-status). Never any secret."""
        return {
            "security": {"admin_username": self.admin.username(), "ca_cert": self.ca.info()},
            "catalog": self.catalog.view(),
            "filtering": self.filtering.view(),
            "resolver": self.resolver.view(),
            "protections": self.protections.view(),
            "network": self.network.view(),
            "household": self.household.view(),
            "devices": self.devices.view(),
        }
