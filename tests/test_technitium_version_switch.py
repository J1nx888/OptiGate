"""technitium/entrypoint.sh's Technitium versions (docs/server/technitium.md,
"Technitium versions"): what a start runs, sealing against the recorded
hashes, the runtime check, the start-up guard, a whole switch with its
rollback and a docker stop, and the /etc/dns snapshots. The script runs under
sh with stub dotnet and dig in a temporary tree (Linux only: GNU find, sort -z,
tar and /proc)."""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
ENTRYPOINT = REPO / "technitium" / "entrypoint.sh"
BUILD_ID = "b" * 64
RUNTIMES = ("Microsoft.AspNetCore.App 10.0.2 [/usr/share/dotnet/shared/Microsoft.AspNetCore.App]\n"
            "Microsoft.NETCore.App 10.0.2 [/usr/share/dotnet/shared/Microsoft.NETCore.App]\n")
RUNTIMECONFIG = ('{"runtimeOptions": {"tfm": "net10.0", "frameworks": [{"name": "Microsoft.NETCore.App", '
                 '"version": "%s"}, {"name": "Microsoft.AspNetCore.App", "version": "%s"}]}}\n')

pytestmark = pytest.mark.skipif(sys.platform != "linux" or shutil.which("sh") is None, reason="needs Linux and sh")

# Runs before each test body: the script's functions, its paths moved into the tree.
PRELUDE = r'''set -eu
T=$1
export STUB_DIR="$T/stub"
export PATH="$T/bin:$PATH"
OG_ENTRYPOINT_LIB=1
OG_ENTRYPOINT_LIB_DIR=$(dirname "$ENTRYPOINT")/lib
. "$ENTRYPOINT"
VERSIONS=$T/versions; STATE=$VERSIONS/state; REQUESTS=$VERSIONS/requests; ACTIVE=$VERSIONS/active; BACKUPS=$VERSIONS/backups
CONFIG=$T/etc; DOTNET=$T/bin/dotnet; PLUGIN_DIR=$CONFIG/apps/OptiGate
BUNDLED_APP=$T/bundled/DnsServerApp.dll; BUNDLED_PLUGIN=$T/bundled-plugin; APP=$BUNDLED_APP; PLUGIN_SOURCE=$BUNDLED_PLUGIN
SWITCH_FLAG=$T/switch-flag; WATCHDOG_FLAG=$T/watchdog-flag
ROOT_OWNER=$(id -u):$(id -g); BUNDLED_VERSION=15.6.0
WATCHDOG_GRACE_SECONDS=5; WATCHDOG_INTERVAL_SECONDS=1; WATCHDOG_KILL_SECONDS=3
'''

DOTNET = r'''#!/bin/sh
if [ "$1" = --list-runtimes ]; then cat "$STUB_DIR/runtimes"; exit 0; fi
printf '%s\n' "$1" > "$STUB_DIR/started"
case "$1" in *16.1.0*) echo changed > "$STUB_DIR/../etc/changed-by-16.1.0" ;; esac
trap 'rm -f "$STUB_DIR/started"; exit 0' TERM INT
while :; do sleep 1; done
'''

DIG = r'''#!/bin/sh
app=$(cat "$STUB_DIR/started" 2>/dev/null || true)
[ -n "$app" ] || exit 9
case "$app" in *16.1.0*) echo ';; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1'; exit 0 ;; esac
echo 'optigate-probe.home.arpa. 0 IN TXT "policy=none"'
'''


@pytest.fixture
def tree(tmp_path):
    for name in ("bin", "stub", "etc", "bundled", "bundled-plugin", "versions/state", "versions/requests",
                 "versions/active", "versions/backups", "versions/dns/plugins"):
        (tmp_path / name).mkdir(parents=True)
    for name, text in (("dotnet", DOTNET), ("dig", DIG)):
        (tmp_path / "bin" / name).write_text(text, encoding="utf-8")
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "stub/runtimes").write_text(RUNTIMES, encoding="utf-8")
    (tmp_path / "bundled/DnsServerApp.dll").write_text("bundled", encoding="utf-8")
    for name in ("OptiGate.Dns.App.dll", "OptiGate.Dns.App.deps.json"):
        (tmp_path / "bundled-plugin" / name).write_text(f"bundled {name}", encoding="utf-8")
    (tmp_path / "bundled-plugin/.build-id").write_text(BUILD_ID + "\n", encoding="utf-8")
    (tmp_path / "etc/dns.config").write_text("config before", encoding="utf-8")
    return tmp_path


def _sh(tree: Path, body: str) -> subprocess.CompletedProcess:
    (tree / "run.sh").write_text(PRELUDE + body + "\n", encoding="utf-8")
    result = subprocess.run(["sh", str(tree / "run.sh"), str(tree)], capture_output=True, text=True,
                            env=dict(os.environ, ENTRYPOINT=str(ENTRYPOINT)), timeout=60)
    assert result.returncode == 0, result.stderr
    return result


def _build(tree: Path, version: str, runtime: str = "10.0.0") -> tuple[str, str]:
    """A finished build of `version` as technitium-builder leaves it; returns its two tree hashes."""
    app = tree / "versions/dns" / version
    (app / "www").mkdir(parents=True)
    (app / "DnsServerApp.dll").write_text(f"server {version}", encoding="utf-8")
    (app / "DnsServerApp.runtimeconfig.json").write_text(RUNTIMECONFIG % (runtime, runtime), encoding="utf-8")
    (app / "www/index.html").write_text("console", encoding="utf-8")
    plugin = tree / "versions/dns/plugins" / version / BUILD_ID
    plugin.mkdir(parents=True)
    for name in ("OptiGate.Dns.App.dll", "OptiGate.Dns.App.deps.json", "OptiGate.Dns.Core.dll", "dnsApp.config"):
        (plugin / name).write_text(f"{version} {name}", encoding="utf-8")
    hashes = _sh(tree, f'tree_sha256 "$VERSIONS/dns/{version}"; tree_sha256 "$VERSIONS/dns/plugins/{version}/{BUILD_ID}"')
    app_sha, plugin_sha = hashes.stdout.split()
    return app_sha, plugin_sha


def _request(tree: Path, request_id: str, version: str, hashes: tuple[str, str] | None = None) -> None:
    body = {"id": request_id, "version": version}
    if hashes:
        body.update(app_sha256=hashes[0], plugin_sha256=hashes[1])
    (tree / "versions/requests/switch.json").write_text(json.dumps(body, sort_keys=True) + "\n", encoding="utf-8")


def _switch(tree: Path) -> dict:
    return json.loads((tree / "versions/state/switch.json").read_text(encoding="utf-8"))


def _state(tree: Path, name: str) -> str:
    return (tree / "versions/state" / name).read_text(encoding="utf-8").strip()


def _wait_for(tree: Path, request_id: str, seconds: float = 40) -> dict:
    deadline = time.time() + seconds
    while time.time() < deadline:
        path = tree / "versions/state/switch.json"
        record = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if record.get("id") == request_id and record.get("state") in ("running", "rolled_back", "failed"):
            return record
        time.sleep(0.3)
    raise AssertionError(f"switch {request_id} didn't finish")


def test_a_start_without_a_selection_runs_the_bundled_technitium(tree):
    out = _sh(tree, 'prepare_versions; select_version; echo "$RUNNING $APP $IMAGE_BUILD_ID"').stdout.split()
    assert out == ["bundled", str(tree / "bundled/DnsServerApp.dll"), BUILD_ID]


def test_a_switch_request_is_sealed_against_the_recorded_hashes_once(tree):
    hashes = _build(tree, "16.0.0")
    assert _sh(tree, 'runtime_needs "$VERSIONS/dns/16.0.0"').stdout.strip() == (
        "Microsoft.NETCore.App/10.0.0 Microsoft.AspNetCore.App/10.0.0")
    _request(tree, "1" * 32, "16.0.0", hashes)
    out = _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION" && echo READY')
    assert "READY" in out.stdout
    assert _switch(tree)["state"] == "switching"
    assert (tree / "versions/active/16.0.0/app/.sealed").read_text().strip() == hashes[0]
    assert (tree / f"versions/active/16.0.0/plugin/{BUILD_ID}/.sealed").read_text().strip() == hashes[1]
    assert "HANDLED" in _sh(tree, 'prepare_versions; pending_switch && echo NEW || echo HANDLED').stdout


def test_a_build_that_doesnt_match_its_hashes_is_never_sealed(tree):
    hashes = _build(tree, "16.0.0")
    _request(tree, "2" * 32, "16.0.0", ("0" * 64, hashes[1]))
    out = _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION" && echo READY || echo REFUSED')
    assert "REFUSED" in out.stdout and _switch(tree)["state"] == "failed"
    assert not (tree / "versions/active/16.0.0/app").exists()


def test_a_version_needing_a_newer_dotnet_is_refused_before_technitium_stops(tree):
    hashes = _build(tree, "17.0.0", runtime="11.0.0")
    _request(tree, "3" * 32, "17.0.0", hashes)
    out = _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION" && echo READY || echo REFUSED')
    assert "REFUSED" in out.stdout
    assert "needs .NET Microsoft.NETCore.App 11.0.0" in _switch(tree)["detail"]
    assert "update OptiGate first" in _switch(tree)["detail"]
    rule = _sh(tree, 'runtime_ok "Microsoft.AspNetCore.App/10.0.1" && echo A; '
                     'runtime_ok "Microsoft.AspNetCore.App/10.1.0" || echo B; '
                     'runtime_ok "Microsoft.AspNetCore.App/9.0.0" || echo C; runtime_ok "" || echo D')
    assert rule.stdout.split() == ["A", "Microsoft.AspNetCore.App", "10.1.0", "B", "Microsoft.AspNetCore.App", "9.0.0",
                                   "C", "an", "unknown", "runtime", "D"]


def test_a_selected_version_runs_from_its_sealed_copy_and_counts_its_starts(tree):
    _request(tree, "4" * 32, "16.0.0", _build(tree, "16.0.0"))
    _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION"; set_state current 16.0.0')
    out = _sh(tree, 'prepare_versions; select_version; echo "$RUNNING $APP $PLUGIN_SOURCE $(state_value start-failures 0)"')
    assert out.stdout.split() == ["16.0.0", str(tree / "versions/active/16.0.0/app/DnsServerApp.dll"),
                                  str(tree / f"versions/active/16.0.0/plugin/{BUILD_ID}"), "1"]


def test_after_an_update_the_bundled_version_runs_until_the_plugin_is_rebuilt(tree):
    _request(tree, "5" * 32, "16.0.0", _build(tree, "16.0.0"))
    _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION"; set_state current 16.0.0')
    shutil.rmtree(tree / f"versions/active/16.0.0/plugin/{BUILD_ID}")  # as if the image's plugin source changed
    assert _sh(tree, 'prepare_versions; select_version; echo "$RUNNING"').stdout.strip() == "bundled"
    first = _switch(tree)
    assert (first["state"], first["version"], first["running"]) == ("needs_build", "16.0.0", "bundled")
    _sh(tree, 'prepare_versions; select_version')
    assert _switch(tree)["id"] == first["id"], "reported once"
    assert _state(tree, "current") == "16.0.0"


def test_two_failed_starts_in_a_row_go_back_to_the_previous_version(tree):
    _request(tree, "6" * 32, "16.0.0", _build(tree, "16.0.0"))
    _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION"; '
              'set_state current 16.0.0; set_state previous bundled; set_state start-failures 2')
    out = _sh(tree, 'prepare_versions; select_version; echo "$RUNNING"')
    assert out.stdout.strip() == "bundled"
    assert (_state(tree, "current"), _state(tree, "start-failures")) == ("bundled", "0")
    assert _switch(tree)["state"] == "rolled_back" and "2 times in a row" in _switch(tree)["detail"]
    assert _switch(tree)["detail"].endswith("; the bundled Technitium runs again."), "never 'bundled runs again'"


def test_a_switch_a_rollback_and_a_stop_through_run_with_watchdog(tree):
    good = _build(tree, "16.0.0")
    broken = _build(tree, "16.1.0")
    (tree / "run.sh").write_text(PRELUDE + "prepare_versions\nselect_version\ninstall_plugin\nrun_with_watchdog\n",
                                 encoding="utf-8")
    supervisor = subprocess.Popen(["sh", str(tree / "run.sh"), str(tree)], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=dict(os.environ, ENTRYPOINT=str(ENTRYPOINT)))
    try:
        deadline = time.time() + 20
        while not (tree / "stub/started").exists() and time.time() < deadline:
            time.sleep(0.2)
        assert (tree / "stub/started").read_text().strip() == str(tree / "bundled/DnsServerApp.dll")

        _request(tree, "7" * 32, "16.0.0", good)
        record = _wait_for(tree, "7" * 32)
        assert (record["state"], record["running"]) == ("running", "16.0.0")
        assert (_state(tree, "current"), _state(tree, "previous")) == ("16.0.0", "bundled")
        assert (tree / "etc/apps/OptiGate/OptiGate.Dns.Core.dll").read_text() == "16.0.0 OptiGate.Dns.Core.dll"
        running = json.loads((tree / "versions/state/running.json").read_text())
        assert (running["version"], running["plugin_build_id"]) == ("16.0.0", BUILD_ID)
        assert running["runtime"][0] == "Microsoft.AspNetCore.App 10.0.2"
        assert len(list((tree / "versions/backups").glob("*-bundled-to-16.0.0.tar"))) == 1

        _request(tree, "8" * 32, "16.1.0", broken)
        record = _wait_for(tree, "8" * 32, seconds=60)
        assert (record["state"], record["running"]) == ("rolled_back", "16.0.0")
        assert "failed its start-up check" in record["detail"]
        assert not (tree / "etc/changed-by-16.1.0").exists(), "/etc/dns is back to its snapshot"
        assert _state(tree, "current") == "16.0.0"
        assert (tree / "stub/started").read_text().strip() == str(tree / "versions/active/16.0.0/app/DnsServerApp.dll")

        _request(tree, "9" * 32, "bundled")
        record = _wait_for(tree, "9" * 32)
        assert (record["state"], record["running"]) == ("running", "bundled")
        assert record["detail"] == "The bundled Technitium passed its start-up check.", "never 'Technitium bundled'"
        assert _state(tree, "previous") == "16.0.0"
        assert sorted(path.name for path in (tree / "versions/active").iterdir()) == ["16.0.0"]
    finally:
        supervisor.send_signal(signal.SIGTERM)
        supervisor.communicate(timeout=30)
    assert supervisor.returncode == 143
    assert not (tree / "stub/started").exists(), "a docker stop stops the server too"


def test_a_stop_during_a_start_up_check_still_exits_143(tree):
    """sh runs the TERM trap only after its foreground command (the check's
    dig or sleep), so the server is gone before run_with_watchdog's wait,
    which then returns the server's own 0 (the CI flake on PR #365)."""
    silent = _build(tree, "16.2.0")
    dig = (tree / "bin/dig").read_text(encoding="utf-8")
    (tree / "bin/dig").write_text(dig.replace('case "$app" in', 'case "$app" in *16.2.0*) exit 9 ;;', 1),
                                  encoding="utf-8")
    (tree / "run.sh").write_text(PRELUDE + "prepare_versions\nselect_version\ninstall_plugin\nrun_with_watchdog\n",
                                 encoding="utf-8")
    supervisor = subprocess.Popen(["sh", str(tree / "run.sh"), str(tree)], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=dict(os.environ, ENTRYPOINT=str(ENTRYPOINT)))
    try:
        started = tree / "stub/started"
        deadline = time.time() + 20
        while not started.exists() and time.time() < deadline:
            time.sleep(0.2)
        _request(tree, "e" * 32, "16.2.0", silent)
        deadline = time.time() + 20
        while time.time() < deadline and "16.2.0" not in (started.read_text() if started.exists() else ""):
            time.sleep(0.2)
        assert "16.2.0" in started.read_text(), "the switch started its target"
        time.sleep(1)  # inside the 5 s start-up check: dig answers nothing
        assert _switch(tree)["state"] == "switching"
    finally:
        supervisor.send_signal(signal.SIGTERM)
        supervisor.communicate(timeout=30)
    assert supervisor.returncode == 143
    assert not (tree / "stub/started").exists(), "a docker stop stops the server too"


def test_a_switch_cut_short_is_undone_and_snapshots_keep_the_newest_three(tree):
    snapshot = _sh(tree, 'prepare_versions; snapshot_config bundled 16.0.0').stdout.strip()
    (tree / "etc/dns.config").write_text("config the cut-short switch left", encoding="utf-8")
    (tree / "versions/state/switch.json").write_text(json.dumps(
        {"id": "a" * 32, "version": "16.0.0", "state": "switching", "snapshot": snapshot}) + "\n", encoding="utf-8")
    _sh(tree, 'prepare_versions; select_version')
    assert (tree / "etc/dns.config").read_text() == "config before"
    assert _switch(tree)["state"] == "rolled_back" and _switch(tree)["snapshot"] == ""
    assert "/etc/dns was restored" in _switch(tree)["detail"]
    # Stopped before begin_switch saved /etc/dns: nothing was changed, and the record says so.
    (tree / "versions/state/switch.json").write_text(json.dumps(
        {"id": "b" * 32, "version": "16.0.0", "state": "switching", "snapshot": ""}) + "\n", encoding="utf-8")
    _sh(tree, 'prepare_versions; select_version')
    assert _switch(tree)["state"] == "rolled_back" and "nothing was changed" in _switch(tree)["detail"]
    _sh(tree, 'prepare_versions; for v in 1 2 3 4; do snapshot_config bundled 16.0.$v > /dev/null; sleep 1; done')
    assert sorted(path.name.split("-to-")[1] for path in (tree / "versions/backups").iterdir()) == [
        "16.0.2.tar", "16.0.3.tar", "16.0.4.tar"]


def test_a_request_already_taken_is_never_taken_again(tree):
    """state/switch.json also holds records the entrypoint makes under ids of
    its own; the controller's last request stays in requests/ after it ran."""
    _request(tree, "c" * 32, "16.0.0", _build(tree, "16.0.0"))
    _sh(tree, 'prepare_versions; pending_switch && prepare_switch "$PENDING_ID" "$PENDING_VERSION"; '
              'set_state current 16.0.0; set_state previous bundled; set_state start-failures 2')
    out = _sh(tree, 'prepare_versions; select_version; pending_switch && echo NEW || echo HANDLED')
    assert _switch(tree)["state"] == "rolled_back" and _switch(tree)["id"] != "c" * 32
    assert "HANDLED" in out.stdout, "the start-up guard's rollback must not bring the old request back"


def test_the_etc_dns_snapshots_are_for_root_only(tree):
    """They hold the DNS server's admin password; the builder, which has internet access, mounts the same volume."""
    _sh(tree, 'chmod 0755 "$BACKUPS"; prepare_versions; snapshot_config bundled 16.0.0')

    folder = tree / "versions/backups"
    [snapshot] = folder.glob("*.tar")
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(snapshot.stat().st_mode) == 0o600
