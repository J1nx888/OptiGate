"""The sites of one person or one group (dashboard/services/target_sites.py),
for their own page, and taking them off a site. The same tests run for both."""
from __future__ import annotations

from typing import NamedTuple

import pytest

import db
from api_factories import make_device, make_domain, make_group, make_user

NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}
BY_NAME = {"kind": "assigned"}


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def _allow(site, *, user=None, device=None, group=None):
    for column, table, value in (("user_id", "user_domains", user), ("device_id", "device_domains", device),
                                 ("group_id", "group_domains", group)):
        if value is not None:
            _exec(f"INSERT INTO {table} ({column}, domain_id) VALUES (?, ?)", (value, site))


class Owner(NamedTuple):
    """The person or group whose page it is, and the other kind."""
    kind: str
    id: int
    other_kind: str

    @property
    def path(self) -> str:
        return f"/api/v1/{self.kind}s/{self.id}/domains"

    @property
    def of(self) -> dict:
        """A device's column for them."""
        return {f"{self.kind}_id": self.id}

    @property
    def by_name(self) -> dict:
        """_allow()'s argument for them."""
        return {self.kind: self.id}

    @property
    def table(self) -> str:
        return f"{self.kind}_domains"


def _sites(signed_in, owner, who="named", query=""):
    response = signed_in.get(f"{owner.path}?who={who}{query}")
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _shown(body):
    return {row.get("name") or row["pattern_display"]: row["via"] for row in body["items"]}


def _remove(signed_in, owner, site):
    response = signed_in.delete(f"{owner.path}/{site}")
    body = response.get_json()
    return response.status_code, (body.get("notice") or body["error"])


@pytest.fixture(params=["user", "group"])
def owner(api_app, request):
    if request.param == "user":
        return Owner("user", make_user("ava", "Ava"), "group")
    return Owner("group", make_group("Ava"), "user")


def test_named_sites_say_how_each_reaches_them(signed_in, owner):
    ben = make_user("ben", "Ben")
    tablet = make_device(label="Tablet", **owner.of)
    phone = make_device("aa:bb:cc:dd:ee:02", label="Phone", **owner.of)
    mine, both, tablets, bens = (make_domain(rf"{name}\.example") for name in ("mine", "both", "tablet", "bens"))
    _allow(mine, **owner.by_name)
    _allow(both, **owner.by_name, device=tablet)
    _allow(both, device=phone)
    _allow(tablets, device=tablet)
    others = {"user": ben, "group": make_group("TVs")}
    _allow(bens, **others)
    make_domain(r"everyone\.example", is_global=1)
    make_domain(r"never-checked\.example", mode="trusted")

    assert _shown(_sites(signed_in, owner)) == {
        "both.example": [BY_NAME, {"kind": "device", "device_name": "Phone"},
                         {"kind": "device", "device_name": "Tablet"}],
        "mine.example": [BY_NAME],
        "tablet.example": [{"kind": "device", "device_name": "Tablet"}],
    }
    everyones = _sites(signed_in, owner, "everyone")
    assert list(_shown(everyones)) == ["everyone.example", "never-checked.example"]
    assert everyones["page"]["total"] == 2


def test_always_allowed_sites_and_groups_of_them_are_there_too(signed_in, owner):
    access = {**NOBODY, f"{owner.kind}_ids": [owner.id]}
    for pattern, group, who in (("school.example", "", access), ("chat-a.example", "Chat app", access),
                                ("chat-b.example", "Chat app", access), ("news.example", "", NOBODY)):
        added = signed_in.post("/api/v1/allowlist", json={"pattern": pattern, "group": group, "note": "",
                                                          "access": who})
        assert added.status_code == 201, added.get_json()

    body = _sites(signed_in, owner)
    assert _shown(body) == {"Chat app": [BY_NAME], "school.example": [BY_NAME]}
    assert [row["type"] for row in body["items"]] == ["always_allow_group", "always_allow"]


def test_the_sites_come_in_pages(signed_in, owner):
    for number in range(30):
        _allow(make_domain(rf"d{number:02}\.example"), **owner.by_name)
    body = _sites(signed_in, owner, query="&page=2&per_page=25")
    assert list(_shown(body)) == [f"d{number}.example" for number in range(25, 30)]
    assert body["page"]["page"] == 2 and body["page"]["total"] == 30


def test_removing_takes_only_this_one_off_the_site(signed_in, owner):
    others = {"user": make_user("ben", "Ben"), "group": make_group("TVs")}
    site, other = make_domain(r"video\.example"), make_domain(r"library\.example")
    _allow(site, **owner.by_name)
    _allow(site, **others)
    _allow(other, **owner.by_name)

    status, notice = _remove(signed_in, owner, site)
    assert status == 200 and notice["code"] == "domains.take_off.done" and notice["params"] == {"name": "Ava"}
    assert _exec(f"SELECT {owner.kind}_id, domain_id FROM {owner.table} ORDER BY 1") == [
        (owner.id, other), (others[owner.kind], site)]
    assert _exec(f"SELECT {owner.other_kind}_id FROM {owner.other_kind}_domains") == [(others[owner.other_kind],)]
    assert _exec("SELECT COUNT(*) FROM domains WHERE id = ?", (site,)) == [(1,)], "the site itself stays"


@pytest.mark.parametrize("how", ["everyone", "trusted", "device"])
def test_removing_is_refused_where_it_would_change_nothing(signed_in, owner, how):
    site = make_domain(r"video\.example", is_global=int(how == "everyone"),
                       mode="trusted" if how == "trusted" else "splice")
    _allow(site, **owner.by_name, device=make_device(label="Tablet", **owner.of) if how == "device" else None)

    status, error = _remove(signed_in, owner, site)
    assert status == 409 and error["code"] == "domains.take_off.still_open"
    assert _exec(f"SELECT COUNT(*) FROM {owner.table}") == [(1,)]


def test_removing_someone_a_site_doesnt_name_or_what_isnt_there(signed_in, owner):
    site, builtin = make_domain(r"video\.example"), make_domain(r"player\.example", protected=1)
    _allow(builtin, **owner.by_name)
    assert _remove(signed_in, owner, site)[1]["code"] == "domains.take_off.not_named"
    gone = owner._replace(id=999)
    for whose, domain, code in ((owner, 999, "domains.not_found"), (gone, site, f"{owner.kind}s.not_found"),
                                (owner, builtin, "domains.not_found")):
        status, error = _remove(signed_in, whose, domain)
        assert (status, error["code"]) == (404, code)
    assert _exec(f"SELECT COUNT(*) FROM {owner.table}") == [(1,)]


def test_who_must_be_one_of_the_two(signed_in, owner):
    response = signed_in.get(f"{owner.path}?who=all")
    assert response.status_code == 400 and response.get_json()["error"]["field"] == "who"
