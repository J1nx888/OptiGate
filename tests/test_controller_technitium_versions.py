"""controller/technitium_versions.py and technitium_switch.py: the release
list from GitHub's tags (pairing, the floor, known releases, the schedule)
and the switch relay on a fake versions volume: build and switch requests, the check after a switch,
the switch back, timeouts, rebuilds after an OptiGate update, and the status
the dashboard reads (docs/server/technitium.md, "Technitium versions")."""
from __future__ import annotations

import json
import time

import pytest

import category_fetch
import db
import dns_layout
import dns_versions
import technitium_switch as ts
import technitium_versions as tv
from dns_versions import BUNDLED, Version, VersionRequest
from technitium_client import TechnitiumError

KNOWN_SHA = "928f1fe28241395a6f527aa2f1921293b78fcb5b69e7e7c74f889aadd85055f3"
SERVER_1560 = "70495af5b3caddb1244c2608514987b1622b1594"
LIBRARY_1560 = "a3d0ad691707094b766269f2d122b257f160819f"
BUILD_ID = "c" * 64
APP_SHA = "1" * 64
PLUGIN_SHA = "2" * 64
RUNTIMES = ["Microsoft.AspNetCore.App 10.0.2", "Microsoft.NETCore.App 10.0.2"]
NEEDS = "Microsoft.NETCore.App/10.0.0 Microsoft.AspNetCore.App/10.0.0"


def _known() -> tv.KnownReleases:
    return tv.KnownReleases.load()  # technitium/versions.json in the checkout


def _tags(*names: str, sha: str = "3") -> str:
    return json.dumps([{"name": name, "commit": {"sha": sha * 40}} for name in names])


class FakeGitHub:
    """Answers TagSource's URLs from {repo: [page bodies]} and records each URL."""

    def __init__(self, pages: dict[str, list[str]], fail: Exception | None = None) -> None:
        self.pages = pages
        self.fail = fail
        self.urls: list[str] = []

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if self.fail is not None:
            raise self.fail
        repo = url.split("/repos/TechnitiumSoftware/")[1].split("/")[0]
        page = int(url.rsplit("page=", 1)[1])
        pages = self.pages.get(repo, [])
        return pages[page - 1] if page <= len(pages) else "[]"


class FakeCheck:
    """PostSwitchCheck's answers, in order; None once they run out."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)

    def problem(self, since: str | None = None) -> str | None:
        self.since = since
        return self.problems.pop(0) if self.problems else None


class FakeClient:
    def __init__(self, settings: dict | None = None, error: Exception | None = None) -> None:
        self.settings = settings
        self.error = error

    def get_settings(self) -> dict:
        if self.error is not None:
            raise self.error
        return dict(self.settings)


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def volume(tmp_path):
    root = tmp_path / "versions"
    for name in ("requests", "state", "status", "dns/plugins"):
        (root / name).mkdir(parents=True)
    return root


def _write(root, relative: str, value) -> None:
    text = json.dumps(value) if isinstance(value, dict) else value
    (root / relative).write_text(text + "\n", encoding="utf-8")


def _running(root, version: str = BUNDLED, runtime=RUNTIMES) -> None:
    _write(root, "state/running.json", {"version": version, "bundled_version": "15.6.0", "plugin_build_id": BUILD_ID,
                                         "started_at": "2026-10-09T12:00:00Z", "runtime": runtime})


def _builder(root, build_id: str = BUILD_ID) -> None:
    _write(root, "status/builder.json", {"plugin_build_id": build_id, "sdk": "10.0.100",
                                          "started_at": "2026-10-09T12:00:00Z"})


def _ready(root, job_id: str, version: str = "16.0.0", **over) -> None:
    status = {"id": job_id, "version": version, "state": "ready", "detail": "Built.", "source": "archive",
              "trust": "first_use", "archive_sha256": "4" * 64, "server_commit": None, "library_commit": None,
              "runtime": NEEDS, "app_sha256": APP_SHA, "plugin_sha256": PLUGIN_SHA, "plugin_build_id": BUILD_ID,
              "log_tail": ["line"], "updated_at": "2026-10-09T12:01:00Z"}
    status.update(over)
    _write(root, "status/build.json", status)


def _switched(root, switch_id: str, version: str, state: str = "running", detail: str = "Done.",
              running: str | None = None) -> None:
    _write(root, "state/switch.json", {"id": switch_id, "version": version, "state": state, "detail": detail,
                                        "running": running or version, "previous": BUNDLED, "snapshot": "/x.tar",
                                        "updated_at": "2026-10-09T12:02:00Z"})


def _request(root, name: str) -> dict:
    return json.loads((root / "requests" / f"{name}.json").read_text(encoding="utf-8"))


def _switcher(conn, root, check: FakeCheck | None = None, clock: Clock | None = None) -> ts.VersionSwitcher:
    return ts.VersionSwitcher(conn, ts.VersionsVolume(str(root)), check or FakeCheck([]), ts.VersionEvents(conn),
                              clock or Clock())


def _job(conn) -> dict:
    return dns_versions.STATUS.load(conn)["job"]


def _events(conn) -> list[tuple[str, str]]:
    return [(row["severity"], row["message"]) for row in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = 'dns_version' ORDER BY id")]


# ---- the list ----

def test_the_list_pairs_tags_from_the_floor_up_newest_first(conn):
    github = FakeGitHub({
        "DnsServer": [json.dumps([
            {"name": "v16.1.0", "commit": {"sha": "a" * 40}},
            {"name": "v16.0.0", "commit": {"sha": "b" * 40}},
            {"name": "v15.6.0", "commit": {"sha": SERVER_1560}},
            {"name": "v15.5.1", "commit": {"sha": "c" * 40}},
            {"name": "v13.4", "commit": {"sha": "d" * 40}},
            {"name": "nightly", "commit": {"sha": "e" * 40}},
            {"name": "v17.0.0", "commit": {"sha": "short"}},
        ])],
        "TechnitiumLibrary": [json.dumps([
            {"name": "dns-server-v16.0.0", "commit": {"sha": "f" * 40}},
            {"name": "dns-server-v15.6.0", "commit": {"sha": LIBRARY_1560}},
            {"name": "dns-server-v15.5.1", "commit": {"sha": "9" * 40}},
        ])],
    })
    assert tv.VersionCatalog(conn, tv.TagSource(github), _known()).refresh() is True
    catalog = dns_versions.CATALOG.load(conn)
    assert (catalog["bundled"], catalog["floor"]) == ("15.6.0", "15.6.0")
    assert catalog["versions"] == [
        {"version": "16.0.0", "server_commit": "b" * 40, "library_commit": "f" * 40, "archive_sha256": None,
         "known": False, "problem": None},
        {"version": "15.6.0", "server_commit": SERVER_1560, "library_commit": LIBRARY_1560, "archive_sha256": KNOWN_SHA,
         "known": True, "problem": None},
    ]
    assert db.get_setting(conn, dns_versions.CHECKED_AT_SETTING).endswith("Z")
    assert db.get_setting(conn, dns_versions.CHECK_ERROR_SETTING) == ""


def test_a_known_release_whose_tags_moved_is_marked_and_keeps_its_known_values(conn):
    github = FakeGitHub({"DnsServer": [_tags("v15.6.0", sha="a")], "TechnitiumLibrary": [_tags("dns-server-v15.6.0", sha="b")]})
    tv.VersionCatalog(conn, tv.TagSource(github), _known()).refresh()
    entry = dns_versions.CATALOG.load(conn)["versions"][0]
    assert (entry["problem"], entry["server_commit"], entry["archive_sha256"]) == ("tag_moved", SERVER_1560, KNOWN_SHA)


def test_tags_are_read_page_by_page_until_a_short_page():
    full = json.dumps([{"name": f"v16.0.{n}", "commit": {"sha": "a" * 40}} for n in range(100)])
    github = FakeGitHub({"DnsServer": [full, _tags("v15.6.0")]})
    assert len(tv.TagSource(github).tags("DnsServer")) == 101
    assert [url.rsplit("page=", 1)[1] for url in github.urls] == ["1", "2"]
    assert github.urls[0].startswith("https://api.github.com/repos/TechnitiumSoftware/DnsServer/tags?per_page=100")


def test_a_failed_check_keeps_the_list_and_says_why(conn):
    tv.VersionCatalog(conn, tv.TagSource(FakeGitHub({})), _known()).ensure()
    before = dns_versions.CATALOG.load(conn)
    refused = FakeGitHub({}, fail=category_fetch.CategoryFetchError("HTTP 403 fetching https://api.github.com/x"))
    assert tv.VersionCatalog(conn, tv.TagSource(refused), _known()).refresh() is False
    assert dns_versions.CATALOG.load(conn) == before
    assert db.get_setting(conn, dns_versions.CHECK_ERROR_SETTING) == "HTTP 403 fetching https://api.github.com/x"
    assert db.get_setting(conn, dns_versions.CHECKED_AT_SETTING) is None
    assert tv.VersionCatalog(conn, tv.TagSource(lambda url: "<html>"), _known()).refresh() is False
    assert "didn't answer JSON" in db.get_setting(conn, dns_versions.CHECK_ERROR_SETTING)


def test_the_known_releases_are_listed_before_the_first_check_and_after_an_update(conn):
    tv.VersionCatalog(conn, tv.TagSource(FakeGitHub({})), _known()).ensure()
    assert [entry["version"] for entry in dns_versions.CATALOG.load(conn)["versions"]] == ["15.6.0"]
    dns_versions.CATALOG.save(conn, {"versions": [
        {"version": "16.0.0", "server_commit": "b" * 40, "library_commit": "f" * 40, "known": False, "problem": None},
    ]})
    tv.VersionCatalog(conn, tv.TagSource(FakeGitHub({})), _known()).ensure()
    assert [entry["version"] for entry in dns_versions.CATALOG.load(conn)["versions"]] == ["16.0.0", "15.6.0"]


def test_the_schedule_checks_daily_retries_hourly_and_answers_check_now(conn):
    db.set_setting(conn, dns_versions.CHECK_REQUESTED_SETTING, "2026-10-08T09:00:00Z")  # pressed before a restart
    clock = Clock()
    schedule = tv.CatalogSchedule(conn, clock=clock)
    assert schedule.due()                    # never checked
    schedule.ran()                           # ... and that check failed
    clock.now += 1800
    assert not schedule.due()                # failures are retried hourly
    clock.now += 1801
    assert schedule.due()
    db.set_setting(conn, dns_versions.CHECKED_AT_SETTING, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(clock.now)))
    schedule.ran()
    clock.now += 3601
    assert not schedule.due()                # checked an hour ago
    db.set_setting(conn, dns_versions.CHECK_REQUESTED_SETTING, "2026-10-09T12:00:00Z")
    assert schedule.due()                    # Check for versions
    schedule.ran()
    assert not schedule.due()
    clock.now += 86400
    assert schedule.due()                    # a day after the last good check


def test_the_repositorys_known_releases_are_well_formed():
    known = _known()
    assert (str(known.bundled), str(known.floor)) == ("15.6.0", "15.6.0")
    release = known.get(Version(15, 6, 0))
    assert (release.archive_sha256, release.server_commit, release.library_commit) == (KNOWN_SHA, SERVER_1560, LIBRARY_1560)
    with pytest.raises(ValueError):
        tv.KnownReleases(Version(15, 5, 0), Version(15, 6, 0), ())


# ---- switches ----

def test_a_request_is_built_switched_and_kept_once_the_check_passes(conn, volume):
    github = FakeGitHub({"DnsServer": [_tags("v16.0.0", sha="b")], "TechnitiumLibrary": [_tags("dns-server-v16.0.0", sha="f")]})
    tv.VersionCatalog(conn, tv.TagSource(github), _known()).refresh()
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    switcher = _switcher(conn, volume, FakeCheck(["Technitium doesn't hold OptiGate's settings yet (logQueries)"]))

    switcher.tick()
    assert _request(volume, "build") == {"id": request.id, "version": "16.0.0", "from_source": False,
                                          "archive_sha256": None, "server_commit": "b" * 40,
                                          "library_commit": "f" * 40}
    assert _job(conn)["phase"] == "building"

    _ready(volume, request.id)
    switcher.tick()
    assert _request(volume, "switch") == {"id": request.id, "version": "16.0.0", "app_sha256": APP_SHA,
                                           "plugin_sha256": PLUGIN_SHA}
    assert dns_versions.HASHES.load(conn)["16.0.0"]["archive_sha256"] == "4" * 64

    _switched(volume, request.id, "16.0.0")
    _running(volume, "16.0.0")
    switcher.tick()
    assert _job(conn)["phase"] == "verifying"
    switcher.tick()
    assert _job(conn)["phase"] == "verifying" and "logQueries" in _job(conn)["detail"]
    switcher.tick()
    assert _job(conn)["phase"] == "done"
    assert [severity for severity, _ in _events(conn)] == ["info", "info", "info"]
    assert "checksum trusted on its first download" in _events(conn)[1][1]


def test_the_bundled_version_needs_no_build(conn, volume):
    _running(volume, "16.0.0")
    request = VersionRequest.new(BUNDLED, "admin")
    request.save(conn)
    _switcher(conn, volume).tick()
    assert _request(volume, "switch") == {"id": request.id, "version": BUNDLED}
    assert not (volume / "requests/build.json").exists()


def test_a_missing_builder_or_one_with_other_sources_fails_the_job(conn, volume):
    _running(volume)
    VersionRequest.new("16.0.0", "admin").save(conn)
    _switcher(conn, volume).tick()
    assert _job(conn)["phase"] == "failed" and "isn't running" in _job(conn)["detail"]
    _builder(volume, build_id="d" * 64)
    VersionRequest.new("16.0.0", "admin").save(conn)
    _switcher(conn, volume).tick()
    assert _job(conn)["phase"] == "failed" and "different OptiGate DNS App sources" in _job(conn)["detail"]
    assert not (volume / "requests/build.json").exists()


def test_a_build_needing_a_newer_dotnet_is_refused_before_any_switch(conn, volume):
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("17.0.0", "admin")
    request.save(conn)
    switcher = _switcher(conn, volume)
    switcher.tick()
    _ready(volume, request.id, "17.0.0", runtime="Microsoft.AspNetCore.App/11.0.0")
    switcher.tick()
    detail = _job(conn)["detail"]
    assert _job(conn)["phase"] == "failed"
    assert "needs .NET Microsoft.AspNetCore.App 11.0.0" in detail and "update OptiGate first" in detail
    assert not (volume / "requests/switch.json").exists()


def test_a_first_download_checksum_is_recorded_and_sent_with_later_builds(conn, volume):
    _running(volume)
    _builder(volume)
    first = VersionRequest.new("16.0.0", "admin")
    first.save(conn)
    switcher = _switcher(conn, volume)
    switcher.tick()
    _ready(volume, first.id, archive_sha256="5" * 64)
    switcher.tick()
    _switched(volume, first.id, "16.0.0", state="rolled_back", detail="It failed.", running=BUNDLED)
    switcher.tick()
    assert _job(conn)["phase"] == "rolled_back"
    second = VersionRequest.new("16.0.0", "admin", from_source=True)
    second.save(conn)
    switcher.tick()
    assert (_request(volume, "build")["archive_sha256"], _request(volume, "build")["from_source"]) == ("5" * 64, True)
    assert dns_versions.HASHES.load(conn)["16.0.0"]["archive_sha256"] == "5" * 64
    assert "Technitium 16.0.0 (from source) was requested" in _events(conn)[-1][1]


def test_a_version_failing_the_check_for_two_minutes_is_switched_back(conn, volume):
    _running(volume)
    _builder(volume)
    _write(volume, "state/previous", BUNDLED)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    clock = Clock()
    switcher = _switcher(conn, volume, FakeCheck(["Technitium's API: invalid-token"] * 10), clock)
    switcher.tick()
    _ready(volume, request.id)
    switcher.tick()
    _switched(volume, request.id, "16.0.0")
    _running(volume, "16.0.0")
    switcher.tick()                          # verifying
    switcher.tick()                          # the first failed check
    clock.now += 121
    switcher.tick()                          # still failing two minutes later: back
    back = _request(volume, "switch")
    assert back["version"] == BUNDLED and back["id"] != request.id and "app_sha256" not in back
    assert _job(conn)["phase"] == "switching_back"
    _switched(volume, back["id"], BUNDLED)
    _running(volume, BUNDLED)
    switcher.tick()
    job = _job(conn)
    assert job["phase"] == "rolled_back"
    assert "invalid-token" in job["detail"] and "the bundled Technitium runs again" in job["detail"]
    assert any(severity == "error" and "switching back to the bundled Technitium" in message
               for severity, message in _events(conn))


def test_an_entrypoint_rollback_ends_the_job_with_its_reason(conn, volume):
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    switcher = _switcher(conn, volume)
    switcher.tick()
    _ready(volume, request.id)
    switcher.tick()
    reason = "Technitium 16.0.0 failed its start-up check; the bundled Technitium runs again."
    _switched(volume, request.id, "16.0.0", state="rolled_back", detail=reason, running=BUNDLED)
    switcher.tick()
    assert _job(conn)["phase"] == "rolled_back"
    assert _events(conn)[-1] == ("error", f"Technitium 16.0.0 didn't start: {reason}")


def test_requests_nobody_takes_time_out_and_are_withdrawn(conn, volume):
    _running(volume, "16.0.0")
    _builder(volume)
    VersionRequest.new("16.1.0", "admin").save(conn)
    clock = Clock()
    switcher = _switcher(conn, volume, clock=clock)
    switcher.tick()
    assert (volume / "requests/build.json").exists()
    clock.now += 121
    switcher.tick()
    assert _job(conn)["phase"] == "failed" and "didn't start the build" in _job(conn)["detail"]
    assert not (volume / "requests/build.json").exists()
    VersionRequest.new(BUNDLED, "admin").save(conn)
    switcher.tick()
    clock.now += 91
    switcher.tick()
    assert _job(conn)["phase"] == "failed" and "didn't take the switch" in _job(conn)["detail"]
    assert not (volume / "requests/switch.json").exists()


def test_an_update_that_needs_a_plugin_rebuild_starts_one_controller_job(conn, volume):
    _running(volume)
    _builder(volume)
    _switched(volume, "e" * 32, "16.0.0", state="needs_build", detail="OptiGate was updated.", running=BUNDLED)
    (volume / "dns/16.0.0").mkdir()
    _write(volume, "dns/16.0.0/.optigate.json", {"version": "16.0.0", "source": "source", "trust": "tags"})
    switcher = _switcher(conn, volume)
    switcher.tick()
    job = _job(conn)
    assert (job["version"], job["by"], job["reason"], job["phase"]) == ("16.0.0", "controller", "needs_build", "building")
    assert _request(volume, "build")["from_source"] is True, "rebuilt the way its build was made"
    _write(volume, "status/build.json", {"id": job["id"], "version": "16.0.0", "state": "failed",
                                          "detail": "No network.", "log_tail": []})
    switcher.tick()
    switcher.tick()
    switcher.tick()
    assert (_job(conn)["id"], _job(conn)["phase"]) == (job["id"], "failed")


def test_a_new_request_waits_for_the_job_that_runs(conn, volume):
    _running(volume)
    _builder(volume)
    first = VersionRequest.new("16.0.0", "admin")
    first.save(conn)
    switcher = _switcher(conn, volume)
    switcher.tick()
    second = VersionRequest.new("16.1.0", "admin")
    second.save(conn)
    switcher.tick()
    assert _job(conn)["id"] == first.id
    _write(volume, "status/build.json", {"id": first.id, "version": "16.0.0", "state": "failed", "detail": "x",
                                          "log_tail": []})
    switcher.tick()
    switcher.tick()
    assert _job(conn)["id"] == second.id


def test_the_mirror_shows_what_the_volume_reports(conn, volume):
    _running(volume, "16.0.0")
    _builder(volume)
    _write(volume, "state/current", "16.0.0")
    _write(volume, "state/previous", BUNDLED)
    _switched(volume, "f" * 32, "16.0.0")
    (volume / "dns/16.0.0").mkdir()
    _write(volume, "dns/16.0.0/.optigate.json", {"version": "16.0.0", "source": "archive", "trust": "known",
                                                  "archive_sha256": "6" * 64, "runtime": NEEDS,
                                                  "built_at": "2026-10-09T12:00:00Z", "tree_sha256": "7" * 64})
    (volume / f"dns/plugins/16.0.0/{BUILD_ID}").mkdir(parents=True)
    _write(volume, f"dns/plugins/16.0.0/{BUILD_ID}/.optigate.json", {"plugin_build_id": BUILD_ID})
    _switcher(conn, volume).tick()
    status = dns_versions.STATUS.load(conn)
    assert (status["selected"], status["previous"], status["running"]["version"]) == ("16.0.0", BUNDLED, "16.0.0")
    assert status["last_switch"]["state"] == "running" and "snapshot" not in status["last_switch"]
    assert status["builds"] == [{"version": "16.0.0", "source": "archive", "trust": "known",
                                 "archive_sha256": "6" * 64, "runtime": NEEDS, "built_at": "2026-10-09T12:00:00Z",
                                 "plugin_build_ids": [BUILD_ID]}]
    assert _events(conn) == []


def test_a_rollback_no_job_asked_for_is_one_event(conn, volume):
    _running(volume)
    reason = "Technitium 16.0.0 failed its start-up check 2 times in a row; bundled runs again."
    _switched(volume, "a" * 32, "16.0.0", state="rolled_back", detail=reason, running=BUNDLED)
    switcher = _switcher(conn, volume)
    switcher.tick()
    switcher.tick()
    assert _events(conn) == [("error", f"Technitium's container: {reason}")]
    assert dns_versions.STATUS.load(conn)["handled_switch_id"] == "a" * 32


def test_a_restarted_controller_carries_on_with_the_job_it_had(conn, volume):
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    _switcher(conn, volume).tick()
    assert _job(conn)["phase"] == "building"

    _ready(volume, request.id)
    _switcher(conn, volume).tick()
    assert (_job(conn)["id"], _job(conn)["phase"]) == (request.id, "switching")

    _switched(volume, request.id, "16.0.0")
    _running(volume, "16.0.0")
    _switcher(conn, volume).tick()
    _switcher(conn, volume).tick()
    assert (_job(conn)["id"], _job(conn)["phase"]) == (request.id, "done")
    _switcher(conn, volume).tick()
    assert (_job(conn)["id"], _job(conn)["phase"]) == (request.id, "done"), "the request isn't taken twice"


class FullVolume(ts.VersionsVolume):
    """A volume whose first request write fails."""

    def __init__(self, root: str) -> None:
        super().__init__(root)
        self.failures = 1

    def request(self, name: str, body: dict) -> None:
        if self.failures:
            self.failures -= 1
            raise OSError("No space left on device")
        super().request(name, body)


def test_a_taken_request_keeps_its_job_when_a_step_raises(conn, volume):
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    switcher = ts.VersionSwitcher(conn, FullVolume(str(volume)), FakeCheck([]), ts.VersionEvents(conn), Clock())
    with pytest.raises(OSError):
        switcher.tick()
    assert (_job(conn)["id"], _job(conn)["phase"]) == (request.id, "queued")
    assert dns_versions.STATUS.load(conn)["taken_request_id"] == request.id
    switcher.tick()
    assert _job(conn)["phase"] == "building" and _request(volume, "build")["id"] == request.id


def test_each_phase_waits_from_when_it_began(conn, volume):
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    clock = Clock()
    switcher = _switcher(conn, volume, clock=clock)
    switcher.tick()
    assert switcher.busy()
    clock.now += ts.BuildStage.PICKUP_SECONDS - 1
    _ready(volume, request.id)
    switcher.tick()
    clock.now += ts.SwitchStage.PICKUP_SECONDS - 1
    switcher.tick()
    assert _job(conn)["phase"] == "switching"
    clock.now += 2
    switcher.tick()
    assert _job(conn)["phase"] == "failed" and "didn't take the switch" in _job(conn)["detail"]
    assert not switcher.busy()


def test_a_switch_no_job_asked_for_is_reported_when_it_ends(conn, volume):
    """Seen first while it runs (VM step 7): its rollback is still one event."""
    _running(volume)
    _switched(volume, "a" * 32, "99.0.0", state="switching", detail="Starting.", running=BUNDLED)
    switcher = _switcher(conn, volume)
    switcher.tick()
    reason = "Technitium 99.0.0 failed its start-up check; bundled runs again."
    _switched(volume, "a" * 32, "99.0.0", state="rolled_back", detail=reason, running=BUNDLED)
    switcher.tick()
    switcher.tick()
    assert _events(conn) == [("error", f"Technitium's container: {reason}")]


# ---- the runtime rule and the check after a switch ----

def test_the_runtime_rule_is_the_entrypoints():
    check = ts.RuntimeCheck(RUNTIMES)
    assert check.missing(NEEDS) is None
    assert check.missing("Microsoft.AspNetCore.App/10.0.1") is None
    assert check.missing("Microsoft.AspNetCore.App/10.1.0") == "Microsoft.AspNetCore.App 10.1.0"
    assert check.missing("Microsoft.AspNetCore.App/11.0.0") == "Microsoft.AspNetCore.App 11.0.0"
    assert check.missing("Microsoft.AspNetCore.App/9.0.0") == "Microsoft.AspNetCore.App 9.0.0"
    assert check.missing("") == "an unknown runtime"
    assert ts.RuntimeCheck(None).missing(NEEDS) == "Microsoft.NETCore.App 10.0.0"


def test_the_check_after_a_switch_needs_the_api_the_settings_and_a_reporting_plugin(conn, tmp_path):
    import technitium_sync
    from dns_resolver import ResolverSettings

    desired = technitium_sync.DesiredTechnitiumSettings(ResolverSettings.load(conn), technitium_sync.TechnitiumPorts(5356, 5380)).params()
    dns_dir = tmp_path / "dns"
    dns_dir.mkdir()

    def problem(client: FakeClient) -> str | None:
        return ts.PostSwitchCheck(conn, client, 5356, 5380, str(dns_dir)).problem()

    refused = FakeClient(error=TechnitiumError("/api/settings/get: invalid-token: bad token", "invalid-token"))
    assert problem(refused) == "Technitium's API: /api/settings/get: invalid-token: bad token"
    assert problem(FakeClient({**desired, "logQueries": True})) == "Technitium doesn't hold OptiGate's settings yet (logQueries)"
    assert problem(FakeClient(desired)) == "the DNS server check reports status_missing"
    (dns_dir / dns_layout.POLICY_FILE).write_text("{}", encoding="utf-8")
    db.set_setting(conn, dns_layout.POLICY_VERSION_SETTING, "a" * 64)
    (dns_dir / dns_layout.STATUS_FILE).write_text(json.dumps({
        "schema": 1, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "policy_version": "a" * 64,
        "started_at": "2026-10-09T12:00:05Z",
    }), encoding="utf-8")
    assert problem(FakeClient(desired)) is None
    # The previous server's status.json is still fresh just after a switch: it must come from this start.
    check = ts.PostSwitchCheck(conn, FakeClient(desired), 5356, 5380, str(dns_dir))
    assert check.problem("2026-10-09T12:00:00Z") is None
    assert check.problem("2026-10-09T12:01:00Z") == "the OptiGate DNS App hasn't reported since Technitium started"


# ---- the controller's flags ----

def test_main_starts_the_loop_only_with_the_volume_mounted_and_not_switched_off(monkeypatch, tmp_path):
    import main as controller_main

    def run_main(*flags: str) -> dict:
        captured: dict = {}

        class FakeLoop:
            def __init__(self, options, provider, health_conn, policy_conn):
                captured.update(vars(options))
                health_conn.close()

            def run(self):
                pass

        monkeypatch.setattr(controller_main, "ControlLoop", FakeLoop)
        assert controller_main.main([
            f"--db-path={db.DB_PATH}", "--gateway-ip=192.0.2.1", "--gateway-mac=aa:bb:cc:dd:ee:01", *flags,
        ]) == 0
        return captured

    mounted = tmp_path / "versions"
    mounted.mkdir()
    assert run_main(f"--technitium-versions-dir={mounted}")["versions_dir"] == str(mounted)
    assert run_main(f"--technitium-versions-dir={tmp_path / 'absent'}")["versions_dir"] is None
    assert run_main(f"--technitium-versions-dir={mounted}", "--no-technitium-versions")["versions_dir"] is None


def test_the_check_is_asked_about_this_start(conn, volume):
    _running(volume)
    _builder(volume)
    request = VersionRequest.new("16.0.0", "admin")
    request.save(conn)
    check = FakeCheck([])
    switcher = _switcher(conn, volume, check)
    switcher.tick()
    _ready(volume, request.id)
    switcher.tick()
    _switched(volume, request.id, "16.0.0")
    _running(volume, "16.0.0")
    switcher.tick()
    switcher.tick()
    assert (_job(conn)["phase"], check.since) == ("done", "2026-10-09T12:00:00Z")


def test_a_switch_that_ends_after_the_timeout_is_still_checked(conn, volume):
    _running(volume, "16.0.0")
    request = VersionRequest.new(BUNDLED, "admin")
    request.save(conn)
    clock = Clock()
    switcher = _switcher(conn, volume, FakeCheck([]), clock)
    switcher.tick()
    _switched(volume, request.id, BUNDLED, state="switching", detail="Starting.", running="16.0.0")
    switcher.tick()
    clock.now += 361
    switcher.tick()
    assert _job(conn)["phase"] == "failed" and "longer than 6 minutes" in _job(conn)["detail"]
    _switched(volume, request.id, BUNDLED)
    _running(volume, BUNDLED)
    switcher.tick()
    switcher.tick()
    assert (_job(conn)["phase"], _job(conn)["detail"]) == ("done", "The bundled Technitium runs.")
    assert any("after OptiGate stopped waiting" in message for _, message in _events(conn))
    messages = [message for _, message in _events(conn)]
    assert any(message.startswith("The bundled Technitium was requested") for message in messages)
    assert not any("Technitium the bundled" in message for message in messages), messages
