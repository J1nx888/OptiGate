"""Phase 2 of protection away from home, slice 3's box side (internal #214,
the internal design notes, "Install approvals"): each person's
list of approved and turned-down apps, what a managed phone reports, the
parents' alert, and the device page's decisions."""
from __future__ import annotations

import pytest

from api_factories import make_user
from ntfy_sender import NtfyError, NtfySender
from services.app_approvals import OFF_VERSION
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _backup_and_restore, _token, _with_conn, ca_file, fresh_enrol_limiter, ready,
)

CHROME = {"package": "com.android.chrome", "label": "Chrome", "preloaded": True, "pausable": True}
DIALER = {"package": "com.android.dialer", "label": "Phone", "preloaded": True, "pausable": False}
GAME = {"package": "com.example.game", "label": "A Game", "preloaded": False, "pausable": True}
CHAT = {"package": "com.example.chat", "label": "Chat", "preloaded": False, "pausable": True}


class _Sender:
    """Records alerts instead of sending them."""

    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, str]] = []
        self.fail = fail

    def send(self, message: str, click: str = "") -> None:
        if self.fail:
            raise NtfyError("ntfy alert not delivered: timed out")
        self.sent.append((message, click))


@pytest.fixture
def sender(monkeypatch):
    recorder = _Sender()
    monkeypatch.setattr(NtfySender, "from_settings", classmethod(lambda cls, conn, **kwargs: recorder))
    return recorder


@pytest.fixture
def person():
    return make_user(username="alex", display_name="Alex")


@pytest.fixture
def phone(ready, person, api_client):
    """A managed phone that belongs to Alex."""
    _with_conn(lambda conn: conn.execute("UPDATE devices SET user_id = ? WHERE id = ?", (person, ready)))
    phone = Phone(api_client)
    assert phone.enrol(_token(ready)).status_code == 201
    return ready, phone


def _report(phone, *apps):
    response = phone.send("POST", "/apps", {"apps": list(apps)})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _decide(client, device, *decisions):
    body = {"decisions": [{"package": p, "decision": d} for p, d in decisions]}
    return client.post(f"/api/v1/devices/{device}/managed/apps/decisions", json=body)


def _apps(client, device):
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["apps"]


# ---- what a phone applies ----

def test_a_new_phone_has_nothing_decided(phone):
    _device, app = phone

    policy = app.send("GET", "/apps").get_json()

    assert policy["on"] is True
    assert policy["approved"] == [] and policy["not_approved"] == []


def test_a_phone_without_a_person_has_approvals_off(ready, api_client):
    app = Phone(api_client)
    assert app.enrol(_token(ready)).status_code == 201

    assert app.send("GET", "/apps").get_json() == {"on": False, "version": OFF_VERSION, "approved": [],
                                                   "not_approved": []}
    assert app.heartbeat().get_json()["policy"]["apps"] == OFF_VERSION


def test_the_heartbeat_says_when_the_list_changed(phone, signed_in, sender):
    device, app = phone
    _report(app, GAME)
    before = app.heartbeat().get_json()["policy"]["apps"]

    assert _decide(signed_in, device, ("com.example.game", "approved")).status_code == 200

    after = app.heartbeat().get_json()["policy"]["apps"]
    assert after != before and after != OFF_VERSION
    assert app.send("GET", "/apps").get_json()["version"] == after


# ---- reports, the review and alerts ----

def test_the_first_report_is_the_review_and_sends_no_alert(phone, signed_in, sender):
    device, app = phone

    _report(app, CHROME, DIALER, GAME)

    assert sender.sent == []
    apps = _apps(signed_in, device)
    assert apps["person"]["name"] == "Alex" and apps["on"] is True
    assert {a["package"]: a["review"] for a in apps["apps"]} == {
        "com.android.chrome": True, "com.android.dialer": True, "com.example.game": True,
    }
    assert all(a["decision"] is None for a in apps["apps"])


def test_a_later_install_alerts_the_parents_once(phone, sender, monkeypatch):
    device, app = phone
    monkeypatch.setenv("DASHBOARD_URL", "https://192.168.1.200:8787")
    _report(app, CHROME)

    _report(app, CHROME, GAME)
    _report(app, CHROME, GAME)

    assert len(sender.sent) == 1
    message, click = sender.sent[0]
    assert "Alex wants to use A Game" in message
    assert click.endswith(f"/app/devices/{device}#apps")


def test_no_alert_for_an_app_android_wont_pause_or_one_already_decided(phone, signed_in, sender):
    device, app = phone
    _report(app, CHROME, GAME)
    assert _decide(signed_in, device, ("com.example.game", "not_approved")).status_code == 200

    _report(app, CHROME)
    _report(app, CHROME, GAME, {**DIALER, "package": "com.android.launcher"})

    assert sender.sent == []


def test_a_failed_alert_is_tried_again_on_the_next_report(phone, sender):
    _device, app = phone
    _report(app, CHROME)
    sender.fail = True
    _report(app, CHROME, GAME)

    sender.fail = False
    _report(app, CHROME, GAME)

    assert len(sender.sent) == 1
    events = _with_conn(lambda conn: conn.execute(
        "SELECT message FROM system_events WHERE source = 'app-approvals'").fetchall())
    assert len(events) == 1


def test_no_alert_while_approvals_are_off(phone, signed_in, sender):
    device, app = phone
    _report(app, CHROME)
    assert signed_in.put(f"/api/v1/devices/{device}/managed/apps/approvals", json={"on": False}).status_code == 200

    policy = _report(app, CHROME, GAME)

    assert sender.sent == []
    assert policy["on"] is False and policy["version"] == OFF_VERSION


def test_an_app_gone_from_the_phone_leaves_its_list(phone, signed_in):
    device, app = phone
    _report(app, CHROME, GAME)

    _report(app, CHROME)

    assert [a["package"] for a in _apps(signed_in, device)["apps"]] == ["com.android.chrome"]



def test_an_empty_report_doesnt_start_the_review_again(phone, signed_in, sender):
    device, app = phone
    _report(app, CHROME)

    _report(app)
    _report(app, CHROME, GAME)

    assert len(sender.sent) == 1
    assert {a["package"]: a["review"] for a in _apps(signed_in, device)["apps"]} == {
        "com.android.chrome": True, "com.example.game": False,
    }


def test_a_report_leaves_out_what_isnt_a_package_and_keeps_the_rest(phone, signed_in):
    device, app = phone

    response = app.send("POST", "/apps", {"apps": [{**GAME, "package": "not a package"}, CHROME]})

    assert response.status_code == 200
    assert [a["package"] for a in _apps(signed_in, device)["apps"]] == [CHROME["package"]]


def test_an_unknown_phone_cant_report(ready, api_client):
    stranger = Phone(api_client, address="10.214.0.9")

    assert stranger.send("POST", "/apps", {"apps": [GAME]}).status_code == 403
    assert stranger.send("GET", "/apps").status_code == 403


# ---- a parent's decisions ----

def test_decisions_reach_the_phone(phone, signed_in, sender):
    device, app = phone
    _report(app, CHROME, GAME, CHAT)

    response = _decide(signed_in, device, ("com.android.chrome", "approved"), ("com.example.game", "not_approved"))

    assert response.status_code == 200, response.get_json()
    policy = app.send("GET", "/apps").get_json()
    assert policy["approved"] == ["com.android.chrome"]
    assert policy["not_approved"] == ["com.example.game"]
    decisions = {a["package"]: a["decision"] for a in _apps(signed_in, device)["apps"]}
    assert decisions == {"com.android.chrome": "approved", "com.example.game": "not_approved", "com.example.chat": None}


def test_a_decision_can_be_changed(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _decide(signed_in, device, ("com.example.game", "not_approved")).status_code == 200

    assert _decide(signed_in, device, ("com.example.game", "approved")).status_code == 200

    assert app.send("GET", "/apps").get_json()["approved"] == ["com.example.game"]


def test_an_approval_covers_the_childs_other_phones(phone, person, signed_in, api_client, sender):
    device, app = phone
    _report(app, GAME)
    assert _decide(signed_in, device, ("com.example.game", "approved")).status_code == 200

    from api_factories import make_device
    second = make_device(mac="aa:bb:cc:dd:ee:02", label="Second phone", user_id=person)
    other = Phone(api_client)
    assert other.enrol(_token(second)).status_code == 201

    assert other.send("GET", "/apps").get_json()["approved"] == ["com.example.game"]
    _report(other, CHROME)
    _report(other, CHROME, GAME)
    assert sender.sent == []


def test_an_app_android_wont_pause_cant_be_turned_down(phone, signed_in):
    device, app = phone
    _report(app, DIALER)

    response = _decide(signed_in, device, ("com.android.dialer", "not_approved"))

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "managed.apps.always_allowed"


def test_only_apps_the_phone_reported_can_be_decided(phone, signed_in):
    device, app = phone
    _report(app, CHROME)

    response = _decide(signed_in, device, ("com.example.game", "approved"))

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "managed.apps.unknown_app"


def test_an_uninstalled_app_a_parent_turned_down_can_be_approved_again(phone, signed_in):
    device, app = phone
    _report(app, CHROME, GAME)
    assert _decide(signed_in, device, ("com.example.game", "not_approved")).status_code == 200
    _report(app, CHROME)

    listed = {a["package"]: a for a in _apps(signed_in, device)["apps"]}
    assert listed["com.android.chrome"]["on_phone"] is True
    gone = listed["com.example.game"]
    assert gone["on_phone"] is False and gone["decision"] == "not_approved" and gone["label"] == GAME["label"]

    assert _decide(signed_in, device, ("com.example.game", "approved")).status_code == 200
    assert app.send("GET", "/apps").get_json()["approved"] == ["com.example.game"]


def test_decisions_need_a_person(ready, api_client, signed_in):
    app = Phone(api_client)
    assert app.enrol(_token(ready)).status_code == 201
    _report(app, GAME)

    response = _decide(signed_in, ready, ("com.example.game", "approved"))

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.apps.no_person"


def test_signed_out_cant_decide(phone, api_client):
    device, _app = phone
    stranger = api_client.application.test_client()

    assert _decide(stranger, device, ("com.example.game", "approved")).status_code == 401


# ---- backups ----

def test_backups_carry_each_persons_list_and_switch(phone, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _decide(signed_in, device, ("com.example.game", "not_approved")).status_code == 200
    assert signed_in.put(f"/api/v1/devices/{device}/managed/apps/approvals", json={"on": False}).status_code == 200

    data = _backup_and_restore()

    assert [(r["package"], r["decision"]) for r in data["app_approvals"]] == [("com.example.game", "not_approved")]
    assert "managed_device_apps" not in data
    row = _with_conn(lambda conn: conn.execute("SELECT app_approvals FROM users WHERE username = 'alex'").fetchone())
    assert row["app_approvals"] == 0


def test_an_older_backup_keeps_this_boxs_lists_by_username(phone, person, signed_in):
    device, app = phone
    _report(app, GAME)
    assert _decide(signed_in, device, ("com.example.game", "approved")).status_code == 200

    def as_format_15(data):
        data["format_version"] = 15
        del data["app_approvals"]
        for user in data["users"]:
            user.pop("app_approvals", None)
            if user["username"] == "alex":
                user["id"] = 77  # the backup's id for the same person differs
        for row in data["devices"]:
            if row["user_id"] == person:
                row["user_id"] = 77

    _backup_and_restore(as_format_15)

    rows = _with_conn(lambda conn: conn.execute("SELECT user_id, package FROM app_approvals").fetchall())
    assert [(r["user_id"], r["package"]) for r in rows] == [(77, "com.example.game")]


def test_turning_approvals_on_and_off(phone, signed_in):
    device, app = phone

    off = signed_in.put(f"/api/v1/devices/{device}/managed/apps/approvals", json={"on": False})
    assert off.get_json()["notice"]["code"] == "managed.apps.off"
    assert app.send("GET", "/apps").get_json()["on"] is False

    on = signed_in.put(f"/api/v1/devices/{device}/managed/apps/approvals", json={"on": True})
    assert on.get_json()["notice"]["code"] == "managed.apps.on"
    assert app.send("GET", "/apps").get_json()["on"] is True

