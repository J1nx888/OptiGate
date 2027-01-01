"""Every message code the API can return has an entry in the SPA's
English server.json, and every {{placeholder}} in it is a param the code
sends (the internal planning notes)."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SERVER_JSON = REPO / "spa" / "src" / "i18n" / "locales" / "en" / "server.json"
# common/dns_resolver.py and common/dns_protections.py raise codes the Settings API returns as they are
# (services/settings_dns.py's ResolverCard.update() and ProtectionsCard.update()).
SOURCES = sorted((REPO / "dashboard" / "services").glob("*.py")) + sorted(
    (REPO / "dashboard" / "webapi").glob("*.py")
) + [REPO / "common" / "dns_resolver.py", REPO / "common" / "dns_protections.py"] + sorted(
    (REPO / "integrations").glob("*/*.py"))  # an integration folder's own API
FOLDER_TEXTS = sorted((REPO / "spa" / "src" / "integrations").glob("*/text.json"))
# Constructors whose Nth positional argument is a message code.
CODE_ARG = {"ServiceError": 0, "Notice": 0, "not_found": 0, "ApiError": 1, "ResolverSettingsError": 0,
            "ProtectionSettingsError": 0}


def _flatten(tree: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in tree.items():
        full = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten(value, full + "."))
        else:
            flat[re.sub(r"_(one|other|zero|two|few|many)$", "", full)] = value
    return flat


def _codes_in(source: Path) -> dict[str, set[str]]:
    """code -> param names passed alongside it (params={...} literal keys)."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)
        index = CODE_ARG.get(name)
        if index is None or len(node.args) <= index:
            continue
        arg = node.args[index]
        if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
            continue
        params: set[str] = set()
        candidates = [kw.value for kw in node.keywords if kw.arg == "params"]
        if name == "Notice" and len(node.args) >= 3:
            candidates.append(node.args[2])
        for value in candidates:
            if isinstance(value, ast.Dict):
                params |= {k.value for k in value.keys if isinstance(k, ast.Constant)}
        found.setdefault(arg.value, set()).update(params)
    return found


def _server_strings() -> dict[str, str]:
    """server.json with each integration folder's "server" section from its
    text.json merged in, as spa/src/i18n/index.ts merges them."""
    strings = json.loads(SERVER_JSON.read_text(encoding="utf-8"))
    for text_file in FOLDER_TEXTS:
        for key, entries in json.loads(text_file.read_text(encoding="utf-8")).get("server", {}).items():
            strings[key] = {**strings.get(key, {}), **entries}
    return _flatten(strings)


def test_the_scan_finds_the_codes_it_is_meant_to_find():
    """Guards the guard: if the AST scan silently stopped matching (a
    renamed constructor, a moved package), the two tests below would pass
    vacuously."""
    codes: set[str] = set()
    for source in SOURCES:
        codes |= set(_codes_in(source))
    assert {"auth.required", "auth.csrf", "auth.invalid_credentials", "auth.logout.done",
            "settings.resolver.bad_forwarder", "local_names.duplicate"} <= codes


def test_every_server_message_code_has_an_english_translation():
    translations = _server_strings()
    missing = []
    for source in SOURCES:
        for code in _codes_in(source):
            if code not in translations:
                missing.append(f"{code} ({source.name})")
    assert not missing, ("add to spa/src/i18n/locales/en/server.json (an integration folder's: to its text.json "
                         "\"server\" section): " + ", ".join(sorted(missing)))


def test_server_translations_only_use_params_the_code_sends():
    translations = _server_strings()
    sent: dict[str, set[str]] = {}
    for source in SOURCES:
        for code, params in _codes_in(source).items():
            sent.setdefault(code, set()).update(params)
    problems = []
    for code, params in sent.items():
        text = translations.get(code, "")
        used = set(re.findall(r"{{\s*(\w+)", text)) - {"count"}
        if code.startswith("validation."):
            continue  # validation.* take {{field}} from payload.Body
        if not used <= params:
            problems.append(f"{code}: uses {sorted(used - params)}")
    assert not problems, "; ".join(problems)


def _report_strings() -> dict:
    """report.json with each integration folder's "report" section from its
    text.json merged in, as spa/src/i18n/index.ts merges them."""
    strings = json.loads((SERVER_JSON.parent / "report.json").read_text(encoding="utf-8"))
    for text_file in FOLDER_TEXTS:
        for key, entries in json.loads(text_file.read_text(encoding="utf-8")).get("report", {}).items():
            strings[key] = {**strings.get(key, {}), **entries}
    return strings


def test_every_report_reason_has_an_english_label():
    """The SPA translates access_log reasons itself (the internal planning notes section 4);
    a reason added in services/report.py must be added to report.json too
    (an integration folder's: to its text.json "report" section)."""
    from services import report  # dashboard/ is on sys.path (conftest)

    strings = _report_strings()
    assert set(report.ACCESS_LOG_REASON_LABELS) <= set(strings["reasons"]), "add to report.json reasons"
    assert set(report.UNAPPROVABLE_REASONS) <= set(strings["unapprovable"]), "add to report.json unapprovable"
