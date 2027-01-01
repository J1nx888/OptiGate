"""AdGuard Home is gone (AdGuard was removed when DNS moved to Technitium,
and its leftovers after the owner confirmed): no runtime module imports
its code, compose names no adguard service or volume, the settings rows
it left are named only where common/db.py deletes them once, and the name
appears only where it outlives AdGuard: the Always Allow tables, the
'adguard' binding source and AdGuard's filter-list syntax. docs/,
the internal development log and the planning folders keep their history and aren't
scanned."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent

UNSCANNED_PREFIXES = ("docs/", "the internal planning notes", "the internal planning notes")
UNSCANNED_FILES = {"the internal development log", "CHANGELOG.md", "the internal planning notes", "the internal planning notes"}
LOCALES = "spa/src/i18n/locales/"

RETIRED_MODULES = (
    "adguard_client", "adguard_sync", "adguard_report_sync", "adguard_config_sync", "adguard_discovery",
    "adguard_managed_rules", "services.adguard_import", "webapi.adguard_import",
)
IMPORTS_RETIRED = re.compile(
    r"^\s*(?:import|from)\s+(?:" + "|".join(re.escape(name) for name in RETIRED_MODULES) + r")\b", re.M
)

# Files about AdGuard's filter-list syntax by design, and this test.
ABOUT_ADGUARD = {
    "common/blocklist_parser.py",
    "common/filterlist_parser.py",
    "tests/test_blocklist_parser.py",
    "tests/test_filterlist_parser.py",
    "tests/test_no_adguard_runtime.py",
}

# Where the name outlives AdGuard anywhere else (the plan's "No renames").
KEPT_NAMES = re.compile(
    r"adguard[_-]allowlist"                                   # Always Allow tables, routes, legacy URLs
    r"|['\"]adguard['\"]"                                     # device_bindings.source: seen in DNS lookups
    r"|(?:moving|move|moved) from AdGuard\b|AdGuard was removed"
    r"|ADGUARD_(?:USERNAME|PASSWORD|DNS_PORT)"                # an older install's .env, which setup.sh cleans up or reads
    r"|AdGuard(?:/uBlock)?[ -](?:format|syntax|style|rule list|filter syntax)"
    r"|blocklistproject\.github\.io/Lists/adguard/|BLOCKLISTPROJECT_ADGUARD"
    r"|adguardteam|AdGuard DNS filter|adguard-dns\.com"       # built-in lists; a public resolver
    r"|adguard-dns\.io/kb/general/dns-filtering-syntax"       # the Custom rules card's syntax reference
    r"|RADGUARD"                                              # a vendor in common/data/oui_prefixes.tsv
    r"|optigate-adguard|AdGuard Home(?:'s)? container"        # 1.0.x's container, which setup.sh removes (internal #729)
    r"|AdGuardHome\.yaml|AdGuard's own screens",              # 1.0.x's saved settings, which the upgrade docs read
    re.IGNORECASE,
)

# The settings rows the move from AdGuard left. common/db.py deletes them
# once (_delete_retired_dns_settings); only it and its test may name them.
# The bare "dns_server" row isn't matched: it is also a live event source.
RETIRED_SETTING_ROWS = re.compile(
    r"\b(?:adguard_(?:url|username|password|report_sync_watermark|import_report|imported_at|import_dismissed_at)"
    r"|optigate_rewrite_managed|dns_server_(?:applied|changed))\b"
)
DELETES_RETIRED_ROWS = {"common/db.py", "tests/test_db_retired_dns_settings_migration.py"}

# Retired names that don't contain "adguard".
RETIRED_NAMES = re.compile(
    r"sync_optigate_rewrite|optigate_rewrite_status|sni_router_ech_check"
    r"|categories\.access\.too_large|skipped_too_large|everyone_only"
    r"|ManagedRuleBlock|OneTimeImport|ImportReportStore|\bMANAGED_SETTING\b"
)


def _tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return [
        path for path in out.splitlines()
        if path not in UNSCANNED_FILES and not path.startswith(UNSCANNED_PREFIXES)
    ]


def _text(path: str) -> str | None:
    """None for a binary file, or one deleted but not yet committed."""
    try:
        return (REPO / path).read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return None


def _locale_strings(text: str) -> list[str]:
    """Each "key.path: text" of a locale file."""
    strings: list[str] = []

    def walk(node: dict, path: str) -> None:
        for key, value in node.items():
            here = f"{path}.{key}" if path else key
            if isinstance(value, dict):
                walk(value, here)
            else:
                strings.append(f"{here}: {value}")

    walk(json.loads(text), "")
    return strings


def _lines(path: str, text: str) -> list[str]:
    if path.startswith(LOCALES) and path.endswith(".json"):
        return _locale_strings(text)
    return text.splitlines()


def _scanned() -> list[tuple[str, list[str]]]:
    files = []
    for path in _tracked_files():
        if path in ABOUT_ADGUARD:
            continue
        text = _text(path)
        if text is not None:
            files.append((path, _lines(path, text)))
    return files


def test_no_runtime_module_imports_retired_adguard_code():
    offenders = []
    for path in _tracked_files():
        if not path.endswith(".py") or path.startswith("tests/"):
            continue
        text = _text(path)
        if text is not None:
            offenders += [f"{path}: {match.group(0).strip()}" for match in IMPORTS_RETIRED.finditer(text)]

    assert offenders == []


def test_compose_names_no_adguard_service_or_volume():
    text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    compose = yaml.safe_load(text)

    assert "adguard" not in compose["services"]
    assert [name for name in compose["volumes"] if "adguard" in name] == []
    assert "adguard" not in text.lower()


def test_adguard_is_named_only_where_its_name_outlives_it():
    offenders = []
    for path, lines in _scanned():
        for number, line in enumerate(lines, 1):
            rest = KEPT_NAMES.sub("", line)
            if path in DELETES_RETIRED_ROWS:
                rest = RETIRED_SETTING_ROWS.sub("", rest)
            if re.search("adguard", rest, re.IGNORECASE):
                offenders.append(f"{path}:{number}: {line.strip()[:120]}")

    assert offenders == [], "AdGuard named outside its kept names:\n" + "\n".join(offenders)


def test_retired_names_without_adguard_in_them_are_gone():
    offenders = []
    for path, lines in _scanned():
        for number, line in enumerate(lines, 1):
            if RETIRED_NAMES.search(line):
                offenders.append(f"{path}:{number}: {line.strip()[:120]}")

    assert offenders == [], "\n".join(offenders)


def test_the_retired_settings_rows_are_named_only_where_they_are_deleted():
    offenders = []
    for path, lines in _scanned():
        if path in DELETES_RETIRED_ROWS:
            continue
        for number, line in enumerate(lines, 1):
            if RETIRED_SETTING_ROWS.search(line):
                offenders.append(f"{path}:{number}: {line.strip()[:120]}")

    assert offenders == [], "\n".join(offenders)
