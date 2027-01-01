"""The book check end to end: authz_helper.decide() to the log row
(proxy.py, decision.py, report.py, report_approve.py; internal #612 step B2)."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

import authz_helper
import db
import integration_switch as switch
import squid_helper
from helper_decisions import as_squid_writes, decided
from og_integrations.kindle import decision, report as kindle_report, report_approve
from test_helpers_protocol import _bind_ip_to_user
from kindle_unplugged import amazon_unreachable  # noqa: F401
from test_kindle_paths import A, B, BOOK_REQUESTS, OTHER_REQUESTS, REFUSED_THOUGH_KNOWN

HOST = "read.amazon.com"
KID_IP, OTHER_IP, SIBLING_IP = "192.168.1.200", "192.168.1.201", "192.168.1.202"
TEXT = Path(__file__).resolve().parents[3] / "spa" / "src" / "integrations" / "kindle" / "text.json"
PAGES = [(method, target) for method, target, kind in BOOK_REQUESTS if kind.value.endswith("_page")]


def _user(conn, name, ip):
    user_id = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid
    _bind_ip_to_user(conn, user_id, ip)
    return user_id


def _book(conn, asin, title):
    conn.execute("INSERT INTO kd_books (asin, title, added_at) VALUES (?, ?, ?)", (asin, title, db.now_iso()))


def _approve(conn, user_id, asin):
    conn.execute("INSERT INTO kd_approvals (user_id, asin, approved_at) VALUES (?, ?, ?)", (user_id, asin, db.now_iso()))


def _ask(conn, target, ip=KID_IP, method="GET", host=HOST):
    return decided(authz_helper.decide, conn, ip, f"{host}:443", as_squid_writes(target), "-", "443", "-", method)


def _log(conn):
    return [tuple(row) for row in conn.execute(
        "SELECT allowed, reason, path, series_id, series_name FROM access_log ORDER BY id")]


@pytest.fixture
def kid(conn):
    """On for a kid who may read A, and a sibling who may read nothing; off for a third person."""
    kid, sibling = _user(conn, "kid", KID_IP), _user(conn, "sibling", SIBLING_IP)
    _user(conn, "other", OTHER_IP)
    _book(conn, A, "War and Peace")
    with db.transaction(conn):
        switch.set_enabled(conn, "kindle", True)
        switch.set_person(conn, "kindle", kid, True)
        switch.set_person(conn, "kindle", sibling, True)
    _approve(conn, kid, A)
    conn.commit()
    return kid


# ---- every row of the table ----

@pytest.mark.parametrize("method,target,kind", BOOK_REQUESTS, ids=range(len(BOOK_REQUESTS)))
def test_a_request_about_a_book_follows_its_approval(conn, kid, method, target, kind):
    assert _ask(conn, target.format(id=A), method=method) is True
    assert _ask(conn, target.format(id=B), method=method) is False
    assert _ask(conn, target.format(id=A), SIBLING_IP, method) is False


@pytest.mark.parametrize("method,target", OTHER_REQUESTS)
def test_a_request_about_no_book_is_allowed_unlogged(conn, kid, method, target):
    assert _ask(conn, target, SIBLING_IP, method) is True
    assert _log(conn) == []


@pytest.mark.parametrize("target", [*REFUSED_THOUGH_KNOWN, "/anything", "/renderer/render/"])
def test_everything_else_is_refused(conn, kid, target):
    assert _ask(conn, target) is False
    assert _log(conn)[0][:2] == (0, decision.UNKNOWN_PATH)


@pytest.mark.parametrize("target", [
    f"/renderer/render?asin={A}&asin={A}", f"/renderer/render?asin={B}&asin={A}", f"/renderer/render?%61sin={A}",
    f"/renderer/render?ASIN={A}", f"/renderer/render?asin={A.lower()}", "/renderer/render", "/sample/karamel-token",
    f"/?asin={A}&asin={B}", f"/?asin={A}#x", f"/sample/{A}?asin=x", "/landing?asin=x",
])
def test_an_unreadable_request_is_refused_even_for_an_approved_book(conn, kid, target):
    assert _ask(conn, target) is False
    assert _log(conn) == [(0, decision.BAD_REQUEST, target.split("?")[0], None, None)]


@pytest.mark.parametrize("target", [f"/kindle-library/sample/{A}?asin={B}", f"/kindle-library/sample/{B}?asin={A}",
                                    f"/sample/{A}?asin={B}", f"/sample/{B}?asin={A}", f"/?asin={A}&sampleAsin={B}",
                                    f"/kindle-library?asin={B}", f"/renderer/render?asin={A}&sampleAsin={B}"])
def test_every_book_a_request_names_must_be_approved(conn, kid, target):
    assert _ask(conn, target) is False
    assert _log(conn)[0][3] == B


def test_a_name_under_the_site_is_refused_whatever_is_approved(conn, kid):
    assert _ask(conn, f"/?asin={A}", host=f"x.{HOST}") is False
    assert _ask(conn, "/landing", host=f"x.{HOST}") is False
    assert _ask(conn, f"/?asin={A}", host="READ.amazon.com.") is True


def test_a_person_it_is_not_on_for_is_allowed_unlogged(conn, kid):
    for target in (f"/?asin={B}", "/anything", f"/renderer/render?asin={A}&asin={B}"):
        assert _ask(conn, target, OTHER_IP) is True
    assert _log(conn) == []


def test_a_change_of_approval_applies_to_the_next_request(conn, kid):
    assert _ask(conn, f"/?asin={A}") is True
    conn.execute("DELETE FROM kd_approvals")
    assert _ask(conn, f"/renderer/render?asin={A}") is False
    _approve(conn, kid, A)
    assert _ask(conn, f"/renderer/render?asin={A}") is True


# ---- the address Squid sends on is the one judged (gate G2, K35-K39) ----

@pytest.mark.parametrize("target", [
    f"/landing%3f/../sample/{B}", f"/landing%3F/../sample/{B}?clientId=share", f"/%3f/../sample/{B}",
    f"/favicon.ico%3f/../sample/{B}?clientId=share", f"/sample/{A}%3f/../{B}?clientId=share",
    f"/sample/{A}%3f/../../sample/{B}", f"/landing%3f/../sample/meta/{B}", f"/%3f/../sample/meta/with-fallback/{B}",
    f"/%3f/../sample/kcmsMetadata/{B}", f"/%3f/../sample/rec/{B}", "/%3f/../notebook", f"/%3f/../kp/embed?x={B}",
    f"/%3f/%2e%2e/sample/{B}", f"/%3f/../manga/{B}", f"/landing%3f/..%2fsample%2f{B}", f"/%3f/.%252e/sample/{B}",
    f"/%3f//sample/{B}", f"/landing#/../sample/{B}", f"/sample/{B}#?asin={A}", f"/renderer/render?asin={A}#", "/%3f", "/landing%3f", "/landing%23", f"/sample/{A}%3f", f"/sample/%42{A[1:]}",
    f"/renderer/%72ender?asin={A}", f"/renderer%2frender?asin={A}", f"/%72enderer/render?asin={A}",
    f"/renderer/render?%61sin={A}", f"/renderer/render?asin=%42{A[1:]}", f"/renderer/render?x=1%26asin={A}",
    f"/renderer/render?x=1%26asin={B}&asin={A}", f"/renderer/render?x=1%3Basin={B}&asin={A}",
    f"/renderer/render?x=1%2526asin={B}&asin={A}", f"/renderer/render?%2561sin={B}&asin={A}",
    f"/renderer/render?%252561sin={B}&asin={A}", f"/renderer/render?x=%41SIN%3d{B}&asin={A}",
])
def test_an_encoded_address_never_hides_another(conn, kid, target):
    assert _ask(conn, target) is False


@pytest.mark.parametrize("value", ["fontFamily=Amazon%20Ember", "ref_=a%26b", "x=%23", "x=%3F", "x=%2B", "x=%25", "x=%C3%A9",
                                   "x=a+b", "x=%20", "x=%3B", "x=%0A", "x=%22", "x=%5C", "x=a:b", "x=[1]", "x={1}", "x=a|b",
                                   "x=~", "x='", "x=(1)", "x=!*,$@", "x=%ff", "x=a%3Db"])
def test_an_encoded_value_does_not_stop_reading(conn, kid, value):
    assert _ask(conn, f"/renderer/render?asin={A}&{value}") is True
    assert _ask(conn, f"/renderer/render?{value}&asin={A}") is True


def test_an_address_that_isnt_as_squid_wrote_it_is_refused(conn, kid):
    for target in (f"/?asin={A}", "/landing"):
        assert decided(authz_helper.decide, conn, KID_IP, f"{HOST}:443", target, "-", "443", "-", "GET") is False
    assert {row[1] for row in _log(conn)} == {decision.BAD_REQUEST}


def test_the_whole_line_from_squid(conn, kid, monkeypatch):
    """The line protocol itself, as the proxy runs it."""
    lines = [f"{KID_IP} {HOST} {path} 3.167.113.32 443 - GET -" for path in (
        f"/?asin={A}&ref_=a%20b", f"/landing%3f/../sample/{B}", f"/renderer/render?asin={A}&fontFamily=Amazon%20Ember",
        f"/renderer/render?asin={B}")]
    out = io.StringIO()
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines) + "\n"))
    monkeypatch.setattr("sys.stdout", out)
    squid_helper.run("authz_helper", 8, authz_helper.decide)
    assert out.getvalue().split() == ["OK", "ERR", "OK", "ERR"]


# ---- what is logged ----

@pytest.mark.parametrize("method,target", PAGES)
def test_opening_a_book_is_logged_with_its_title(conn, kid, method, target):
    path = target.format(id=A).split("?")[0]
    assert _ask(conn, target.format(id=A) + "&token=secret", method=method) is True
    assert _log(conn) == [(1, decision.BOOK_APPROVED, path, A, "War and Peace")]


def test_an_approved_books_content_is_not_logged(conn, kid):
    for method, target, kind in BOOK_REQUESTS:
        if not kind.value.endswith("_page"):
            assert _ask(conn, target.format(id=A), method=method) is True
    assert _log(conn) == []


@pytest.mark.parametrize("method,target,kind", BOOK_REQUESTS, ids=range(len(BOOK_REQUESTS)))
def test_a_refusal_names_the_book_and_shares_its_pages_reason(conn, kid, method, target, kind):
    assert _ask(conn, target.format(id=B), method=method) is False
    reason = decision.SAMPLE_NOT_APPROVED if "sample" in kind.value else decision.BOOK_NOT_APPROVED
    assert _log(conn) == [(0, reason, target.format(id=B).split("?")[0], B, None)]


def test_two_books_refused_at_one_path_are_two_rows(conn, kid):
    other = "B0TESTBK2K"
    assert _ask(conn, f"/?asin={B}") is False and _ask(conn, f"/?asin={other}") is False
    assert [row[3] for row in _log(conn)] == [B, other]


def test_no_row_carries_a_query_string(conn, kid):
    for target in (f"/?asin={B}&secret", "/x?secret", f"/renderer/render?asin={A}&asin={B}&secret", "/%C3%A9?secret",
                   f"/?asin={A}&secret", "/" + "x" * 500 + "?secret", "/y%3fsecret", "/z%3Fa=secret"):
        _ask(conn, target)
    assert len(_log(conn)) == 8
    assert all("secret" not in row[2] and "?" not in row[2] and len(row[2]) <= 120 for row in _log(conn))


# ---- the Report and the Kids Dashboard ----

def test_every_reason_the_check_writes_is_known_to_the_report():
    written = {decision.BOOK_APPROVED, decision.BOOK_NOT_APPROVED, decision.SAMPLE_NOT_APPROVED,
               decision.BAD_REQUEST, decision.UNKNOWN_PATH}
    assert set(kindle_report.REASON_LABELS) == written
    assert set(kindle_report.UNAPPROVABLE_REASONS) == {decision.BAD_REQUEST, decision.UNKNOWN_PATH}
    assert report_approve.REASONS == {decision.BOOK_NOT_APPROVED, decision.SAMPLE_NOT_APPROVED}


def test_the_spas_wording_is_the_servers():
    text = json.loads(TEXT.read_text(encoding="utf-8"))
    assert text["report"]["reasons"] == kindle_report.REASON_LABELS
    assert text["report"]["unapprovable"] == kindle_report.UNAPPROVABLE_REASONS
    assert {"unnamed", "book", "sample"} <= set(text["kids"]["recent"])
    assert set(text["kids"]["tile"]) == {"note", "count"} and "approved" in text["kids"]["request"]


def _row(conn, reason, series_id=B):
    return conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, series_id, allowed, reason, ip_address) "
        "VALUES (?, (SELECT id FROM users WHERE username = 'kid'), 'kid', ?, '/', ?, 0, ?, ?)",
        (db.now_iso(), HOST, series_id, reason, KID_IP)).lastrowid


@pytest.mark.parametrize("reason,detail", [(decision.BOOK_NOT_APPROVED, "book"),
                                           (decision.SAMPLE_NOT_APPROVED, "sample")])
def test_blocked_lately_offers_the_book_until_it_is_approved(conn, kid, reason, detail):
    row = conn.execute("SELECT * FROM access_log WHERE id = ?", (_row(conn, reason),)).fetchone()
    assert report_approve.kid_block(conn, row, kid) == {
        "kind": "integration", "integration": "kindle", "name": "", "detail": detail}

    _book(conn, B, "Another")
    _approve(conn, kid, B)
    assert report_approve.kid_block(conn, row, kid) is None

    conn.execute("DELETE FROM kd_approvals")
    with db.transaction(conn):
        switch.set_person(conn, "kindle", kid, False)
    assert report_approve.kid_block(conn, row, kid) is None
