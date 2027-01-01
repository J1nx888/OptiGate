"""The update notice and Upgrade now (internal #749): dashboard/services/updates.py,
services/release_check.py, webapi/updates.py and update_watch.py. The
dashboard only reads what the host's upgrade service writes and drops a
request file; these tests play the host's part with files in a temp folder."""
from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from http.client import BadStatusLine
from urllib.error import HTTPError, URLError

import pytest

import db
import update_watch
from conftest import API_ADMIN_PASSWORD
from services import updates as updates_service
from services.release_check import GitHubReleases, GitHubRepository, LatestRelease, ReleaseCheckError

API_PASSWORD_FIELD = "admin_password"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeOpener:
    def __init__(self, answer=None, error: Exception | None = None) -> None:
        self.answer = answer
        self.error = error
        self.urls: list[str] = []

    def open(self, request, timeout=None):
        self.urls.append(request.full_url)
        if self.error is not None:
            raise self.error
        return FakeResponse(json.dumps(self.answer).encode())


def _release_answer(tag: str = "v2.0.1", assets=("optigate-2.0.1-unsigned.apk",)) -> dict:
    return {"tag_name": tag, "published_at": "2026-12-20T15:00:00Z", "body": "Fixes Crunchyroll.",
            "html_url": f"https://github.com/J1nx888/OptiGate/releases/tag/{tag}",
            "assets": [{"name": name} for name in assets]}


@pytest.fixture
def host(tmp_path, monkeypatch):
    """The host's two folders, as the upgrade service leaves them after installing 2.0.0."""
    upgrade_dir = tmp_path / "upgrade"
    request_dir = tmp_path / "upgrade-request"
    upgrade_dir.mkdir()
    request_dir.mkdir()
    monkeypatch.setattr(updates_service, "UPGRADE_DIR", upgrade_dir)
    monkeypatch.setattr(updates_service, "REQUEST_DIR", request_dir)
    installed(upgrade_dir, "2.0.0")
    return upgrade_dir, request_dir


def installed(upgrade_dir, version, repository="https://github.com/J1nx888/OptiGate.git") -> None:
    (upgrade_dir / "installed.json").write_text(json.dumps(
        {"version": version, "commit": "c" * 40, "repository": repository}), encoding="utf-8")


def status(upgrade_dir, phase, **extra) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    value = {"request_id": "b" * 32, "action": "upgrade", "from_version": "2.0.0", "to_version": "2.0.1",
             "phase": phase, "detail": "", "log_tail": [], "started_at": now, "updated_at": now, **extra}
    (upgrade_dir / "status.json").write_text(json.dumps(value), encoding="utf-8")


def latest_known(version="2.0.1", has_apk=True) -> None:
    conn = db.get_conn()
    try:
        updates_service.CheckStatus(
            "2026-12-20T16:00:00Z",
            LatestRelease(version, None, "notes", "https://github.com/J1nx888/OptiGate/releases", has_apk), "",
        ).save(conn)
        conn.commit()
    finally:
        conn.close()


# ---- the GitHub answer ----

def test_the_latest_release_is_read_from_github():
    opener = FakeOpener(_release_answer())
    release = GitHubReleases(opener).latest(GitHubRepository("J1nx888", "OptiGate"))
    assert opener.urls == ["https://api.github.com/repos/J1nx888/OptiGate/releases/latest"]
    assert (release.version, release.has_apk, release.notes) == ("2.0.1", True, "Fixes Crunchyroll.")
    assert release.url.startswith("https://github.com/")


def test_a_release_page_that_is_not_on_github_is_not_linked():
    answer = dict(_release_answer(), html_url="javascript:alert(1)")
    assert GitHubReleases(FakeOpener(answer)).latest(GitHubRepository("a", "b")).url == ""


def test_a_release_without_an_apk_says_so():
    release = GitHubReleases(FakeOpener(_release_answer(assets=("models.tar",)))).latest(GitHubRepository("a", "b"))
    assert release.has_apk is False


@pytest.mark.parametrize("opener, message", [
    (FakeOpener(error=HTTPError("u", 404, "nf", {}, None)), "no release"),
    (FakeOpener(error=HTTPError("u", 403, "rl", {}, None)), "HTTP 403"),
    (FakeOpener(error=URLError("down")), "couldn't be reached"),
    (FakeOpener(error=BadStatusLine("garbage")), "couldn't be reached"),
    (FakeOpener({"tag_name": "nightly"}), "isn't a version"),
    (FakeOpener([1]), "wasn't readable"),
], ids=["not-found", "rate-limit", "offline", "not-http", "bad-tag", "not-object"])
def test_a_failed_check_says_why(opener, message):
    with pytest.raises(ReleaseCheckError, match=message):
        GitHubReleases(opener).latest(GitHubRepository("a", "b"))


@pytest.mark.parametrize("origin, expected", [
    ("https://github.com/J1nx888/OptiGate.git", ("J1nx888", "OptiGate")),
    ("https://github.com/J1nx888/OptiGate", ("J1nx888", "OptiGate")),
    ("git@github.com:someone/OptiGate-fork.git", ("someone", "OptiGate-fork")),
    ("https://gitlab.com/a/b.git", None),
    ("https://github.com/a/b/../../c", None),
    ("https://github.com/a/..", None),
], ids=["https", "https-bare", "ssh", "elsewhere", "path", "dots"])
def test_the_repository_comes_from_the_checkouts_origin(origin, expected):
    repository = GitHubRepository.from_origin(origin)
    assert (None if repository is None else (repository.owner, repository.name)) == expected


# ---- the check's schedule ----

def test_the_check_runs_once_a_day_and_records_the_answer(conn, host):
    opener = FakeOpener(_release_answer())
    now = [datetime(2026, 12, 20, 12, tzinfo=timezone.utc)]
    check = updates_service.UpdateCheck(releases=GitHubReleases(opener), clock=lambda: now[0])

    check.run(conn)
    check.run(conn)
    now[0] += updates_service.CHECK_EVERY
    check.run(conn)

    assert len(opener.urls) == 2
    assert updates_service.CheckStatus.load(conn).latest.version == "2.0.1"


def test_nothing_is_asked_while_the_check_is_off_or_on_a_development_checkout(conn, host):
    opener = FakeOpener(_release_answer())
    check = updates_service.UpdateCheck(releases=GitHubReleases(opener))
    db.set_setting(conn, updates_service.ENABLED_SETTING, "0")
    check.run(conn)
    db.set_setting(conn, updates_service.ENABLED_SETTING, "1")
    installed(host[0], None)
    check.run(conn)
    assert opener.urls == []


def test_a_failed_check_is_kept_on_the_card_and_raised(conn, host):
    check = updates_service.UpdateCheck(releases=GitHubReleases(FakeOpener(error=URLError("down"))))
    with pytest.raises(ReleaseCheckError):
        check.run(conn)
    assert "couldn't be reached" in updates_service.CheckStatus.load(conn).error


# ---- the API ----

def test_the_updates_routes_need_a_session(api_client):
    assert api_client.get("/api/v1/updates").status_code == 401
    assert api_client.post("/api/v1/updates/upgrade", json={}).status_code == 401


def test_the_card_before_the_upgrade_service_is_installed(signed_in, tmp_path, monkeypatch):
    monkeypatch.setattr(updates_service, "UPGRADE_DIR", tmp_path / "nothing")
    monkeypatch.setattr(updates_service, "REQUEST_DIR", tmp_path / "nothing-either")
    body = signed_in.get("/api/v1/updates").get_json()
    assert (body["service_installed"], body["installed"], body["update_available"]) == (False, None, False)
    resp = signed_in.post("/api/v1/updates/check", json={})
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (409, "updates.not_installed")


def test_the_card_on_a_development_checkout_offers_no_upgrade(signed_in, host):
    installed(host[0], None)
    latest_known()
    body = signed_in.get("/api/v1/updates").get_json()
    assert body["installed"]["version"] is None and body["update_available"] is False
    resp = signed_in.post("/api/v1/updates/upgrade", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (409, "updates.development")


def test_check_now_answers_at_once(signed_in, host, monkeypatch):
    monkeypatch.setattr(GitHubReleases, "latest", lambda self, repository: LatestRelease(
        "2.0.1", None, "notes", "", True))
    resp = signed_in.post("/api/v1/updates/check", json={})
    assert resp.get_json()["notice"]["code"] == "updates.found"
    body = signed_in.get("/api/v1/updates").get_json()
    assert body["update_available"] is True and body["latest"]["has_apk"] is True
    assert signed_in.get("/api/v1/meta").get_json()["update_available"] == "2.0.1"


def test_a_failed_check_now_is_an_error_with_the_reason(signed_in, host, monkeypatch):
    def offline(self, repository):
        raise ReleaseCheckError("GitHub couldn't be reached: down")

    monkeypatch.setattr(GitHubReleases, "latest", offline)
    resp = signed_in.post("/api/v1/updates/check", json={})
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (502, "updates.check_failed")


def test_a_check_now_that_cant_ask_github_is_an_error_not_the_newest_version(signed_in, host):
    installed(host[0], "2.0.0", "https://gitlab.com/someone/OptiGate.git")
    resp = signed_in.post("/api/v1/updates/check", json={})
    error = resp.get_json().get("error", {})
    assert (resp.status_code, error.get("code")) == (502, "updates.check_failed")
    assert "doesn't come from GitHub" in error["text"]
    assert "doesn't come from GitHub" in signed_in.get("/api/v1/updates").get_json()["check_error"]


def test_the_daily_check_records_code_not_from_github_quietly(conn, host):
    installed(host[0], "2.0.0", "https://gitlab.com/someone/OptiGate.git")
    update_watch.UpdateWatch().cycle(conn)
    assert "doesn't come from GitHub" in updates_service.CheckStatus.load(conn).error
    assert conn.execute("SELECT COUNT(*) FROM system_events").fetchone()[0] == 0


def test_turning_the_check_off_hides_the_banner(signed_in, host):
    latest_known()
    assert signed_in.put("/api/v1/updates/check", json={"enabled": False}).get_json()["notice"]["code"] == \
        "updates.check_off"
    assert signed_in.get("/api/v1/meta").get_json()["update_available"] is None
    assert signed_in.get("/api/v1/updates").get_json()["enabled"] is False


def test_upgrade_now_needs_the_admin_password_and_writes_only_a_request(signed_in, host):
    latest_known()
    wrong = signed_in.post("/api/v1/updates/upgrade", json={API_PASSWORD_FIELD: "not it"})
    assert (wrong.status_code, wrong.get_json()["error"]["code"]) == (403, "updates.wrong_password")
    assert not (host[1] / "request.json").exists()

    resp = signed_in.post("/api/v1/updates/upgrade", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert resp.get_json()["notice"]["code"] == "updates.upgrade_requested"
    request = json.loads((host[1] / "request.json").read_text(encoding="utf-8"))
    assert (request["action"], request["version"], len(request["id"])) == ("upgrade", "2.0.1", 32)

    body = signed_in.get("/api/v1/updates").get_json()
    assert body["busy"] is True
    assert (body["job"]["phase"], body["job"]["to_version"]) == ("queued", "2.0.1")
    assert signed_in.get("/api/v1/meta").get_json()["update_available"] is None
    again = signed_in.post("/api/v1/updates/upgrade", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert (again.status_code, again.get_json()["error"]["code"]) == (409, "updates.busy")

    conn = db.get_conn()
    try:
        messages = [row[0] for row in conn.execute("SELECT message FROM system_events WHERE source = 'updates'")]
    finally:
        conn.close()
    assert any("wrong admin password" in m for m in messages)
    assert any(m.startswith("Upgrading to OptiGate 2.0.1") for m in messages)


def test_upgrade_now_refuses_when_nothing_newer_is_known(signed_in, host):
    latest_known("2.0.0")
    resp = signed_in.post("/api/v1/updates/upgrade", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (409, "updates.none")


def test_the_dashboard_cant_ask_when_the_request_folder_isnt_its_own(signed_in, host, monkeypatch):
    latest_known()
    monkeypatch.setattr(updates_service.HostUpgrade, "can_ask", lambda self: False)
    resp = signed_in.post("/api/v1/updates/upgrade", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (409, "updates.cant_ask")


def test_a_running_upgrade_shows_its_step_and_blocks_another(signed_in, host):
    latest_known()
    status(host[0], "installing", detail="Installing OptiGate 2.0.1.", log_tail=["Building dashboard"])
    body = signed_in.get("/api/v1/updates").get_json()
    assert body["busy"] is True and body["job"]["phase"] == "installing"
    assert body["job"]["log_tail"] == ["Building dashboard"]
    assert body["go_back"] is None


def test_a_step_that_stopped_moving_long_ago_counts_as_failed(signed_in, host):
    old = (datetime.now(timezone.utc) - updates_service.STUCK_AFTER - timedelta(minutes=1)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    status(host[0], "installing", updated_at=old)
    job = signed_in.get("/api/v1/updates").get_json()["job"]
    assert job["phase"] == "failed" and "stopped without finishing" in job["detail"]


def test_go_back_is_offered_only_while_the_host_has_a_copy(signed_in, host):
    status(host[0], "failed", detail="setup.sh stopped with an error (exit 1)")
    no_copy = signed_in.post("/api/v1/updates/go-back", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert (no_copy.status_code, no_copy.get_json()["error"]["code"]) == (409, "updates.no_go_back")

    taken = datetime.now(timezone.utc).replace(microsecond=0)
    (host[0] / "go_back.json").write_text(json.dumps(
        {"to_version": "2.0.0", "from_version": "2.0.1", "taken_at": taken.strftime("%Y-%m-%dT%H:%M:%SZ")}),
        encoding="utf-8")
    assert signed_in.get("/api/v1/updates").get_json()["go_back"]["to_version"] == "2.0.0"
    resp = signed_in.post("/api/v1/updates/go-back", json={API_PASSWORD_FIELD: API_ADMIN_PASSWORD})
    assert resp.get_json()["notice"]["code"] == "updates.go_back_requested"
    request = json.loads((host[1] / "request.json").read_text(encoding="utf-8"))
    assert (request["action"], request["version"]) == ("go_back", None)
    job = signed_in.get("/api/v1/updates").get_json()["job"]
    assert (job["phase"], job["action"], job["to_version"]) == ("queued", "go_back", "2.0.0")


def test_a_copy_older_than_a_week_is_not_offered(host):
    old = datetime.now(timezone.utc) - updates_service.GO_BACK_FOR - timedelta(minutes=1)
    (host[0] / "go_back.json").write_text(json.dumps(
        {"to_version": "2.0.0", "from_version": "2.0.1", "taken_at": old.strftime("%Y-%m-%dT%H:%M:%SZ")}),
        encoding="utf-8")
    assert updates_service.HostUpgrade().go_back() is None
    (host[0] / "go_back.json").write_text(json.dumps({"to_version": "2.0.0", "from_version": "2.0.1"}),
                                          encoding="utf-8")
    assert updates_service.HostUpgrade().go_back() is None


def test_a_failed_daily_check_is_not_a_loop_failure(conn, host):
    watch = update_watch.UpdateWatch(
        check=updates_service.UpdateCheck(releases=GitHubReleases(FakeOpener(error=URLError("down")))))
    watch.cycle(conn)
    assert "couldn't be reached" in updates_service.CheckStatus.load(conn).error


# ---- the Events page ----

def test_each_finished_upgrade_is_recorded_once(conn, host):
    status(host[0], "done", detail="OptiGate 2.0.1 is installed.")
    events = update_watch.JobEvents()
    job = updates_service.HostUpgrade().job(datetime.now(timezone.utc))
    events.record(conn, job)
    events.record(conn, job)
    status(host[0], "failed", request_id="c" * 32, detail="setup.sh stopped with an error (exit 1)")
    events.record(conn, updates_service.HostUpgrade().job(datetime.now(timezone.utc)))
    rows = conn.execute("SELECT severity, message FROM system_events WHERE source = 'updates' ORDER BY id").fetchall()
    assert [tuple(row) for row in rows] == [("info", "Upgraded to OptiGate 2.0.1"),
                                            ("error", "The upgrade to OptiGate 2.0.1 failed")]


def test_a_refused_request_is_recorded_and_the_github_check_still_runs(conn, host):
    status(host[0], "refused", detail="The release isn't signed.")
    opener = FakeOpener(_release_answer())
    watch = update_watch.UpdateWatch(check=updates_service.UpdateCheck(releases=GitHubReleases(opener)))

    watch.cycle(conn)
    watch.cycle(conn)

    rows = conn.execute("SELECT severity, detail FROM system_events WHERE source = 'updates'").fetchall()
    assert [tuple(row) for row in rows] == [("error", "The release isn't signed.")]
    assert len(opener.urls) == 1
