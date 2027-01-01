"""GET /api/v1/dns/explain: admin only, validated, the explanation or a clear error. The DNS App's answer comes from
a fake lookup; tests/test_dns_explain.py covers the real one."""
from __future__ import annotations

import pytest

import db
from api_factories import make_device
from services import dns_explain

BLOCKED = [
    b"v=1", b"policy=" + b"1" * 64, b"name=crunchyroll.com", b"qtype=A", b"client=192.168.1.10", b"kind=block",
    b"step=6", b"reason=dns_hard_deny", b"block_page=1",
    b"item=decided", b"rule=0", b"action=deny", b"match=suffix:crunchyroll.com", b"report=dns_hard_deny",
    b"block_page=1",
]


class FakeLookup:
    """ExplainLookup's shape: `answer` for every query, or the OSError it holds."""

    def __init__(self, answer):
        self.answer = answer

    def ask(self, request, client):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def lookup(monkeypatch, tmp_path):
    fake = FakeLookup(BLOCKED)
    monkeypatch.setattr(dns_explain.ExplainLookup, "from_env", lambda timeout=None: fake)
    monkeypatch.setattr(dns_explain, "DNS_DIR", str(tmp_path))
    return fake


def _bind(device_id, address="192.168.1.10"):
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
            "active) SELECT id, mac_address, ?, ?, ?, 'active_scan', 1 FROM devices WHERE id = ?",
            (address, db.now_iso(), db.now_iso(), device_id),
        )
    finally:
        conn.close()


def test_checking_a_name_needs_a_session(api_client, lookup):
    assert api_client.get("/api/v1/dns/explain?name=crunchyroll.com&client=unknown").status_code == 401


def test_a_devices_decision_comes_with_the_rule_and_the_feature_behind_it(signed_in, lookup):
    device = make_device(label="Alex's tablet")
    _bind(device)

    resp = signed_in.get(f"/api/v1/dns/explain?name=crunchyroll.com&device={device}")

    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["client"] == {"ip": "192.168.1.10", "unknown": False, "device_id": device, "device_name": "Alex's tablet"}
    assert (body["decision"]["kind"], body["decision"]["step"], body["decision"]["block_page"]) == ("block", 6, True)
    assert body["items"] == [{
        "role": "decided", "source": "rule", "rule": 0, "action": "deny", "feature": "domains",
        "match": {"kind": "suffix", "value": "crunchyroll.com"}, "report": "dns_hard_deny", "block_page": True,
        "qtypes": None,
    }]


def test_a_name_that_cant_be_looked_up_is_a_400_naming_the_field(signed_in, lookup):
    resp = signed_in.get("/api/v1/dns/explain?name=bad..example&client=unknown")

    assert resp.status_code == 400
    assert (resp.get_json()["error"]["code"], resp.get_json()["error"]["field"]) == ("dns.explain.bad_name", "name")


def test_a_device_without_an_address_is_a_409_naming_it(signed_in, lookup):
    device = make_device(label="Old tablet")

    resp = signed_in.get(f"/api/v1/dns/explain?name=crunchyroll.com&device={device}")

    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "dns.explain.device_offline"
    assert resp.get_json()["error"]["params"] == {"name": "Old tablet"}


def test_no_answer_from_the_dns_server_is_a_503(signed_in, lookup):
    lookup.answer = OSError("refused")

    resp = signed_in.get("/api/v1/dns/explain?name=crunchyroll.com&client=unknown")

    assert resp.status_code == 503
    assert resp.get_json()["error"]["code"] == "dns.explain.unreachable"
