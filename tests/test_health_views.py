"""Two of services/health.py's card views, tested directly: the sni-router
stats-page login check and the DNS-pinned connections rows. Moved from the
classic interface's test file (the internal planning notes); the API tests cover the
Health page as a whole."""
from __future__ import annotations

import hashlib
import os
import time

from services import health


def _stats_files(tmp_path, content=b"userlist sni_router_stats_users\n", status=None, age=0.0):
    auth = tmp_path / "stats-auth.cfg"
    auth.write_bytes(content)
    if age:
        old = time.time() - age
        os.utime(auth, (old, old))
    status_path = tmp_path / "stats-auth.status"
    if status is not None:
        state, sha = status
        sha = hashlib.sha256(content).hexdigest() if sha == "same" else sha
        status_path.write_text(f"{state} {sha} 2026-09-28T18:00:00Z\n", encoding="utf-8")
    return str(auth), str(status_path)


def test_sni_router_login_problem_is_none_once_applied(tmp_path):
    auth, status = _stats_files(tmp_path, status=("applied", "same"), age=300)
    assert health.sni_router_login_problem(auth, status) is None


def test_sni_router_login_problem_names_a_rejected_login(tmp_path):
    auth, status = _stats_files(tmp_path, status=("rejected", "same"), age=300)
    assert "rejected" in health.sni_router_login_problem(auth, status)


def test_sni_router_login_problem_names_a_login_never_picked_up(tmp_path):
    auth, status = _stats_files(tmp_path, status=("applied", "older"), age=300)
    assert "hasn't picked up" in health.sni_router_login_problem(auth, status)


def test_sni_router_login_problem_gives_a_fresh_save_time_to_apply(tmp_path):
    auth, status = _stats_files(tmp_path, status=("applied", "older"))
    assert health.sni_router_login_problem(auth, status) is None


def test_sni_router_login_problem_is_quiet_without_a_status(tmp_path):
    auth, status = _stats_files(tmp_path, age=300)
    assert health.sni_router_login_problem(auth, status) is None


def test_sni_router_login_problem_says_when_startup_left_no_login(tmp_path):
    auth, status = _stats_files(tmp_path, age=300)
    sha = hashlib.sha256(open(auth, "rb").read()).hexdigest()
    with open(status, "w", encoding="utf-8") as f:
        f.write(f"rejected {sha} 2026-09-28T18:00:00Z rejected at startup; set aside as stats-auth.cfg.rejected\n")
    assert "started with no stats-page login" in health.sni_router_login_problem(auth, status)


def test_dns_pinning_view_estimates_the_last_attempt(conn):
    conn.execute(
        "INSERT INTO dns_unpinned (device_ip, dst_ip, proto, dport, attempts, expires_in_s, observed_at) "
        "VALUES ('192.168.1.30', '8.8.8.8', 'tcp', 80, 1, 86400 - 3600, '2026-09-28T20:00:00Z')"
    )
    conn.commit()
    row = health.dns_pinning_view(conn)["rows"][0]
    assert row["last_attempt"] == "2026-09-28T19:00:00Z"
    assert row["traffic"] == "HTTP"
