"""The child's side of Amazon Kindle, step B5 of internal #612: the approved
list, its covers, the tile's count and "New for you" (approved_list.py,
kid_books.py, kid_tile.py, covers.py)."""
from __future__ import annotations

import pytest
from services import kid_home, report
from services.approved_lists import ApprovedLists
from services.kid_home import KidDevice, ServiceTiles
from services.result import ServiceError

import db
import integration_registry as registry
from integration_news import IntegrationNews
from kids_page import KIDS_CSP
from og_integrations.kindle import decision, paths
from og_integrations.kindle.admin import KindleAdmin
from og_integrations.kindle.covers import Cover
from og_integrations.kindle.decision import BOOK_NOT_APPROVED
from og_integrations.kindle.registry import INTEGRATION
from kindle_unplugged import amazon_unreachable  # noqa: F401
from test_helpers_protocol import _bind_ip_to_user

KINDLE = "kindle"
A, B, C = "B0TESTBK0E", "B0TESTBK1W", "0000000002"
KID_IP, SIBLING_IP = "192.168.1.200", "192.168.1.201"
COVER_A = "https://m.media-amazon.com/images/P/B0TESTBK0E.01._SCLZZZZZZZ_SX500_.jpg"


@pytest.fixture
def service(conn) -> KindleAdmin:
    return KindleAdmin(conn)


@pytest.fixture
def kids(conn, service):
    """Amazon Kindle on for two kids, each with a decrypted device."""
    service.set_enabled(True)
    people = []

    for name, ip in (("kid", KID_IP), ("sibling", SIBLING_IP)):
        person = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                              "VALUES (?, ?, 'x', ?)", (name, name.title(), db.now_iso())).lastrowid
        _bind_ip_to_user(conn, person, ip)
        service.update_person(person, True)
        people.append(person)

    return tuple(people)


def _lists(conn, ip=KID_IP):
    return ApprovedLists(conn, KidDevice.at(conn, ip), ip)


def _shown(conn, ip=KID_IP):
    return [(item["title"], item["hidden"]) for item in _lists(conn, ip).page(KINDLE, "book", 0)["items"]]


def _news(conn, person):
    return [(item["target_id"], item["title"], item["seen"]) for item in IntegrationNews(conn, person).items()]


def _tile(conn, ip=KID_IP):
    return next((tile for tile in ServiceTiles(conn, KidDevice.at(conn, ip)).to_json() if tile["key"] == KINDLE), None)


# ---- the list ----

def test_a_child_sees_their_own_books_by_title(conn, service, kids):
    kid, sibling = kids
    service.add_book(A, "Zebra", {kid})
    service.add_book(B, "apple", {kid, sibling})
    service.add_book(C, "", {kid})

    assert _shown(conn) == [("apple", False), (f"Book {C}", False), ("Zebra", False)]
    assert _shown(conn, SIBLING_IP) == [("apple", False)]


def test_a_book_has_its_cover_and_opens_in_the_reader(conn, service, kids):
    service.add_book(A, "Title", {kids[0]})

    assert _lists(conn).page(KINDLE, "book", 0)["items"] == [{
        "integration": KINDLE, "kind": "book", "target_id": A, "title": "Title", "thumbnail_url": COVER_A,
        "notes": [], "link": f"https://read.amazon.com/?asin={A}", "external": True, "hidden": False,
    }]


def test_the_link_is_a_request_the_check_reads_as_that_book():
    link = INTEGRATION.item_url("book", A).removeprefix("https://read.amazon.com")
    request = paths.KindleRequest.parse("GET", link)

    assert request.kind is paths.RequestKind.READER_PAGE and request.books == (A,)


def test_the_section_counts_every_book(conn, service, kids):
    service.add_book(A, "", {kids[0]})
    service.add_book(B, "", {kids[0]})
    _lists(conn).remove(KINDLE, "book", A)
    [section] = [s for s in _lists(conn).sections() if s["integration"] == KINDLE]

    assert section["service"] == "Amazon Kindle" and section["counts"] == [{"kind": "book", "count": 2}]


def test_off_for_the_child_there_is_no_list_and_no_tile(conn, service, kids):
    kid = kids[0]
    service.add_book(A, "", {kid})
    service.update_person(kid, False)

    assert _tile(conn) is None and not [s for s in _lists(conn).sections() if s["integration"] == KINDLE]
    with pytest.raises(ServiceError) as refused:
        _lists(conn).page(KINDLE, "book", 0)
    assert refused.value.code == "kids.approved.not_found"


# ---- the child's own tidy-up ----

def test_removing_a_book_only_tidies_that_childs_list(conn, service, kids):
    kid, sibling = kids
    service.add_book(A, "Title", {kid, sibling})
    _lists(conn).remove(KINDLE, "book", A)

    assert _shown(conn) == [("Title", True)] and _shown(conn, SIBLING_IP) == [("Title", False)]
    assert decision.Approvals(conn).approved(kid, A)

    _lists(conn).put_back(KINDLE, "book", A)
    assert _shown(conn) == [("Title", False)]


def test_another_childs_book_cannot_be_removed(conn, service, kids):
    service.add_book(A, "", {kids[1]})

    with pytest.raises(ServiceError) as refused:
        _lists(conn).remove(KINDLE, "book", A)
    assert refused.value.code == "kids.approved.not_yours"


@pytest.mark.parametrize("again", ["add", "edit"])
def test_a_book_approved_again_is_back_on_the_list(conn, service, kids, again):
    kid, sibling = kids
    service.add_book(A, "Title", {kid, sibling})
    _lists(conn).remove(KINDLE, "book", A)
    service.edit_book(A, "Title", {sibling})

    if again == "add":
        service.add_book(A, "", {kid})
    else:
        service.edit_book(A, "Title", {kid, sibling})

    assert _shown(conn) == [("Title", False)]


def test_approving_for_a_sibling_leaves_a_childs_removal(conn, service, kids):
    kid, sibling = kids
    service.add_book(A, "Title", {kid})
    _lists(conn).remove(KINDLE, "book", A)
    service.add_book(A, "", {kid, sibling})

    assert _shown(conn) == [("Title", True)]


# ---- covers ----

@pytest.mark.parametrize("not_an_id", ["", "b0testbk0e", "B0TESTBK0", "B0TESTBK0E/", "../../x/y/z"])
def test_a_cover_is_built_from_a_checked_id_only(not_an_id):
    assert Cover.url(A) == COVER_A
    assert Cover.url(not_an_id) is None


def test_the_kids_page_may_load_covers():
    assert "https://m.media-amazon.com" in KIDS_CSP.split("img-src", 1)[1].split(";", 1)[0].split()


# ---- the tile ----

def test_the_tile_counts_the_childs_books(conn, service, kids):
    kid, sibling = kids
    service.add_book(A, "", {kid, sibling})
    service.add_book(B, "", {kid})
    tile = _tile(conn)

    assert (tile["content_type"], tile["count"], tile["new"]) == ("books", 2, 2)
    assert _tile(conn, SIBLING_IP)["count"] == 1
    assert kid_home.FOLDER_TILES[KINDLE].count(conn, None) == 0


# ---- "New for you" ----

def test_a_newly_approved_book_is_new_with_its_cover(conn, service, kids):
    kid, sibling = kids
    service.add_book(A, "Title", {kid})
    [item] = IntegrationNews(conn, kid).items()

    assert (item["kind"], item["title"], item["thumbnail_url"]) == ("book", "Title", COVER_A)
    assert item["link"] == f"https://read.amazon.com/?asin={A}" and _news(conn, sibling) == []


@pytest.mark.parametrize("change", ["add", "edit"])
def test_only_people_who_did_not_have_it_are_told(conn, service, kids, change):
    kid, sibling = kids
    service.add_book(A, "Title", {kid})
    IntegrationNews(conn, kid).mark_seen()

    if change == "add":
        service.add_book(A, "", {kid, sibling})
    else:
        service.edit_book(A, "Title", {kid, sibling})

    assert _news(conn, kid) == [(A, "Title", True)] and _news(conn, sibling) == [(A, "Title", False)]


def test_a_title_given_later_shows_without_being_new_again(conn, service, kids):
    kid = kids[0]
    service.add_book(A, "", {kid})
    service.add_book(B, "", {kid})
    IntegrationNews(conn, kid).mark_seen()
    service.edit_book(A, "Title", {kid})

    assert sorted(_news(conn, kid)) == [(A, "Title", True), (B, f"Book {B}", True)]
    assert (("Title", False) in _shown(conn))


def test_a_title_given_while_approving_reaches_everyone_who_has_it(conn, service, kids):
    kid, sibling = kids
    service.add_book(A, "", {kid})
    service.add_book(A, "Title", {sibling})

    assert _news(conn, kid) == [(A, "Title", False)]


@pytest.mark.parametrize("answered_in", ["report", "page"])
def test_an_approved_request_is_new_for_the_one_who_asked(conn, service, kids, answered_in):
    kid, sibling = kids
    log_id = conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, series_id, allowed, reason, "
        "approval_requested_at) VALUES (?, ?, 'kid', 'read.amazon.com', '/', ?, 0, ?, ?)",
        (db.now_iso(), kid, A, BOOK_NOT_APPROVED, db.now_iso())).lastrowid

    if answered_in == "report":
        report.approve(conn, log_id, "user")
    else:
        service.decide_request(log_id, "approve", "")

    assert _news(conn, kid) == [(A, f"Book {A}", False)] and _news(conn, sibling) == []


def test_a_refused_approval_tells_nobody(conn, service, kids):
    service.add_book(A, "Title", {kids[0]})

    with pytest.raises(ServiceError):
        service.edit_book(A, "Other", {kids[0], 9999})
    assert _news(conn, kids[0]) == [(A, "Title", False)]


def test_the_entry_lists_books_and_nothing_else():
    assert registry.get(KINDLE).approved_kinds == ("book",)
    assert registry.get(KINDLE).image_hosts == ("m.media-amazon.com",)
