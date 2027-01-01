"""A book's title from Amazon (internal #612, owner 2026-11-30): amazon.py,
titles.py, and where the titles show. Nothing here may decide a request."""
from __future__ import annotations

import io
import json
import subprocess
import sys
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest
from services import report
from services.kid_home import KidDevice, KidRequests
from services.result import ServiceError

import db
from og_integrations.kindle import amazon, proxy, report_approve
from og_integrations.kindle.admin import KindleAdmin
from og_integrations.kindle.amazon import Amazon, Edition, LookupFailed
from og_integrations.kindle.decision import BOOK_NOT_APPROVED, SAMPLE_NOT_APPROVED, Approvals
from og_integrations.kindle.titles import LookupStore, Titles
from squid_helper import Field
from kindle_unplugged import amazon_unreachable  # noqa: F401
from test_helpers_protocol import _bind_ip_to_user

A, B = "B0TESTBK0E", "B0TESTBK1W"
KID_IP = "192.168.1.200"
KINDLE_EDITION = "Kindle Edition"


class FakeAmazon:
    """Answers by ID; an ID it has no answer for can't be asked about."""

    def __init__(self, **answers: Edition) -> None:
        self.answers = answers
        self.asked: list[str] = []

    def edition(self, asin):
        self.asked.append(asin)
        if asin not in self.answers:
            raise LookupFailed("a test")
        return self.answers[asin]


@pytest.fixture
def knows(monkeypatch):
    """What Amazon answers, wherever it is asked."""
    def say(**answers):
        fake = FakeAmazon(**answers)
        monkeypatch.setattr(Amazon, "edition", lambda self, asin: fake.edition(asin))
        return fake
    return say


@pytest.fixture
def kid(conn):
    service = KindleAdmin(conn)
    service.set_enabled(True)
    person = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                          "VALUES ('kid', 'Kid', 'x', ?)", (db.now_iso(),)).lastrowid
    _bind_ip_to_user(conn, person, KID_IP)
    service.update_person(person, True)
    return person


def _refused(conn, kid, reason=BOOK_NOT_APPROVED, asin=A, title=None, asked=False):
    log_id = conn.execute(
        "INSERT INTO access_log (ts, user_id, username, device_id, domain, path, series_id, series_name, allowed, "
        "reason, ip_address, approval_requested_at) VALUES (?, ?, 'kid', (SELECT id FROM devices LIMIT 1), "
        "'read.amazon.com', '/', ?, ?, 0, ?, ?, ?)",
        (db.now_iso(), kid, asin, title, reason, KID_IP, db.now_iso() if asked else None)).lastrowid
    return conn.execute("SELECT * FROM access_log WHERE id = ?", (log_id,)).fetchone()


def _names(conn):
    return [row[0] for row in conn.execute("SELECT series_name FROM access_log ORDER BY id")]


def _age(conn, seconds):
    conn.execute("UPDATE kd_lookups SET looked_up_at = ?", (db.iso_secs_ago(seconds),))


# ---- asking ----

class Opener:
    """Stands in for urllib: remembers the request, answers with `body`."""

    def __init__(self, monkeypatch, body=b"", error=None):
        self.body, self.error = body, error
        monkeypatch.setattr(amazon._OPENER, "open", self.open)

    def open(self, request, timeout):
        self.request, self.timeout = request, timeout
        if self.error:
            raise self.error
        return io.BytesIO(self.body)


def _answer(**fields):
    return json.dumps(fields).encode()


def test_only_the_id_is_sent_and_openly(monkeypatch):
    opener = Opener(monkeypatch, _answer(title=" War  and\nPeace ", binding=KINDLE_EDITION))
    assert Amazon().edition(A) == Edition("War and Peace", KINDLE_EDITION)
    assert opener.request.full_url == f"https://read.amazon.com/sample/meta/{A}"
    assert opener.request.get_method() == "GET" and opener.request.data is None
    assert dict(opener.request.header_items()) == {"User-agent": "OptiGate", "Accept": "application/json"}
    assert 0 < opener.timeout <= 5


def test_a_redirect_is_never_followed():
    handler = next(h for h in amazon._OPENER.handlers if hasattr(h, "redirect_request"))
    assert handler.redirect_request(None, None, 302, "", {}, "https://evil.example/") is None
    assert not any("Cookie" in type(h).__name__ for h in amazon._OPENER.handlers)


@pytest.mark.parametrize("text", ["", A.lower(), A + "X", f"{A[:8]}/.", "B0TESTBK0?", "../../../x"])
def test_anything_but_an_id_is_never_asked_about(monkeypatch, text):
    opener = Opener(monkeypatch, _answer(title="T"))
    with pytest.raises(ValueError):
        Amazon().edition(text)
    assert not hasattr(opener, "request")


def test_an_id_amazon_does_not_know_has_no_title(monkeypatch):
    Opener(monkeypatch, error=HTTPError("u", 404, "", Message(), None))
    assert Amazon().edition(A) == Edition()


@pytest.mark.parametrize("error", [
    HTTPError("u", 503, "", Message(), None), HTTPError("u", 302, "", Message(), None), URLError("x"),
    TimeoutError(), ConnectionResetError(),
], ids=range(5))
def test_an_error_is_a_failed_lookup(monkeypatch, error):
    Opener(monkeypatch, error=error)
    with pytest.raises(LookupFailed):
        Amazon().edition(A)


@pytest.mark.parametrize("body", [b"", b"<html>", b"[]", b"null", b"{}", b'{"title": 5}', b'{"title": null}', b"\xff\xfe"],
                         ids=range(8))
def test_an_unexpected_answer_is_a_failed_lookup(monkeypatch, body):
    Opener(monkeypatch, body)
    with pytest.raises(LookupFailed):
        Amazon().edition(A)


def test_a_title_is_one_clean_line_however_long_amazons_is(monkeypatch):
    Opener(monkeypatch, _answer(title="a‮b\x00" + "x" * 900, binding=7))
    edition = Amazon().edition(A)
    assert edition.title.startswith("a b x") and len(edition.title) == 200 and edition.binding == ""


# ---- asking once, and not too often ----

def test_an_answer_is_asked_for_once(conn, kid):
    fake = FakeAmazon(**{A: Edition("T", KINDLE_EDITION)})
    for _ in range(3):
        assert Titles(conn, fake).edition(A).title == "T"
    _age(conn, 300 * 86400)
    assert Titles(conn, fake).edition(A).title == "T" and fake.asked == [A]


def test_an_unknown_id_is_asked_about_again_a_day_later(conn, kid):
    fake = FakeAmazon(**{A: Edition()})
    assert Titles(conn, fake).edition(A) == Edition() == Titles(conn, fake).edition(A)
    _age(conn, 86400 - 60)
    Titles(conn, fake).edition(A)
    assert fake.asked == [A]
    _age(conn, 86400 + 60)
    Titles(conn, fake).edition(A)
    assert fake.asked == [A, A]


def test_after_a_failure_nothing_is_asked_for_a_minute_and_that_id_for_ten(conn, kid):
    fake = FakeAmazon(**{B: Edition("T")})
    assert Titles(conn, fake).edition(A) == Edition()
    assert Titles(conn, fake).edition(B) == Edition() and fake.asked == [A]
    _age(conn, 70)
    assert Titles(conn, fake).edition(A) == Edition()
    assert Titles(conn, fake).edition(B).title == "T" and fake.asked == [A, B]
    _age(conn, 610)
    Titles(conn, fake).edition(A)
    assert fake.asked == [A, B, A]


def test_at_most_sixty_ids_an_hour(conn, kid):
    fake = FakeAmazon(**{f"B{n:09}": Edition(f"T{n}") for n in range(70)})
    for asin in list(fake.answers):
        Titles(conn, fake).edition(asin)
    assert len(fake.asked) == 60
    _age(conn, 3700)
    assert Titles(conn, fake).edition("B000000065").title == "T65"


def test_old_answers_go(conn, kid):
    store = LookupStore(conn)
    store.keep(A, Edition("Old"))
    _age(conn, 366 * 86400)
    store.keep(B, Edition("New"))
    assert [row[0] for row in conn.execute("SELECT asin FROM kd_lookups")] == [B]


def test_nothing_is_asked_while_amazon_kindle_is_off(conn, kid):
    KindleAdmin(conn).set_enabled(False)
    fake = FakeAmazon(**{A: Edition("T")})
    assert Titles(conn, fake).edition(A) == Edition() and fake.asked == []


def test_the_proxy_never_loads_the_code_that_asks(conn):
    code = ("import sys; sys.path[:0] = ['common', 'proxy']; import authz_helper; "
            "print([m for m in sys.modules if m.startswith('og_integrations.kindle.')])")
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert "kindle.proxy" in loaded and "kindle.amazon" not in loaded and "kindle.titles" not in loaded


def test_a_request_is_decided_the_same_whatever_amazon_called_it(conn, kid):
    LookupStore(conn).keep(A, Edition("Looked up", KINDLE_EDITION))
    device = conn.execute("SELECT * FROM devices LIMIT 1").fetchone()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (kid,)).fetchone()
    verdict = proxy.decide(conn, device, user, "read.amazon.com", Field(f"/?asin={A}"), "-", KID_IP, "-", "GET")
    assert verdict.allowed is False and verdict.entries[0].series_name == "Looked up"


# ---- whose title ----

def test_a_parents_title_wins_over_amazons(conn, kid, knows):
    fake = knows(**{A: Edition("Amazon's", KINDLE_EDITION)})
    service = KindleAdmin(conn)
    link = f"https://www.amazon.com/From-The-Link/dp/{A}"
    assert service.read_link(link) == {"asin": A, "title": "Amazon's"}
    assert service.read_link(f"https://read.amazon.com/?asin={A}")["title"] == "Amazon's"

    service.add_book(A, "", {kid})
    assert conn.execute("SELECT title FROM kd_books").fetchone()[0] == "Amazon's"
    service.add_book(A, "Mine", {kid})
    assert service.read_link(A)["title"] == "Mine" == Approvals(conn).title(A)
    assert fake.asked == [A]


def test_without_an_answer_the_links_words_and_the_parent_do_as_before(conn, kid, knows):
    knows()
    service = KindleAdmin(conn)
    assert service.read_link(f"https://www.amazon.com/From-The-Link/dp/{A}")["title"] == "From The Link"
    assert service.read_link(B) == {"asin": B, "title": None}
    service.add_book(B, "Typed", {kid})
    assert Approvals(conn).title(B) == "Typed"


def test_approving_from_the_report_gives_it_amazons_title(conn, kid, knows):
    knows(**{A: Edition("Amazon's", KINDLE_EDITION)})
    row = _refused(conn, kid, asked=True)
    Titles(conn).of_refusal(row)
    report.approve(conn, row["id"], "user")
    assert conn.execute("SELECT title FROM kd_books").fetchone()[0] == "Amazon's"


def test_a_book_a_parent_named_is_not_asked_about_when_refused(conn, kid, knows):
    fake = knows(**{A: Edition("Amazon's", KINDLE_EDITION)})
    conn.execute("INSERT INTO kd_books (asin, title, added_at) VALUES (?, 'Mine', ?)", (A, db.now_iso()))
    assert Titles(conn).of_refusal(_refused(conn, kid)) == "Mine" and fake.asked == []


def test_amazons_title_stands_in_for_one_a_parent_left_empty(conn, kid):
    conn.execute("INSERT INTO kd_books (asin, title, added_at) VALUES (?, '', ?)", (A, db.now_iso()))
    assert Approvals(conn).title(A) is None
    LookupStore(conn).keep(A, Edition("Amazon's", KINDLE_EDITION))
    assert Approvals(conn).title(A) == "Amazon's"


# ---- another edition ----

@pytest.mark.parametrize("binding", ["Paperback", "Hardcover", "Mass Market Paperback", "Audible Audiobook"])
def test_another_edition_is_refused_with_the_reason(conn, kid, knows, binding):
    knows(**{A: Edition("T", binding)})
    service = KindleAdmin(conn)
    for call in (lambda: service.read_link(A), lambda: service.add_book(A, "T", {kid})):
        with pytest.raises(ServiceError) as refused:
            call()
        assert (refused.value.code, refused.value.field) == ("kindle.book.not_kindle", "link")
        assert refused.value.params == {"binding": binding}
    assert conn.execute("SELECT COUNT(*) FROM kd_approvals").fetchone()[0] == 0


@pytest.mark.parametrize("binding", ["", KINDLE_EDITION, "Kindle Edition with Audio/Video", "Comics"])
def test_any_other_kind_is_accepted(conn, kid, knows, binding):
    knows(**{A: Edition("T", binding)})
    KindleAdmin(conn).add_book(A, "", {kid})
    assert Approvals(conn).approved(kid, A)


# ---- where a refused book's title shows ----

def _recent(conn):
    return KidRequests(conn, KidDevice.at(conn, KID_IP), KID_IP).to_json()["recent"]


def test_check_names_the_book_and_keeps_the_name_on_its_rows(conn, kid, knows):
    fake = knows(**{A: Edition("War and Peace", KINDLE_EDITION)})
    _refused(conn, kid)
    _refused(conn, kid, SAMPLE_NOT_APPROVED)
    _refused(conn, kid, "kd_unknown_path")
    _refused(conn, kid, asin=B, title="Kept")
    assert "War and Peace" in [item["cause"]["name"] for item in _recent(conn)]
    assert _names(conn) == ["War and Peace", "War and Peace", None, "Kept"]
    _recent(conn)
    assert fake.asked == [A]


def test_check_lists_a_book_amazon_could_not_name_as_before(conn, kid, knows):
    knows()
    _refused(conn, kid)
    assert [item["cause"]["name"] for item in _recent(conn)] == [""]
    assert _names(conn) == [None]


def test_a_request_shows_the_refusals_title_until_a_parent_gives_one(conn, kid, knows):
    knows(**{A: Edition("Amazon's", KINDLE_EDITION)})
    Titles(conn).of_refusal(_refused(conn, kid, asked=True))
    assert [ask["title"] for ask in KindleAdmin(conn).view()["requests"]] == ["Amazon's"]
    conn.execute("INSERT INTO kd_books (asin, title, added_at) VALUES (?, 'Mine', ?)", (A, db.now_iso()))
    assert [ask["title"] for ask in KindleAdmin(conn).view()["requests"]] == ["Mine"]


@pytest.mark.parametrize("reason,title,heading", [
    (BOOK_NOT_APPROVED, "Emma", "“Emma” isn't a book you're allowed yet."),
    (SAMPLE_NOT_APPROVED, "Emma", "“Emma” isn't a book you're allowed yet."),
    (BOOK_NOT_APPROVED, "", "This isn't a book you're allowed yet."),
    (SAMPLE_NOT_APPROVED, "", "This isn't a book you're allowed yet."),
], ids=range(4))
def test_the_block_page_names_the_book(conn, kid, knows, reason, title, heading):
    knows(**{A: Edition(title)})
    row = _refused(conn, kid, reason)
    assert report_approve.block_page_text(conn, row)[0] == heading
    assert report.block_page_text(conn, row) == (heading, "Ask a parent if you'd like to read it.")


def test_the_block_page_shows_it_escaped_and_still_offers_to_ask(signed_in, knows):
    knows(**{A: Edition("<b>Emma</b>", KINDLE_EDITION)})
    conn = db.get_conn()
    KindleAdmin(conn).set_enabled(True)
    person = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                          "VALUES ('kid', 'Kid', 'x', ?)", (db.now_iso(),)).lastrowid
    _bind_ip_to_user(conn, person, KID_IP)
    _refused(conn, person)
    page = signed_in.client.get("/blocked", environ_overrides={"REMOTE_ADDR": KID_IP},
                                headers={"X-OptiGate-Front": "kids"}).get_data(as_text=True)
    assert "&lt;b&gt;Emma&lt;/b&gt;" in page and "<b>Emma" not in page
    assert "Request approval" in page


def test_every_other_refusal_keeps_the_block_pages_own_words(conn, kid):
    for reason in ("show_not_approved", "domain_not_assigned", "kd_unknown_path"):
        assert report.block_page_text(conn, _refused(conn, kid, reason)) is None
    assert report.block_page_text(conn, _refused(conn, kid, "yt_bad_referer"))[0] == "This video didn't start properly."
