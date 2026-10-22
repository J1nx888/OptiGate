"""controller/sni_router_sync.py: the sni-router (HAProxy) domain-list
sync, the ECH-strip divergence check, backend-stats capture, and the
periodic sync loop.

HAProxy's runtime admin socket is faked with a REAL AF_UNIX socket
(one connection per command, matching HAProxyAdminClient's own
one-command-per-connection protocol) driven manually from a background
thread -- same "real socket, fake peer" testing style
test_controller_ipc_client.py already uses for WorkerClient, not a
mock of the socket layer itself. AdGuard access always goes through
adguard_client/adguard_sync, which every test here fakes -- consistent
with test_controller_adguard_sync.py's own conventions.
"""
from __future__ import annotations

import os
import re
import socket
import threading
import time

import pytest

import adguard_sync
import db
import sni_router_sync
from haproxy_admin_client import HAProxyAdminConnectionError

pytestmark = pytest.mark.skipif(
    not hasattr(socket, "AF_UNIX"), reason="AF_UNIX not available on this platform"
)


@pytest.fixture(autouse=True)
def _no_host_relay_check(monkeypatch):
    """sync_once() ends by checking the REAL host's route_localnet and
    policy rules (covered on its own in
    test_sni_router_relay_prerequisites.py) -- isolate every test here
    from whatever state the test machine happens to be in."""
    monkeypatch.setattr(sni_router_sync, "_check_relay_prerequisites", lambda: None)


def _insert_domain(conn, pattern: str, mode: str = "bump") -> int:
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) "
        "VALUES (?, ?, 'generic', 1, datetime('now'))",
        (pattern, mode),
    )
    conn.commit()
    return conn.execute("SELECT id FROM domains WHERE pattern = ?", (pattern,)).fetchone()["id"]


class _FakeHAProxyAdmin:
    """A real AF_UNIX listener standing in for sni-router's HAProxy
    runtime admin socket: accepts one connection per command (mirroring
    HAProxyAdminClient's own protocol) and records every command line
    received. By default it emulates the ACL commands the sync uses --
    `show acl`, `prepare acl`, `add acl @ver`, `commit acl @ver` -- with
    real HAProxy 2.6's CLI unescaping (a backslash escapes the next
    character, verified live, internal #50), holding each file's live ACL in
    `self.acls`. `show stat` answers `self.show_stat`. A `responder`
    overrides everything."""

    def __init__(self, socket_path: str, responder=None):
        self.received: list[str] = []
        self.acls: dict[str, list[str]] = {}
        self.show_stat = b""
        self.cut_reply = b"\n"
        self._pending: dict[tuple[str, str], list[str]] = {}
        self._next_version = 1
        self._responder = responder or self.emulate
        # Closing an AF_UNIX socket does not unlink its bound file --
        # remove any stale one first, e.g. from a previous server bound
        # to this same path within one test.
        if os.path.exists(socket_path):
            os.unlink(socket_path)
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(socket_path)
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def emulate(self, command: str) -> bytes:
        words = re.findall(r"(?:\\.|\S)+", command)
        args = [re.sub(r"\\(.)", r"\1", w) for w in words]
        if args[:2] == ["show", "stat"]:
            return self.show_stat
        if args[:2] == ["show", "acl"]:
            return "".join(f"0x{i:x} {p}\n" for i, p in enumerate(self.acls.get(args[2], []))).encode() + b"\n"
        if args[:2] == ["prepare", "acl"]:
            version = str(self._next_version)
            self._next_version += 1
            self._pending[(args[2], version)] = []
            return f"New version created: {version}\n\n".encode()
        if args[:2] == ["add", "acl"] and args[2].startswith("@"):
            self._pending[(args[3], args[2][1:])].append(args[4])
            return b"\n"
        if args[:2] == ["commit", "acl"]:
            self.acls[args[3]] = self._pending.pop((args[3], args[2][1:]))
            return b"\n"
        if command == sni_router_sync.CUT_PASSTHROUGH_COMMAND:
            return self.cut_reply
        return b"Unknown command.\n\n"

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            try:
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                command = buf.decode("utf-8").rstrip("\n")
                self.received.append(command)
                conn.sendall(self._responder(command))
            finally:
                conn.close()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._sock.close()


@pytest.fixture(autouse=True)
def _no_cut_owed():
    sni_router_sync._cut_pending.clear()
    yield
    sni_router_sync._cut_pending.clear()


@pytest.fixture
def fake_admin(tmp_path):
    socket_path = str(tmp_path / "haproxy-admin.sock")
    server = _FakeHAProxyAdmin(socket_path)
    yield socket_path, server
    server.stop()


def _live(server, config_dir: str, name: str) -> list[str]:
    return server.acls.get(f"{config_dir}/{name}", [])


def _config_dir(tmp_path) -> str:
    d = tmp_path / "sni_router_config"
    d.mkdir()
    return str(d)


def test_sync_once_pushes_bump_and_splice_domains_not_trusted(conn, tmp_path, fake_admin):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")
    _insert_domain(conn, "somesite\\.com", mode="splice")
    _insert_domain(conn, "trustedcdn\\.com", mode="trusted")

    count = sni_router_sync.sync_once(conn, socket_path, config_dir)

    assert count == 2, "trusted-mode domains must not be counted/pushed"
    joined = " ".join(_live(server, config_dir, "bump_splice_domains.lst"))
    assert "crunchyroll" in joined
    assert "somesite" in joined
    assert "trustedcdn" not in joined


def test_sync_once_wraps_patterns_in_suffix_anchor_and_case_insensitive_flag(conn, tmp_path, fake_admin):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")

    sni_router_sync.sync_once(conn, socket_path, config_dir)

    # Same anchoring convention Squid's own bump/splice decision uses
    # (common/matching.py's domain_suffix_regex_body()), case-insensitive
    # for HAProxy's PCRE2 matching against req.ssl_sni,lower -- and the
    # backslashes must survive HAProxy's CLI unescaping intact (internal #50).
    assert _live(server, config_dir, "bump_splice_domains.lst") == [r"(?i)(?:^|\.)(?:crunchyroll\.com)$"]


def test_sync_once_writes_atomic_file_with_the_same_patterns(conn, tmp_path, fake_admin):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")

    sni_router_sync.sync_once(conn, socket_path, config_dir)

    on_disk = (tmp_path / "sni_router_config" / "bump_splice_domains.lst").read_text().splitlines()
    assert on_disk == [r"(?i)(?:^|\.)(?:crunchyroll\.com)$"]
    # No leftover .tmp file -- os.replace() must have moved it into place.
    assert not (tmp_path / "sni_router_config" / "bump_splice_domains.lst.tmp").exists()


def test_sync_once_replaces_the_live_acl_in_one_versioned_commit_never_a_clear(conn, tmp_path, fake_admin):
    """internal #37: `clear acl` then one `add acl` per pattern left a window in
    which bump/splice domains matched nothing and were relayed straight
    out. The update must be prepare -> add @ver -> commit, and a domain
    removed from the `domains` table must be gone after the next sync."""
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")
    gone = _insert_domain(conn, "somesite\\.com", mode="splice")
    sni_router_sync.sync_once(conn, socket_path, config_dir)

    conn.execute("DELETE FROM domains WHERE id = ?", (gone,))
    server.received.clear()
    sni_router_sync.sync_once(conn, socket_path, config_dir)

    domain_commands = [c.split(" ", 1)[0] for c in server.received if "bump_splice_domains.lst" in c]
    assert domain_commands == ["show", "prepare", "add", "commit"]
    assert _live(server, config_dir, "bump_splice_domains.lst") == [r"(?i)(?:^|\.)(?:crunchyroll\.com)$"]


def test_sync_once_pushes_nothing_when_the_live_acl_already_matches(conn, tmp_path, fake_admin):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")
    sni_router_sync.sync_once(conn, socket_path, config_dir)
    server.received.clear()

    sni_router_sync.sync_once(conn, socket_path, config_dir)

    acl_commands = [c for c in server.received if " acl " in c]
    assert acl_commands and all(c.startswith("show acl") for c in acl_commands), acl_commands


def test_sync_once_repairs_a_live_acl_that_drifted(conn, tmp_path, fake_admin):
    """E.g. HAProxy restarted, or an earlier push failed half-way."""
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")
    sni_router_sync.sync_once(conn, socket_path, config_dir)
    server.acls[f"{config_dir}/bump_splice_domains.lst"] = ["(?i)(?:^|.)(?:crunchyroll.com)$"]

    sni_router_sync.sync_once(conn, socket_path, config_dir)

    assert _live(server, config_dir, "bump_splice_domains.lst") == [r"(?i)(?:^|\.)(?:crunchyroll\.com)$"]


def test_sync_once_raises_when_haproxy_rejects_a_pattern(conn, tmp_path, fake_admin):
    """internal #50: a rejected command must fail the sync (and so the Health
    card), not be reported as a healthy sync."""
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")
    emulate = server.emulate
    server._responder = lambda cmd: b"regex '(' is invalid.\n\n" if cmd.startswith("add acl") else emulate(cmd)

    with pytest.raises(sni_router_sync.HAProxyAdminError, match="rejected"):
        sni_router_sync.sync_once(conn, socket_path, config_dir)


def test_sync_once_always_pushes_the_known_ech_placeholder_even_with_no_domains(conn, tmp_path, fake_admin):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    # No domains inserted at all.

    count = sni_router_sync.sync_once(conn, socket_path, config_dir)

    assert count == 0
    ech_commands = _live(server, config_dir, "ech_placeholders.lst")
    assert any("cloudflare" in c for c in ech_commands)


def test_sync_once_raises_on_unreachable_admin_socket(conn, tmp_path):
    config_dir = _config_dir(tmp_path)
    nonexistent_socket = str(tmp_path / "does-not-exist.sock")

    with pytest.raises(HAProxyAdminConnectionError):
        sni_router_sync.sync_once(conn, nonexistent_socket, config_dir)


def test_sync_once_skips_ech_divergence_check_without_adguard_credentials(conn, tmp_path, fake_admin, monkeypatch):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    calls = []
    monkeypatch.setattr(sni_router_sync.adguard_sync, "build_ech_strip_rules", lambda *a, **k: calls.append(1) or [])

    sni_router_sync.sync_once(conn, socket_path, config_dir)  # no adguard_url/username/password

    assert calls == [], "the ECH divergence check must not run at all without AdGuard credentials"


def test_ech_divergence_check_logs_system_event_when_rule_missing(conn, tmp_path, fake_admin, monkeypatch):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    expected_rule = "/(?i)(?:^|\\.)(?:crunchyroll\\.com)$/$client=192.168.1.10,dnstype=HTTPS"
    monkeypatch.setattr(sni_router_sync.adguard_sync, "build_ech_strip_rules", lambda *a, **k: [expected_rule])
    monkeypatch.setattr(sni_router_sync.adguard_client, "get_custom_rules", lambda *a, **k: [])  # rule missing

    sni_router_sync.sync_once(
        conn, socket_path, config_dir,
        adguard_url="http://x", adguard_username="a", adguard_password="b",
    )

    events = conn.execute("SELECT * FROM system_events WHERE source = 'sni_router_ech_check'").fetchall()
    assert len(events) == 1
    assert events[0]["severity"] == "error"
    assert "1 expected ECH-strip rule" in events[0]["message"]


def test_ech_divergence_check_silent_when_rule_present(conn, tmp_path, fake_admin, monkeypatch):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    expected_rule = "/(?i)(?:^|\\.)(?:crunchyroll\\.com)$/$client=192.168.1.10,dnstype=HTTPS"
    monkeypatch.setattr(sni_router_sync.adguard_sync, "build_ech_strip_rules", lambda *a, **k: [expected_rule])
    monkeypatch.setattr(sni_router_sync.adguard_client, "get_custom_rules", lambda *a, **k: [expected_rule])

    sni_router_sync.sync_once(
        conn, socket_path, config_dir,
        adguard_url="http://x", adguard_username="a", adguard_password="b",
    )

    events = conn.execute("SELECT * FROM system_events WHERE source = 'sni_router_ech_check'").fetchall()
    assert events == []


def test_ech_divergence_check_is_best_effort_on_adguard_error(conn, tmp_path, fake_admin, monkeypatch):
    """An AdGuard-side failure here must not fail the rest of the sync
    cycle -- the domain-list sync is this module's real job."""
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    monkeypatch.setattr(sni_router_sync.adguard_sync, "build_ech_strip_rules", lambda *a, **k: ["/some/rule/"])

    def _boom(*a, **k):
        raise sni_router_sync.adguard_client.AdGuardError("adguard unreachable")

    monkeypatch.setattr(sni_router_sync.adguard_client, "get_custom_rules", _boom)

    count = sni_router_sync.sync_once(
        conn, socket_path, config_dir,
        adguard_url="http://x", adguard_username="a", adguard_password="b",
    )
    assert count == 0  # completed without raising


_SAMPLE_SHOW_STAT_CSV = (
    "# pxname,svname,qcur,qmax,scur,smax,slim,stot,bin,bout,dreq,dresp,ereq,econ,eresp,"
    "wretr,wredis,status,weight,act,bck,chkfail,chkdown,lastchg,downtime,qlimit,pid,iid,sid,"
    "throttle,lbtot,tracked,type,rate,rate_lim,rate_max,check_status,check_code,check_duration,"
    "hrsp_1xx,hrsp_2xx,hrsp_3xx,hrsp_4xx,hrsp_5xx,hrsp_other,hanafail,req_rate,req_rate_max,"
    "req_tot,cli_abrt,srv_abrt,comp_in,comp_out,comp_byp,comp_rsp,lastsess,last_chk,last_agt,"
    "qtime,ctime,rtime,ttime\n"
    "squid_backend,BACKEND,0,0,0,1,200,42,0,0,0,0,,0,0,0,0,UP,1,1,0,,,,,,1,3,0,,0,,1,0,,0,,,"
    "0,0,0,0,0,0,,,,0,0,,,,,,,,,,,\n"
    "direct_backend,BACKEND,0,0,0,1,200,17,0,0,0,0,,0,0,0,0,UP,1,1,0,,,,,,1,4,0,,0,,1,0,,0,,,"
    "0,0,0,0,0,0,,,,0,0,,,,,,,,,,,\n"
)


def test_sync_once_captures_backend_stats_into_settings(conn, tmp_path, fake_admin):
    socket_path, _ = fake_admin
    config_dir = _config_dir(tmp_path)
    fake_admin[1].show_stat = _SAMPLE_SHOW_STAT_CSV.encode()
    sni_router_sync.sync_once(conn, socket_path, config_dir)

    assert db.get_setting(conn, "sni_router_stat_squid_backend") == "42"
    assert db.get_setting(conn, "sni_router_stat_direct_backend") == "17"


def test_sync_once_stats_capture_is_best_effort_on_malformed_response(conn, tmp_path, fake_admin):
    """A malformed/empty 'show stat' response must not fail the rest of
    the sync cycle -- this is a bonus display, not a correctness
    requirement."""
    socket_path, server = fake_admin  # default responder returns b"" for everything
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")

    count = sni_router_sync.sync_once(conn, socket_path, config_dir)

    assert count == 1  # the real job still completed
    assert db.get_setting(conn, "sni_router_stat_squid_backend") is None


def _sni_router_mode(conn):
    # No row until the first health report upserts it.
    row = conn.execute("SELECT sni_router_mode FROM interception_runtime").fetchone()
    return row["sni_router_mode"] if row else None


def test_run_loop_calls_sync_repeatedly(conn, tmp_path, fake_admin, wait_until):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, "crunchyroll\\.com", mode="bump")

    def add_commands():
        # Each cycle reads the live ACL; pushes happen only on change.
        return [c for c in list(server.received) if c.startswith("show acl") and "bump_splice_domains.lst" in c]

    task = sni_router_sync.run_loop(interval=0.02, admin_socket_path=socket_path, config_dir=config_dir)
    try:
        wait_until(lambda: len(add_commands()) >= 2)
    finally:
        task.stop()

    assert len(add_commands()) >= 2, "expected sync_once to run repeatedly on the interval"


def test_run_loop_stops_promptly(tmp_path, fake_admin, wait_until):
    """stop() must interrupt the wait between passes, not sleep it out.
    The interval is long, so a stop that waited it out would take 30s
    against a bound of a few seconds -- no tight wall-clock threshold
    for a loaded CI runner to trip over."""
    socket_path, _ = fake_admin
    config_dir = _config_dir(tmp_path)

    loop_threads = []
    task = sni_router_sync.run_loop(
        interval=30.0, admin_socket_path=socket_path, config_dir=config_dir,
        on_success=lambda: loop_threads.append(threading.current_thread()),
    )
    assert wait_until(lambda: loop_threads), "the SNI-router sync loop never finished its first pass"

    started_stop = time.monotonic()
    task.stop()
    elapsed = time.monotonic() - started_stop

    assert not loop_threads[0].is_alive(), "stop() returned with the loop thread still running"
    assert elapsed < 5.0, f"stop() took {elapsed:.3f}s -- it waited out the 30s interval instead of interrupting it"


def test_run_loop_reports_healthy_to_interception_runtime_on_success(conn, tmp_path, fake_admin, wait_until):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)

    task = sni_router_sync.run_loop(interval=0.02, admin_socket_path=socket_path, config_dir=config_dir)
    try:
        wait_until(lambda: _sni_router_mode(conn) == "running")
    finally:
        task.stop()

    row = conn.execute("SELECT sni_router_mode, sni_router_last_healthy_at FROM interception_runtime").fetchone()
    assert row["sni_router_mode"] == "running"
    assert row["sni_router_last_healthy_at"] is not None


def test_run_loop_reports_fail_open_to_interception_runtime_on_error(conn, tmp_path, wait_until):
    config_dir = _config_dir(tmp_path)
    nonexistent_socket = str(tmp_path / "does-not-exist.sock")

    errors = []
    task = sni_router_sync.run_loop(
        interval=0.02, admin_socket_path=nonexistent_socket, config_dir=config_dir,
        on_error=lambda exc: errors.append(exc),
    )
    try:
        wait_until(lambda: errors and _sni_router_mode(conn) == "fail_open")
    finally:
        task.stop()

    assert errors, "expected on_error to fire for an unreachable admin socket"
    row = conn.execute("SELECT sni_router_mode, sni_router_fail_reason FROM interception_runtime").fetchone()
    assert row["sni_router_mode"] == "fail_open"
    assert row["sni_router_fail_reason"]


def _raise_relay_error():
    raise sni_router_sync.SniRouterRelayError("route_localnet is 0 (test)")


def test_sync_once_still_pushes_domains_when_relay_prerequisites_fail(conn, tmp_path, fake_admin, monkeypatch):
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    _insert_domain(conn, r"crunchyroll\.com", mode="bump")
    monkeypatch.setattr(sni_router_sync, "_check_relay_prerequisites", _raise_relay_error)

    sni_router_sync.sync_once(conn, socket_path, config_dir)

    add_commands = [c for c in server.received if c.startswith("add acl") and "bump_splice_domains.lst" in c]
    assert any("crunchyroll" in c for c in add_commands)
    assert "route_localnet" in db.get_setting(conn, sni_router_sync.RELAY_PROBLEM_SETTING)


def test_a_relay_problem_is_its_own_status_not_a_failed_domain_sync(conn, tmp_path, fake_admin, monkeypatch, wait_until):
    """The domain list is in sync, so sni_router_mode stays running; the
    relay problem is recorded separately for the Health page."""
    socket_path, server = fake_admin
    config_dir = _config_dir(tmp_path)
    monkeypatch.setattr(sni_router_sync, "_check_relay_prerequisites", _raise_relay_error)

    task = sni_router_sync.run_loop(interval=0.02, admin_socket_path=socket_path, config_dir=config_dir)
    try:
        wait_until(lambda: _sni_router_mode(conn) == "running")
    finally:
        task.stop()

    assert "route_localnet" in db.get_setting(conn, sni_router_sync.RELAY_PROBLEM_SETTING)
