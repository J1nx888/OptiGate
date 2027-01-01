"""Integrations > Amazon Kindle, step B4a of internal #612: what a parent pastes
(links.py), the admin service (admin.py), its API (webapi.py) and the
Report's Approve (report_approve.py)."""
from __future__ import annotations

import pytest
from services import report
from services.result import ServiceError

import db
import integration_registry as registry
from og_integrations.kindle import webapi
from og_integrations.kindle.admin import KindleAdmin
from og_integrations.kindle.decision import BOOK_NOT_APPROVED, SAMPLE_NOT_APPROVED
from kindle_unplugged import amazon_unreachable  # noqa: F401
from og_integrations.kindle.links import BookTitle, PastedBook

KINDLE = "kindle"
A, B = "B0TESTBK0E", "B0TESTBK1W"
PRINT = "0000000002"


@pytest.fixture
def service(conn) -> KindleAdmin:
    return KindleAdmin(conn)


def _user(conn, name):
    return conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
                        (name, name.title(), db.now_iso())).lastrowid


@pytest.fixture
def kids(conn, service):
    """Amazon Kindle on for two kids; a third person it isn't on for."""
    kid, sibling, parent = _user(conn, "kid"), _user(conn, "sibling"), _user(conn, "parent")
    service.set_enabled(True)
    service.update_person(kid, True)
    service.update_person(sibling, True)
    return kid, sibling, parent


def _refused(conn, user_id, reason=BOOK_NOT_APPROVED, asin=A, asked=True):
    return conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, series_id, allowed, reason, "
        "approval_requested_at) VALUES (?, ?, 'kid', 'read.amazon.com', '/', ?, 0, ?, ?)",
        (db.now_iso(), user_id, asin, reason, db.now_iso() if asked else None)).lastrowid


def _approvals(conn):
    return sorted(tuple(row) for row in conn.execute("SELECT user_id, asin FROM kd_approvals"))


def _titles(conn):
    return dict(conn.execute("SELECT asin, title FROM kd_books").fetchall())


def _refusal(call, *args):
    with pytest.raises(ServiceError) as refused:
        call(*args)
    return refused.value.code


# ---- what a parent pastes ----

@pytest.mark.parametrize("text,title", [
    (A, ""), (f"  {A} ", ""), (A.lower(), ""), (f"https://www.amazon.com/dp/{A}", ""), (f"amazon.com/dp/{A}", ""),
    (f"https://amazon.co.uk/dp/{A}?tag=x", ""), (f"https://www.amazon.de/gp/product/{A}/ref=x", ""),
    (f"https://smile.amazon.com/dp/{A}#x", ""), (f"HTTPS://WWW.AMAZON.COM/dp/{A}", ""),
    (f"https://www.amazon.com/Treasure-Island/dp/{A}/ref=sr_1_1?k=x", "Treasure Island"),
    (f"https://www.amazon.com/Treasure-Island-ebook/dp/{A}", "Treasure Island"),
    (f"https://www.amazon.com/Les-Mis%C3%A9rables-Kindle-Edition/dp/{A}", "Les Misérables"),
    (f"https://read.amazon.com/?asin={A}&ref_=x", ""), (f"read.amazon.com/?ref_=x&asin={A}", ""),
], ids=range(14))
def test_a_book_is_read_from_its_id_or_a_link(text, title):
    assert PastedBook.read(text) == PastedBook(A, title)
    assert PastedBook.is_short_link(text) is False


def test_a_print_editions_id_is_one_too():
    assert PastedBook.read(PRINT) == PastedBook(PRINT)


@pytest.mark.parametrize("text", [
    "", "ALICEBOOKS", "Treasure Island", A[:-1], A + "X", "B0TESTBK0!", f"https://evil.example/dp/{A}",
    f"https://www.amazon.com.evil.example/dp/{A}", f"https://evil.example/www.amazon.com/dp/{A}",
    f"https://amazon.com@evil.example/dp/{A}", f"https://notamazon.com/dp/{A}", f"https://music.amazon.com/dp/{A}",
    "https://www.amazon.com/", "https://www.amazon.com/dp/", f"https://www.amazon.com/x/y/dp/{A}",
    f"https://www.amazon.com/dp/{A}X", f"https://www.amazon.com/s?k={A}", "https://read.amazon.com/",
    f"https://read.amazon.com/?x={A}", "https://read.amazon.com/?asin=", "https://[", "//", f"https:///dp/{A}",
], ids=range(23))
def test_anything_else_is_not_a_book(text):
    assert PastedBook.read(text) is None


@pytest.mark.parametrize("text", ["https://a.co/d/abc123", "a.co/d/abc123", "https://amzn.to/3abc", "https://amzn.eu/d/x"])
def test_a_short_link_is_named_as_one(service, text):
    assert PastedBook.is_short_link(text) and PastedBook.read(text) is None
    assert _refusal(service.read_link, text) == "kindle.book.short_link"


@pytest.mark.parametrize("text,clean", [
    ("  Alice  in\tWonderland \n", "Alice in Wonderland"), ("a‮b\x00c", "a b c"), ("", ""), ("   ", ""),
    ("Les Misérables 日本", "Les Misérables 日本"), ("x" * 500, "x" * BookTitle.MAX_LENGTH),
], ids=range(6))
def test_a_title_is_one_clean_line(text, clean):
    assert BookTitle.clean(text) == clean


def test_reading_a_link_changes_nothing_and_prefers_a_known_title(conn, service, kids):
    link = f"https://www.amazon.com/Treasure-Island/dp/{A}"
    assert service.read_link(link) == {"asin": A, "title": "Treasure Island"}
    assert service.read_link(A) == {"asin": A, "title": None}
    assert _titles(conn) == {} and _approvals(conn) == []

    service.add_book(A, "My title", {kids[0]})
    assert service.read_link(link)["title"] == "My title"
    assert _refusal(service.read_link, "nonsense") == "kindle.book.bad_link"


def test_adding_a_titled_book_again_keeps_its_title_unless_one_is_given(conn, service, kids):
    link = f"https://www.amazon.com/Treasure-Island/dp/{A}"
    service.add_book(A, "My title", {kids[0]})
    service.add_book(link, "  ", {kids[1]})
    assert _titles(conn) == {A: "My title"}

    service.add_book(link, "Another", {kids[1]})
    assert _titles(conn) == {A: "Another"}


# ---- the switches ----

def test_the_switches_and_what_they_log(conn, service):
    kid = _user(conn, "kid")
    assert _refusal(service.update_person, kid, True) == "kindle.disabled"
    assert service.set_enabled(True).code == "kindle.enable.on"
    assert service.update_person(kid, True).params == {"name": "Kid"}
    assert registry.enabled_for_user(conn, KINDLE, kid)
    assert service.update_person(kid, False).code == "kindle.person.saved"
    assert not registry.enabled_for_user(conn, KINDLE, kid)
    assert _refusal(service.update_person, kid + 99, True) == "kindle.person.not_found"
    assert service.set_enabled(False).code == "kindle.enable.off"
    service.set_enabled(False)

    logged = [row[0] for row in conn.execute("SELECT message FROM system_events WHERE source = 'integrations' ORDER BY id")]
    assert [text.split(" by ")[0] for text in logged] == [
        "Amazon Kindle integration switched on", "Amazon Kindle integration switched on for kid",
        "Amazon Kindle integration switched off for kid", "Amazon Kindle integration switched off"]


def test_off_keeps_approvals_and_people(conn, service, kids):
    service.add_book(A, "", {kids[0]})
    service.set_enabled(False)
    assert conn.execute("SELECT COUNT(*) FROM domains WHERE pattern LIKE 'read%amazon%'").fetchone()[0] == 0
    assert _approvals(conn) == [(kids[0], A)]
    assert [p["enabled"] for p in service.view()["people"]] == [True, False, True]


# ---- the page ----

def test_the_view(conn, service, kids):
    kid, sibling, parent = kids
    for label, bump in (("Tablet", 1), ("Laptop", 0)):
        conn.execute("INSERT INTO devices (mac_address, user_id, label, bump_enabled, is_authenticated, created_at) "
                     "VALUES (?, ?, ?, ?, 1, ?)", (f"aa:bb:cc:00:00:0{bump}", kid, label, bump, db.now_iso()))
    conn.execute("INSERT INTO devices (mac_address, user_id, label, ignored, created_at) "
                 "VALUES ('aa:bb:cc:00:00:09', ?, 'Ignored', 1, ?)", (kid, db.now_iso()))
    service.add_book(A, "Zebra", {kid, sibling})
    service.add_book(B, "", {kid})
    log_id = _refused(conn, kid, SAMPLE_NOT_APPROVED, PRINT)

    view = service.view()
    assert view["enabled"] is True
    assert [(p["display_name"], p["enabled"], p["approved_books"]) for p in view["people"]] == [
        ("Kid", True, 2), ("Parent", False, 0), ("Sibling", True, 1)]
    assert [(d["label"], d["bump_eligible"]) for d in view["people"][0]["devices"]] == [("Laptop", False), ("Tablet", True)]
    assert view["books"] == [
        {"asin": B, "title": None, "people": [{"id": kid, "display_name": "Kid"}]},
        {"asin": A, "title": "Zebra", "people": [{"id": kid, "display_name": "Kid"},
                                                  {"id": sibling, "display_name": "Sibling"}]}]
    [request] = view["requests"]
    assert request.pop("asked_at")
    assert request == {"id": log_id, "asin": PRINT, "title": None, "sample": True,
                       "requester": {"user_id": kid, "name": "Kid"}}


# ---- books ----

def test_adding_a_book_takes_the_parents_title_then_the_links(conn, service, kids):
    kid, sibling, _ = kids
    link = f"https://www.amazon.com/Treasure-Island/dp/{A}"
    notice = service.add_book(link, " ", {kid, sibling})
    assert (notice.code, notice.params) == ("kindle.book.approved", {"title": "Treasure Island", "names": "Kid, Sibling"})
    assert _approvals(conn) == [(kid, A), (sibling, A)]

    service.add_book(link, "Mine", {kid})
    assert _titles(conn) == {A: "Mine"}
    # An empty title never replaces one.
    service.add_book(A, "", {kid})
    assert _titles(conn) == {A: "Mine"}


def test_a_book_without_a_title_is_called_by_its_id(conn, service, kids):
    assert service.add_book(A, "", {kids[0]}).params["title"] == f"Book {A}"
    assert _titles(conn) == {A: ""}


def test_adding_again_never_takes_an_approval_away(conn, service, kids):
    kid, sibling, _ = kids
    service.add_book(A, "", {kid})
    service.add_book(A, "", {sibling})
    assert _approvals(conn) == [(kid, A), (sibling, A)]


def test_adding_needs_a_book_and_existing_people(conn, service, kids):
    kid = kids[0]
    assert _refusal(service.add_book, "nonsense", "T", {kid}) == "kindle.book.bad_link"
    assert _refusal(service.add_book, A, "T", set()) == "kindle.access.required"
    assert _refusal(service.add_book, A, "T", {kid, 9999}) == "kindle.person.not_found"
    assert _refusal(service.approve, A.lower(), {kid}) == "kindle.book.not_found"
    assert _titles(conn) == {} and _approvals(conn) == []


def test_editing_sets_the_title_and_exactly_these_people(conn, service, kids):
    kid, sibling, parent = kids
    service.add_book(A, "Old", {kid, sibling})
    service.add_book(B, "Other", {kid})

    assert service.edit_book(A, " New  title ", {sibling, parent}).params == {"title": "New title"}
    assert _approvals(conn) == sorted([(sibling, A), (parent, A), (kid, B)])
    # Clearing the title is allowed.
    service.edit_book(A, "", {sibling})
    assert _titles(conn) == {A: "", B: "Other"}

    service.edit_book(A, "", set())
    assert _approvals(conn) == [(kid, B)]
    assert [book["asin"] for book in service.view()["books"]] == [B]


def test_an_edit_that_is_refused_changes_nothing(conn, service, kids):
    service.add_book(A, "Old", {kids[0]})
    assert _refusal(service.edit_book, A, "New", {kids[0], 9999}) == "kindle.person.not_found"
    assert _refusal(service.edit_book, B, "New", {kids[0]}) == "kindle.book.not_found"
    assert _titles(conn) == {A: "Old"} and _approvals(conn) == [(kids[0], A)]


def test_removing_keeps_the_title_for_a_later_request(conn, service, kids):
    kid, sibling, _ = kids
    service.add_book(A, "Mine", {kid, sibling})
    service.add_book(B, "Other", {kid})
    assert service.remove_book(A).code == "kindle.book.removed"
    assert _approvals(conn) == [(kid, B)] and _titles(conn)[A] == "Mine"
    _refused(conn, kid)
    assert service.view()["requests"][0]["title"] == "Mine"
    assert _refusal(service.remove_book, PRINT) == "kindle.book.not_found"


# ---- requests ----

def test_only_waiting_kindle_refusals_are_requests(conn, service, kids):
    kid = kids[0]
    _refused(conn, kid, asked=False)
    _refused(conn, kid, "kd_unknown_path", None)
    _refused(conn, kid, "dc_server_not_approved", "1")
    assert service.view()["requests"] == []
    _refused(conn, kid)
    _refused(conn, kid, SAMPLE_NOT_APPROVED, B)
    assert len(service.view()["requests"]) == webapi.pending_requests(conn) == 2
    service.set_enabled(False)
    assert webapi.pending_requests(conn) == 0


@pytest.mark.parametrize("title,stored", [("", ""), (" Treasure	Island", "Treasure Island")])
def test_approving_a_request_approves_the_book_for_that_child(conn, service, kids, title, stored):
    kid = kids[0]
    log_id = _refused(conn, kid)
    assert service.decide_request(log_id, "approve", title).code == "kindle.book.approved"
    assert _approvals(conn) == [(kid, A)] and _titles(conn) == {A: stored}
    assert service.view()["requests"] == []
    answer = conn.execute("SELECT approval_answer FROM access_log WHERE id = ?", (log_id,)).fetchone()[0]
    assert answer == report.ANSWER_APPROVED
    assert _refusal(service.decide_request, log_id, "approve") == "kindle.request.already_decided"


def test_declining_a_request_approves_nothing(conn, service, kids):
    log_id = _refused(conn, kids[0])
    assert service.decide_request(log_id, "decline", "T").params == {"title": f"Book {A}"}
    assert _approvals(conn) == [] and _titles(conn) == {} and service.view()["requests"] == []
    answer = conn.execute("SELECT approval_answer FROM access_log WHERE id = ?", (log_id,)).fetchone()[0]
    assert answer == report.ANSWER_DISMISSED


def test_a_request_that_cannot_be_approved_stays(conn, service, kids):
    for log_id in (_refused(conn, None), _refused(conn, kids[0], asin="nonsense"), _refused(conn, kids[0], asin=None)):
        assert _refusal(service.decide_request, log_id, "approve") == "kindle.request.bad_action"
    assert _refusal(service.decide_request, _refused(conn, kids[0]), "other") == "kindle.request.bad_action"
    assert _refusal(service.decide_request, 99999, "approve") == "kindle.request.not_found"
    assert _refusal(service.decide_request, _refused(conn, kids[0], "kd_unknown_path"), "approve") == "kindle.request.not_found"
    assert len(service.view()["requests"]) == 4 and _approvals(conn) == [] and _titles(conn) == {}


# ---- the Report's Approve ----

@pytest.mark.parametrize("reason", [BOOK_NOT_APPROVED, SAMPLE_NOT_APPROVED])
def test_the_report_approves_a_refused_book_for_that_person(conn, kids, reason):
    outcome = report.approve(conn, _refused(conn, kids[0], reason), "user")
    assert isinstance(outcome, report.Approved) and outcome.notice.params["title"] == f"Book {A}"
    assert _approvals(conn) == [(kids[0], A)]
    # Never read as a Crunchyroll show.
    assert conn.execute("SELECT COUNT(*) FROM user_shows").fetchone()[0] == 0


def test_the_report_for_everyone_is_everyone_it_is_on_for(conn, service, kids):
    kid, sibling, _ = kids
    report.approve(conn, _refused(conn, kid), "global")
    assert _approvals(conn) == [(kid, A), (sibling, A)]
    service.set_enabled(False)
    assert _refusal(report.approve, conn, _refused(conn, kid, asin=B), "global") == "kindle.report.nobody_on"


@pytest.mark.parametrize("asin", [None, "nonsense", A.lower()])
def test_the_report_refuses_a_row_without_a_book(conn, kids, asin):
    assert _refusal(report.approve, conn, _refused(conn, kids[0], asin=asin), "user") == "kindle.report.no_book"
    assert _approvals(conn) == []


def test_the_report_approves_for_no_device(conn, kids):
    group = conn.execute("INSERT INTO groups (name, created_at) VALUES ('Tablets', ?)", (db.now_iso(),)).lastrowid
    device = conn.execute("INSERT INTO devices (mac_address, group_id, created_at) VALUES ('aa:bb:cc:00:00:01', ?, ?)",
                          (group, db.now_iso())).lastrowid
    log_id = _refused(conn, kids[0])
    conn.execute("UPDATE access_log SET device_id = ? WHERE id = ?", (device, log_id))
    assert _refusal(report.approve, conn, log_id, "device") == "kindle.report.needs_person"
    assert _approvals(conn) == []


# ---- the API ----

BASE = "/api/v1/integrations/kindle"


def test_the_api_round_trip(signed_in):
    conn = db.get_conn()  # the API app's own database
    kid = _user(conn, "kid")
    assert signed_in.put(BASE + "/enabled", json={"enabled": True}).status_code == 200
    assert signed_in.put(f"{BASE}/people/{kid}", json={"enabled": True}).status_code == 200
    link = f"https://www.amazon.com/Treasure-Island/dp/{A}"
    assert signed_in.post(BASE + "/link", json={"link": link}).get_json() == {"asin": A, "title": "Treasure Island"}
    assert signed_in.post(BASE + "/books", json={"link": link, "title": "", "user_ids": [kid]}).status_code == 201
    assert signed_in.put(f"{BASE}/books/{A}", json={"title": "Mine", "user_ids": [kid]}).status_code == 200
    log_id = _refused(conn, kid, asin=B)
    conn.commit()

    view = signed_in.get(BASE).get_json()
    assert view["enabled"] is True and view["books"][0]["title"] == "Mine"
    assert [request["id"] for request in view["requests"]] == [log_id]
    assert signed_in.post(f"{BASE}/requests/{log_id}/decision", json={"action": "approve", "title": "Other"}).status_code == 200
    assert signed_in.delete(f"{BASE}/books/{A}").status_code == 200
    assert [book["title"] for book in signed_in.get(BASE).get_json()["books"]] == ["Other"]


@pytest.mark.parametrize("method,path,body", [
    ("put", "/enabled", {}), ("put", "/people/1", {}), ("post", "/link", {}), ("post", "/link", {"link": "x" * 2001}),
    ("post", "/books", {"link": A, "title": "x" * 201, "user_ids": [1]}), ("post", "/books", {"link": A, "user_ids": ["1"]}),
    ("put", f"/books/{A}", {"title": 1, "user_ids": []}), ("post", "/requests/1/decision", {"action": "read_for_them"}),
], ids=range(8))
def test_the_api_refuses_a_malformed_request(signed_in, method, path, body):
    assert getattr(signed_in, method)(BASE + path, json=body).status_code == 400


@pytest.mark.parametrize("path", ["/link", "/books"])
def test_a_link_is_only_read_up_to_a_length(signed_in, path):
    link = f"https://www.amazon.com/{'x' * 2000}/dp/{A}"
    answer = signed_in.post(BASE + path, json={"link": link, "user_ids": [1]})
    assert answer.status_code == 400 and answer.get_json()["error"]["code"] == "validation.too_long"


@pytest.mark.parametrize("method,path", [
    ("get", ""), ("put", "/enabled"), ("put", "/people/1"), ("post", "/link"), ("post", "/books"),
    ("put", f"/books/{A}"), ("delete", f"/books/{A}"), ("post", "/requests/1/decision"),
], ids=range(8))
def test_the_api_needs_a_sign_in(api_client, method, path):
    kwargs = {} if method in ("get", "delete") else {"json": {}}
    assert getattr(api_client, method)(BASE + path, **kwargs).status_code == 401
