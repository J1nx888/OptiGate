"""Shared pytest fixtures for OptiGate's Tier-1 (no-Docker) suite.

Every component in this repo is deployed as a *flat* directory in its
container (see the Dockerfiles): common/*.py, the proxy helpers, and
defaults/seed_defaults.py are all copied into /opt/optigate/, and
common/*.py + dashboard.py are copied into /app/ for the dashboard image.
Every module therefore does bare imports like ``import db`` or
``import cr_api``, not ``from common import db``. To exercise the real code
unmodified, this conftest puts each source directory directly on
sys.path (flat, no package layer) instead of using a src-layout/PYTHONPATH
trick that would require touching the modules under test.

``controller/`` (the Phase 3 interception controller) has no Dockerfile
yet -- it isn't deployed anywhere yet -- but follows the same
flat-import convention (``from ipc_client import Target``, not ``from
controller import ipc_client``) so it's included here on the same
basis, ready for whenever it does get containerized.

No Docker, no network, no external services -- see the autouse
``block_network`` fixture below.
"""
from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for sub in ("common", "proxy", "dashboard", "defaults", "controller"):
    p = str(REPO_ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

# db.py reads OG_DB_PATH once, at its own import time, and stores it in a
# module-level Path. Set it to something harmless *before* anything imports
# db, so a stray import elsewhere in the session never touches a real
# /config/optigate.db path, or writes anywhere inside the repo.
# Individual tests still isolate themselves by monkeypatching db.DB_PATH
# directly (see the `conn` fixture) -- this is just a safe default for
# whichever import happens first.
os.environ.setdefault(
    "OG_DB_PATH", str(Path(tempfile.gettempdir()) / "optigate_pytest_default.db")
)

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _stored_secrets_key(monkeypatch, tmp_path_factory):
    """Each test gets its own key file for common/stored_secrets.py, so the
    stored secrets (the YouTube key, ...) are encrypted as in production
    (internal #176) and no test touches /secrets."""
    import stored_secrets
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path_factory.mktemp("secrets") / "stored-secrets.key"))
    stored_secrets._key_cache.clear()
    yield
    stored_secrets._key_cache.clear()


@pytest.fixture(autouse=True)
def _cheap_password_hashing(request, monkeypatch):
    """A production hash takes 260,000 PBKDF2 rounds (about 70 ms), and most
    API tests hash twice: seeding the admin and signing in. Tests use 1,000;
    a stored hash names its own count, so verifying is unchanged. Tests
    marked production_hash_strength keep the real count."""
    if request.node.get_closest_marker("production_hash_strength") is None:
        import auth
        monkeypatch.setattr(auth, "ITERATIONS", 1_000)


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """No test in this suite may make a real network call. The network entry
    points in this codebase are cr_api._OPENER.open,
    category_fetch._OPENER.open, yt_api._OPENER.open /
    yt_api._PROBE_OPENER.open, services.youtube_assets._OPENER.open and
    technitium_client._OPENER.open (each module builds its own urllib opener;
    everything else goes through the shared SQLite file) -- patch those
    directly rather than the stdlib `socket` module: replacing socket.socket
    globally breaks `ssl.py`'s `class SSLSocket(socket):` the moment anything
    imports ssl for the first time, which raises a confusing TypeError
    instead of a clean failure. category_catalog_sync has no opener of its
    own; it reuses category_fetch._fetch() for its HTTP calls, so patching
    category_fetch._OPENER.open covers it too. Anything exercising cr_api
    must monkeypatch this (or cr_api.SeriesResolver._get_json /
    cr_api.series_title) explicitly; anything exercising category_fetch or
    category_catalog_sync must monkeypatch category_fetch._OPENER.open (or
    category_fetch._fetch) explicitly; anything exercising yt_api must
    monkeypatch yt_api._OPENER.open (and _PROBE_OPENER.open for the Shorts
    probe) explicitly; anything exercising technitium_client must
    monkeypatch technitium_client._OPENER.open explicitly. Every other
    urllib opener (an integration folder's client, internal #152) is blocked
    through OpenerDirector.open; its tests patch that module's
    _OPENER.open."""
    import urllib.request

    import cr_api
    import category_fetch
    import technitium_client
    import yt_api
    from services import youtube_assets

    def _blocked(*args, **kwargs):
        raise RuntimeError(
            "Network access attempted during a Tier-1 test. Mock the call "
            "instead (see cr_api._OPENER.open / SeriesResolver._get_json, "
            "category_fetch._OPENER.open / category_fetch._fetch, "
            "yt_api._OPENER.open / yt_api._PROBE_OPENER.open, "
            "services.youtube_assets._OPENER.open, or "
            "technitium_client._OPENER.open)."
        )

    monkeypatch.setattr(cr_api._OPENER, "open", _blocked)
    monkeypatch.setattr(category_fetch._OPENER, "open", _blocked)
    monkeypatch.setattr(yt_api._OPENER, "open", _blocked)
    monkeypatch.setattr(yt_api._PROBE_OPENER, "open", _blocked)
    monkeypatch.setattr(youtube_assets._OPENER, "open", _blocked)
    monkeypatch.setattr(technitium_client._OPENER, "open", _blocked)
    # Every other urllib opener, an integration folder's own among them
    # (internal #152): a test patches its module's _OPENER.open, which wins over
    # this.
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", _blocked)
    # Without a token the dashboard never builds a Technitium client; a test
    # that wants one calls technitium_fakes.use_token() and installs
    # technitium_fakes.FakeTechnitiumApi. (The null device holds no token.)
    monkeypatch.setenv("TECHNITIUM_API_TOKEN_FILE", os.devnull)
    # The proxy's Restricted Mode addresses (internal #336) are looked up over
    # UDP on a thread: here nothing answers, at once. A test that wants
    # them replaces yt_restricted.ADDRESSES with its own resolver.
    import yt_restricted
    monkeypatch.setattr(yt_restricted, "ADDRESSES", yt_restricted.RestrictedModeAddresses(
        resolve=lambda name: None, start=lambda work: work()))


@pytest.fixture(autouse=True)
def _keep_loaded_folders():
    """A test's temporary integration folder replaces the real folders'
    modules in sys.modules (IntegrationFolders._package); put the real
    ones back after every test, so a later test patches the modules the
    app's routes use, whatever order the tests run in."""
    from integration_folders import IntegrationFolders
    package = IntegrationFolders.PACKAGE
    saved = {name: module for name, module in sys.modules.items()
             if name == package or name.startswith(package + ".")}
    yield
    for name in [n for n in sys.modules if n == package or n.startswith(package + ".")]:
        del sys.modules[name]
    sys.modules.update(saved)


@pytest.fixture(autouse=True)
def forget_missed_series_titles():
    """The Report's missed-title cache is per process; no test inherits another's."""
    from services import report

    report.missed_titles.clear()


@pytest.fixture
def wait_until():
    """Polls `condition()` until it returns something truthy or `timeout`
    expires, and returns its last value. For background-thread tests:
    wait for the Nth tick instead of sleeping a fixed window and hoping N
    ticks landed in it -- a fixed 0.15s window flaked under a loaded
    full-suite run on Linux. A passing test returns as soon as the
    condition holds, so the generous timeout only costs time on a real
    failure."""

    def _wait(condition, timeout=5.0, poll=0.01):
        deadline = time.monotonic() + timeout
        while True:
            result = condition()
            if result or time.monotonic() >= deadline:
                return result
            time.sleep(poll)

    return _wait


@pytest.fixture
def certificate(tmp_path):
    """A self-signed certificate and key in one file, like dashboard.pem.
    Skips the test where the openssl CLI is missing."""
    if shutil.which("openssl") is None:
        pytest.skip("needs the openssl CLI")

    cert, key, pem = tmp_path / "cert.pem", tmp_path / "key.pem", tmp_path / "dashboard.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
         "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=optigate.home",
         "-addext", "subjectAltName=DNS:optigate.home,IP:127.0.0.1"],
        check=True, capture_output=True,
    )
    pem.write_bytes(cert.read_bytes() + key.read_bytes())
    return pem


@pytest.fixture
def conn(monkeypatch, tmp_path):
    """A fresh, isolated SQLite connection (schema applied, no data) per
    test. Monkeypatches db.DB_PATH directly -- db.get_conn() reads that
    module attribute on every call, so this is enough for full isolation
    even though db.py itself is only ever imported once per test session."""
    import db

    db_file = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", db_file)
    connection = db.get_conn()
    db.init_db(connection)
    yield connection
    connection.close()


# ---------------------------------------------------------------------------
# JSON API / SPA host fixtures (the internal planning notes)
# ---------------------------------------------------------------------------

API_ADMIN_USER = "admin"
API_ADMIN_PASSWORD = "testpass123"


@pytest.fixture
def api_app(monkeypatch, tmp_path):
    """A freshly reloaded dashboard app on its own DB, like test_dashboard.py's
    dashboard_app fixture, plus an empty SPA build directory."""
    monkeypatch.setenv("DASHBOARD_USER", API_ADMIN_USER)
    monkeypatch.setenv("DASHBOARD_PASSWORD", API_ADMIN_PASSWORD)
    monkeypatch.delenv("LOCAL_NETWORK", raising=False)

    import db as db_mod
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_path / "api_test.db")

    import dashboard
    importlib.reload(dashboard)
    dashboard.app.testing = True
    dashboard.app.config["OG_SPA_DIST"] = str(tmp_path / "spa_dist")
    return dashboard.app


@pytest.fixture
def api_client(api_app):
    return api_app.test_client()


class ApiSession:
    """A signed-in test client: keeps the session cookie (the Werkzeug test
    client has a cookie jar) and adds the CSRF header and a JSON body to
    every write (the internal planning notes)."""

    def __init__(self, client, csrf_token: str):
        self.client = client
        self.csrf_token = csrf_token

    def get(self, url, **kwargs):
        return self.client.get(url, **kwargs)

    def _write(self, method: str, url: str, json=None, **kwargs):
        headers = {"X-CSRF-Token": self.csrf_token, **kwargs.pop("headers", {})}
        if "data" in kwargs:  # multipart upload
            return getattr(self.client, method)(url, headers=headers, **kwargs)
        return getattr(self.client, method)(url, json={} if json is None else json, headers=headers, **kwargs)

    def post(self, url, json=None, **kwargs):
        return self._write("post", url, json, **kwargs)

    def put(self, url, json=None, **kwargs):
        return self._write("put", url, json, **kwargs)

    def patch(self, url, json=None, **kwargs):
        return self._write("patch", url, json, **kwargs)

    def delete(self, url, **kwargs):
        headers = {"X-CSRF-Token": self.csrf_token, **kwargs.pop("headers", {})}
        return self.client.delete(url, headers=headers, **kwargs)


@pytest.fixture
def signed_in(api_client):
    resp = api_client.post(
        "/api/v1/auth/login", json={"username": API_ADMIN_USER, "password": API_ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.get_json()
    return ApiSession(api_client, resp.get_json()["csrf_token"])
