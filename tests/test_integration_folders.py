"""Integration folders (common/integration_folders.py, internal #152 steps A9a,
A9c and B5):
a made-up integration in a temporary folder is picked up by every part of
the shared code that loads folders, and with no folder everything is as
it was.

The "found everywhere" check runs in a fresh Python process: the folders
are read once, at import, by modules this test session has already
imported."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import integration_folders
import integration_registry

REPO = Path(__file__).resolve().parent.parent

EXAMPLE = {
    "registry.py": '''
        import integration_registry as r

        INTEGRATION = r.Integration(
            key="example", name="Example", content_type="live", enabled_setting="example_enabled",
            person_sql="SELECT 1 FROM integration_people WHERE integration = 'example' AND user_id = ?",
            people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'example'",
            tile_kind=r.TILE_WATCH_PAGE, site_url=None, admin_path="integrations/example",
            image_hosts=("img.example.com",), approved_kinds=("item",),
            embed=r.Embed(host="player.example.com", domain_pattern=r"player\\.example\\.com",
                          domain_note="Example's player", site_hosts=("example.com",),
                          blocking_hosts=("example.com",)),
        )
    ''',
    "schema.sql": '''
        CREATE TABLE IF NOT EXISTS ex_items (id INTEGER PRIMARY KEY, title TEXT NOT NULL);
    ''',
    "proxy.py": '''
        from access_log_writer import Decision


        def decide(conn, device, user, hostname, path, referer, client_ip, local_ip, method="-"):
            return Decision.allow() if path == "/ok" else Decision.deny()
    ''',
    "controller.py": '''
        from integration_folders import FolderTask

        EVENTS = []


        class _Running:
            def stop(self):
                EVENTS.append("stopped")


        def _run_loop(on_error, on_success):
            EVENTS.append("started")
            return _Running()


        TASKS = (FolderTask("example_poll", "example poll failed: %s", _run_loop),)
    ''',
    "webapi.py": '''
        from flask import jsonify


        def register(bp):
            bp.add_url_rule("/integrations/example/ping", "example_ping", lambda: jsonify(ok=True))


        def pending_requests(conn):
            return 2
    ''',
    "report.py": '''
        REASON_LABELS = {"ex_ok": "an Example item that is approved", "ex_refused": "an Example item refused"}
        UNAPPROVABLE_REASONS = {}
        BLOCK_PAGE_TEXTS = {"ex_ok": ("Example heading", "Example text")}
    ''',
    "report_approve.py": '''
        from services.result import Notice

        REASONS = frozenset({"ex_refused"})


        def approve(conn, row, scope):
            return Notice("example.approved", "Approved {item} for {scope}.",
                          {"item": row["series_id"], "scope": scope})


        def kid_block(conn, row, user_id):
            return {"kind": "integration", "integration": "example", "name": row["series_id"]}
    ''',
    "kids_api.py": '''
        import kids_page
        from flask import jsonify


        def register(bp):
            bp.add_url_rule("/kids/api/v1/example/ping", "example_kids_ping",
                            lambda: kids_page.harden(jsonify(ok=True)))
    ''',
    "kid_tile.py": '''
        def count(conn, user_id):
            return 3
    ''',
    "approved_list.py": '''
        from services.approved_source import ApprovedSource


        class ExampleSource(ApprovedSource):
            KEY = "example"


        SOURCE = ExampleSource
    ''',
    "migrate.py": '''
        from schema_migrations import Migration

        def migrate(conn):
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(ex_items)")}
            if "note" not in columns:
                conn.execute("ALTER TABLE ex_items ADD COLUMN note TEXT")

        MIGRATIONS = (Migration(1, "the note column", migrate),)
    ''',
    "backup.py": '''
        TABLES = ("ex_items",)
        SETTINGS = ("example_enabled",)
    ''',
    "watch.py": '''
        import watch_page


        def register(bp):
            bp.add_url_rule(watch_page.API_PREFIX + "/example/ping", "example_watch_ping",
                            lambda: watch_page.json_response({"ok": True}))
    ''',
}

# What the fresh process reports: one entry per place that loads folders.
PROBE = '''
import json, sys
from pathlib import Path

repo = Path(sys.argv[1])
for sub in ("common", "proxy", "dashboard", "controller"):
    sys.path.insert(0, str(repo / sub))

import integration_registry
import db
import authz_helper
import backup
import background_tasks
import kids_page
import watch_page
import webapi
from flask import Flask
from services import approved_lists, folder_requests, kid_home, report

conn = db.get_conn()
db.init_db(conn)
tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

app = Flask(__name__)
app.register_blueprint(webapi.create_api_blueprint())
app.register_blueprint(watch_page.create_blueprint())
kids_page.register(app)
routes = {rule.rule for rule in app.url_map.iter_rules()}

events = []


class Events:
    def callbacks(self, source, failure):
        events.append(source)
        return None, None


tasks = background_tasks.BackgroundTasks(Events())
tasks.start_integration_folders()
started = tasks.count()
tasks.stop_all()
player = integration_registry.by_embed_host("player.example.com")
check = authz_helper._HOST_DECISIONS.get("example")

# The Report's Approve on one of its refusals, with a series id that is
# not a Crunchyroll show.
approved = None
if "ex_refused" in report.FOLDER_APPROVERS:
    conn.execute("INSERT INTO access_log (ts, user_id, username, domain, path, series_id, allowed, reason) "
                 "VALUES ('2026-11-27T12:00:00Z', 1, 'kid', 'example.com', '/x', 'item-7', 0, 'ex_refused')")
    approved = report.approve(conn, conn.execute("SELECT MAX(id) FROM access_log").fetchone()[0], "user")

# A backup made with the integration on, previewed with it off.
db.set_setting(conn, "example_enabled", "1")
saved = backup.export_config(conn)
db.set_setting(conn, "example_enabled", "0")

print(json.dumps({
    "keys": [entry.key for entry in integration_registry.all_integrations()],
    "player": player.key if player else None,
    "table": "ex_items" in tables,
    "check": check(conn, None, None, "player.example.com", "/ok", "-", "-", "-").allowed if check else None,
    "api": "/api/v1/integrations/example/ping" in routes,
    "watch": "/watch/api/v1/example/ping" in routes,
    "kids": "/kids/api/v1/example/ping" in routes,
    "csp": watch_page.WATCH_CSP,
    "events": events,
    "tasks": started,
    "backup": saved.get("integrations", {}).get("example", {}).get("name"),
    "flips": [(c["integration"], c["enabled"]) for c in backup.switch_changes(conn, saved)],
    "requests": folder_requests.FolderRequests(conn).counts(),
    "reason": report.ACCESS_LOG_REASON_LABELS.get("ex_ok"),
    "block_page": report.BLOCK_PAGE_TEXTS.get("ex_ok"),
    "approve": [approved.notice.code, approved.notice.params] if approved else None,
    "approved_sources": {key: source.__name__ for key, source in approved_lists.ApprovedLists.SOURCES.items()},
    "tile_counts": {key: part.count(conn, 1) for key, part in kid_home.FOLDER_TILES.items()},
    "migrated": "note" in {row["name"] for row in conn.execute("PRAGMA table_info(ex_items)")},
}))
'''


def _write_folder(root: Path, name: str, files: dict[str, str]) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    for filename, body in files.items():
        (folder / filename).write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    return folder


def _probe(tmp_path: Path, integrations_dir: Path) -> dict:
    env = dict(os.environ, OG_INTEGRATIONS_DIR=str(integrations_dir),
               OG_DB_PATH=str(tmp_path / "probe.db"),
               OG_SECRETS_KEY_PATH=str(tmp_path / "stored-secrets.key"))
    result = subprocess.run([sys.executable, "-c", PROBE, str(REPO)], env=env, capture_output=True,
                            text=True, timeout=120, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


# The Watch page's policy before integration folders, written out in full.
_WATCH_CSP_BEFORE = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://i.ytimg.com https://yt3.ggpht.com; font-src 'self' data:; "
    "connect-src 'self'; frame-src https://www.youtube-nocookie.com; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def test_an_integration_folder_is_found_by_every_part_of_the_shared_code(tmp_path):
    root = tmp_path / "integrations"
    _write_folder(root, "example", EXAMPLE)
    found = _probe(tmp_path, root)
    assert found["keys"] == ["youtube", "crunchyroll", "example"]
    assert found["player"] == "example"
    assert found["table"] is True
    assert found["check"] is True
    assert found["api"] is True and found["watch"] is True and found["kids"] is True
    assert "frame-src https://www.youtube-nocookie.com https://player.example.com" in found["csp"]
    assert "https://yt3.ggpht.com https://img.example.com" in found["csp"]
    assert (found["events"], found["tasks"]) == (["example_poll"], 1)
    assert found["backup"] == "Example"
    assert found["flips"] == [["example", True]]
    assert found["reason"] == "an Example item that is approved"
    assert found["block_page"] == ["Example heading", "Example text"]
    assert found["approve"] == ["example.approved", {"item": "item-7", "scope": "user"}]
    assert found["migrated"] is True
    assert found["requests"] == {"example": 2}
    assert found["tile_counts"] == {"example": 3}
    assert found["approved_sources"].pop("example") == "ExampleSource"
    assert found["approved_sources"] == {"youtube": "YouTubeSource", "crunchyroll": "CrunchyrollSource"}


def test_with_no_folder_everything_is_as_before(tmp_path):
    root = tmp_path / "integrations"
    root.mkdir()
    found = _probe(tmp_path, root)
    assert found["keys"] == ["youtube", "crunchyroll"]
    assert (found["player"], found["table"], found["check"], found["api"], found["watch"]) == (
        None, False, None, False, False)
    assert found["csp"] == _WATCH_CSP_BEFORE
    assert found["requests"] == {}
    assert found["kids"] is False
    assert found["tile_counts"] == {}
    assert set(found["approved_sources"]) == {"youtube", "crunchyroll"}
    assert (found["events"], found["tasks"]) == ([], 0)
    assert (found["backup"], found["flips"]) == (None, [])
    assert found["reason"] is None
    assert (found["block_page"], found["migrated"], found["approve"]) == (None, False, None)


def test_a_missing_integrations_directory_is_no_folders(tmp_path):
    assert integration_folders.IntegrationFolders(tmp_path / "absent").names() == ()
    assert integration_folders.IntegrationFolders(None).modules("registry") == []


def test_only_named_folders_with_a_registry_are_integrations(tmp_path):
    _write_folder(tmp_path, "example", {"registry.py": "INTEGRATION = None\n"})
    _write_folder(tmp_path, "no_registry", {"schema.sql": "CREATE TABLE x (id INTEGER);\n"})
    _write_folder(tmp_path, "_hidden", {"registry.py": ""})
    _write_folder(tmp_path, "Bad-Name", {"registry.py": ""})
    (tmp_path / "__pycache__").mkdir()
    folders = integration_folders.IntegrationFolders(tmp_path)
    assert folders.names() == ("example",)
    assert folders.files("schema.sql") == []


def test_a_folder_whose_entry_has_another_key_is_refused(monkeypatch, tmp_path):
    _write_folder(tmp_path, "renamed", {"registry.py": EXAMPLE["registry.py"]})
    monkeypatch.setattr(integration_folders, "FOLDERS", integration_folders.IntegrationFolders(tmp_path))
    with pytest.raises(ValueError, match="the key must be 'renamed'"):
        integration_registry._with_folders(integration_registry._BUILT_IN)


def test_a_folder_may_not_take_a_built_in_key(monkeypatch, tmp_path):
    body = EXAMPLE["registry.py"].replace('key="example"', 'key="youtube"')
    _write_folder(tmp_path, "youtube", {"registry.py": body})
    monkeypatch.setattr(integration_folders, "FOLDERS", integration_folders.IntegrationFolders(tmp_path))
    with pytest.raises(ValueError, match="already exists"):
        integration_registry._with_folders(integration_registry._BUILT_IN)


def test_the_images_copy_the_integrations_folder_whole_and_name_none():
    for dockerfile, target in (("controller", "/app/integrations/"), ("dashboard", "/app/integrations/"),
                               ("proxy", "/opt/optigate/integrations/")):
        text = (REPO / dockerfile / "Dockerfile").read_text(encoding="utf-8")
        assert f"COPY integrations/ {target}" in text
        assert "COPY integrations/" not in text.replace(f"COPY integrations/ {target}", "")
    # Docker's COPY fails on a missing directory: the folder always exists.
    assert (REPO / "integrations" / "README.md").is_file()
