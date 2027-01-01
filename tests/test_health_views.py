"""services/health.py's DNS-pinned connections rows, tested directly. Moved from the
classic interface's test file (the internal planning notes); the API tests cover the
Health page as a whole."""
from __future__ import annotations

from services import health


def test_dns_pinning_view_estimates_the_last_attempt(conn):
    conn.execute(
        "INSERT INTO dns_unpinned (device_ip, dst_ip, proto, dport, attempts, expires_in_s, observed_at) "
        "VALUES ('192.168.1.30', '8.8.8.8', 'tcp', 80, 1, 86400 - 3600, '2026-09-28T20:00:00Z')"
    )
    conn.commit()
    row = health.dns_pinning_view(conn)["rows"][0]
    assert row["last_attempt"] == "2026-09-28T19:00:00Z"
    assert row["traffic"] == "HTTP"
