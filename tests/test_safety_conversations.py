"""Conversations a phone's filter let through (internal #535 step 7,
services/safety_conversations.py): the window waits on the shared tmpfs,
the worker's verdict turns a flagged one into a text alert, and one not
flagged leaves nothing behind. The texts here are made up and harmless;
the verdicts are written by the test, as the worker would."""
from __future__ import annotations

import json
import logging
import threading
import time

import pytest

from api_factories import make_device
from services import safety_conversations, safety_transcripts
from services.safety_conversations import ConversationFolder, ConversationWindow, SafetyConversations
from services.phone_clock import LATEST_MS
from services.safety_findings import Finding, SafetyFindings
from test_managed_devices import (  # noqa: F401
    KIDS_FRONT,
    Phone,
    _token,
    _with_conn,
    ca_file,
    enrolled,
    fresh_enrol_limiter,
    ready,
)
from test_safety_findings import _list, sender  # noqa: F401 -- fixture
from test_safety_media import scanning  # noqa: F401

CANARY = "optigate conversation canary 4f7a21"
SENT_MS = 1_765_000_000_000
BARS = SafetyConversations.BARS


class _Gate:
    def __init__(self) -> None:
        self.hot = False

    def alarm(self) -> bool:
        return self.hot


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    folder = tmp_path / "safety-jobs"
    folder.mkdir()
    monkeypatch.setattr(safety_transcripts, "JOBS", folder)
    monkeypatch.setattr(safety_conversations, "JOBS", folder)
    (folder / "heartbeat").write_text(str(int(time.time())))
    return folder


def _line(direction: str, text: str, sent_ms: int) -> dict:
    return {"direction": direction, "text": text, "sent_ms": sent_ms}


def _window(phone_id: str = "w-1", count: int = 3, last: str = "made-up text last",
            risks: tuple[str, ...] = ("grooming", "bullying")) -> dict:
    lines = [_line("in" if index % 2 else "out", f"made-up text {index}", SENT_MS + index) for index in range(count - 1)]
    return {"id": phone_id, "party": "Sam", "lines": [*lines, _line("in", last, SENT_MS + count)],
            "risks": list(risks)}


def _send(phone, window: dict):
    return phone.send("POST", "/safety/conversations", window)


def _waiting(jobs) -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted((jobs / "conversations").glob("*.window"))]


def _verdict(jobs, grooming: float, bullying: float, token: str | None = None) -> None:
    for window in _waiting(jobs):
        name = token or window["token"]
        (jobs / "conversations" / f"{window['token']}.verdict").write_text(
            json.dumps({"token": name, "risks": {"grooming": grooming, "bullying": bullying}}))


def _step(gate: _Gate | None = None) -> None:
    _with_conn(lambda conn: SafetyConversations(conn, gate=gate or _Gate()).step())


def _alerts(client, device) -> list[dict]:
    return _list(client, device)


def _record(client, device, alert_id) -> dict:
    return client.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open").get_json()["alert"]["record"]


def test_a_window_waits_for_the_worker_in_memory(scanning, jobs):
    _device, phone = scanning

    response = _send(phone, _window())

    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"received": "w-1"}
    [left] = _waiting(jobs)
    assert [line["text"] for line in left["lines"]] == ["made-up text 0", "made-up text 1", "made-up text last"]
    assert len(left["token"]) == 32 and left["party"] == "Sam"


@pytest.mark.parametrize("wanted, status, waiting", [("", 200, 0), ("no", 200, 0), ("yes", 200, 1)])
def test_a_box_without_the_checker_drops_a_window_and_one_whose_checker_stopped_keeps_it(
        scanning, jobs, monkeypatch, wanted, status, waiting):
    _device, phone = scanning
    (jobs / "heartbeat").unlink()
    monkeypatch.setenv("SAFETY_CHECKER", wanted)

    response = _send(phone, _window())

    assert (response.status_code, len(_waiting(jobs))) == (status, waiting)


def test_a_flagged_window_becomes_a_text_alert_and_is_deleted(scanning, jobs, signed_in, sender):
    device, phone = scanning
    _send(phone, _window(count=20))

    _verdict(jobs, grooming=BARS["grooming"], bullying=0.02)
    _step()

    [alert] = _alerts(signed_in, device)
    assert (alert["kind"], alert["category"], alert["found_in"], alert["party"]) == ("other_flag", "grooming", "text", "Sam")
    record = _record(signed_in, device, alert["id"])
    assert (record["flagged_by"], record["categories"], record["text"], record["after"]) == (
        "conversation", ["grooming"], "made-up text last", [])
    assert len(record["before"]) == 19
    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]
    assert list((jobs / "conversations").iterdir()) == []


def test_the_text_that_tripped_the_filter_is_marked_with_those_after_it(scanning, jobs, signed_in, sender):
    device, phone = scanning
    _send(phone, {**_window(count=20), "tripped": 14})

    _verdict(jobs, grooming=BARS["grooming"], bullying=0.02)
    _step()

    [alert] = _alerts(signed_in, device)
    record = _record(signed_in, device, alert["id"])
    assert (record["text"], len(record["before"]), len(record["after"])) == ("made-up text 14", 14, 5)
    assert record["after"][-1]["text"] == "made-up text last"


def test_both_risks_flag_one_alert_the_most_serious_first(scanning, jobs, signed_in, sender):
    device, phone = scanning
    _send(phone, _window())

    _verdict(jobs, grooming=0.99, bullying=BARS["bullying"])
    _step()

    [alert] = _alerts(signed_in, device)
    assert alert["category"] == "grooming"
    assert _record(signed_in, device, alert["id"])["categories"] == ["grooming", "bullying"]


def test_a_window_not_flagged_leaves_nothing(scanning, jobs, signed_in, sender, caplog):
    device, phone = scanning
    caplog.set_level(logging.DEBUG)
    _send(phone, _window(last=CANARY))

    _verdict(jobs, grooming=0.2, bullying=0.1)
    _step()

    assert _alerts(signed_in, device) == []
    assert sender.sent == []
    assert list((jobs / "conversations").iterdir()) == []
    dump = _with_conn(lambda conn: "\n".join(conn.iterdump()))
    assert CANARY not in dump
    assert CANARY not in caplog.text


def test_a_category_turned_off_isnt_raised_and_both_off_isnt_even_kept(scanning, jobs, signed_in, sender):
    device, phone = scanning
    categories = f"/api/v1/devices/{device}/managed/safety/categories"
    assert signed_in.put(categories, json={"category": "grooming", "handling": "off"}).status_code == 200
    _send(phone, _window())
    _verdict(jobs, grooming=0.99, bullying=0.1)
    _step()
    assert _alerts(signed_in, device) == []

    assert signed_in.put(categories, json={"category": "bullying", "handling": "off"}).status_code == 200
    assert _send(phone, _window("w-2")).status_code == 200
    assert not (jobs / "conversations").exists() or _waiting(jobs) == []


def test_only_the_risks_the_filter_tripped_on_are_judged_or_raised(scanning, jobs, signed_in, sender):
    device, phone = scanning
    _send(phone, _window(risks=("bullying",)))
    assert _waiting(jobs)[0]["risks"] == ["bullying"]

    _verdict(jobs, grooming=0.99, bullying=0.2)
    _step()

    assert _alerts(signed_in, device) == []


def test_a_risk_turned_off_is_left_out_of_the_window(scanning, jobs, signed_in):
    device, phone = scanning
    categories = f"/api/v1/devices/{device}/managed/safety/categories"
    assert signed_in.put(categories, json={"category": "grooming", "handling": "off"}).status_code == 200

    _send(phone, _window())

    assert _waiting(jobs)[0]["risks"] == ["bullying"]


def test_just_under_the_bar_raises_nothing(scanning, jobs, signed_in):
    device, phone = scanning
    _send(phone, _window())

    _verdict(jobs, grooming=SafetyConversations.BARS["grooming"] - 0.01, bullying=0.0)
    _step()

    assert _alerts(signed_in, device) == []


def test_a_listed_category_is_kept_without_a_push(scanning, jobs, signed_in, sender):
    device, phone = scanning
    categories = f"/api/v1/devices/{device}/managed/safety/categories"
    assert signed_in.put(categories, json={"category": "bullying", "handling": "list"}).status_code == 200
    _send(phone, _window())

    _verdict(jobs, grooming=0.1, bullying=BARS["bullying"])
    _step()

    assert [alert["category"] for alert in _alerts(signed_in, device)] == ["bullying"]
    assert sender.sent == []


def test_the_same_window_sent_again_alerts_once(scanning, jobs, signed_in, sender):
    device, phone = scanning
    for _ in range(2):
        _send(phone, _window())
        _verdict(jobs, grooming=BARS["grooming"], bullying=0.0)
        _step()

    assert len(_alerts(signed_in, device)) == 1
    assert len(sender.sent) == 1


def test_a_verdict_for_another_token_or_without_numbers_raises_nothing(scanning, jobs, signed_in):
    device, phone = scanning
    _send(phone, _window())
    _verdict(jobs, grooming=0.99, bullying=0.99, token="0" * 32)
    _step()

    _send(phone, _window("w-2"))
    [left] = _waiting(jobs)
    (jobs / "conversations" / f"{left['token']}.verdict").write_text(json.dumps({"token": left["token"], "error": "failed"}))
    _step()

    assert _alerts(signed_in, device) == []
    assert list((jobs / "conversations").iterdir()) == []


def test_the_largest_window_fits_on_both_sides(scanning, jobs):
    _device, phone = scanning
    emoji = "😀" * 512
    window = {"id": "w-1", "party": "Sam", "lines": [_line("in", emoji, SENT_MS + index) for index in range(20)],
              "risks": ["grooming", "bullying"]}

    assert _send(phone, window).status_code == 200

    [path] = (jobs / "conversations").glob("*.window")
    assert path.stat().st_size <= 256 * 1024


def test_a_failing_transcript_round_doesnt_stop_the_conversations(monkeypatch):
    import safety_transcriber

    def broken(self):
        raise RuntimeError("made-up failure")

    rounds = []
    monkeypatch.setattr(safety_transcriber.Transcripts, "step", broken)
    monkeypatch.setattr(safety_transcriber.SafetyConversations, "step", lambda self: rounds.append(1))
    stop = threading.Event()

    thread = safety_transcriber.start(interval=60, stop_event=stop)
    for _ in range(100):
        if rounds:
            break
        time.sleep(0.05)
    stop.set()
    thread.join(timeout=5)

    assert rounds


def test_too_many_waiting_are_refused_until_judged(scanning, jobs):
    _device, phone = scanning
    for index in range(SafetyConversations.MAX_WAITING_PER_PHONE):
        assert _send(phone, _window(f"w-{index}")).status_code == 200

    response = _send(phone, _window("w-extra"))

    assert response.status_code == 503
    assert len(_waiting(jobs)) == SafetyConversations.MAX_WAITING_PER_PHONE


def test_a_window_waits_six_hours_at_most(scanning, jobs):
    _device, phone = scanning
    _send(phone, _window())
    later = time.time() + SafetyConversations.MAX_WAIT_SECONDS + 1

    _with_conn(lambda conn: SafetyConversations(conn, gate=_Gate(), now=lambda: later).step())

    assert list((jobs / "conversations").iterdir()) == []


def test_the_worker_waits_while_the_box_is_hot(scanning, jobs):
    _device, phone = scanning
    _send(phone, _window())
    gate = _Gate()
    gate.hot = True

    _step(gate)
    assert (jobs / "pause").exists()

    gate.hot = False
    _step(gate)
    assert not (jobs / "pause").exists()


def test_the_worker_is_let_go_once_nothing_waits(jobs):
    (jobs / "pause").touch()

    _step()

    assert not (jobs / "pause").exists()


def test_a_window_the_dashboard_didnt_seal_raises_nothing(scanning, jobs, signed_in, sender):
    device, phone = scanning
    _send(phone, _window())
    [left] = _waiting(jobs)
    forged = {**left, "lines": [{**left["lines"][0], "text": "made up by the worker"}]}
    (jobs / "conversations" / f"{left['token']}.window").write_text(json.dumps(forged))
    _verdict(jobs, grooming=0.99, bullying=0.99)

    _step()

    assert _alerts(signed_in, device) == []
    assert sender.sent == []
    assert list((jobs / "conversations").iterdir()) == []


@pytest.mark.parametrize("seal", ["\u00e9", "\ud800"], ids=["accented", "half-a-character"])
def test_a_seal_the_dashboard_could_never_write_is_refused(scanning, jobs, seal):
    _device, phone = scanning
    _send(phone, _window())
    [left] = _waiting(jobs)
    (jobs / "conversations" / f"{left['token']}.window").write_text(json.dumps({**left, "seal": seal}))

    _step()

    assert list((jobs / "conversations").iterdir()) == []


def test_a_verdict_left_without_its_window_is_deleted(jobs):
    stray = jobs / "conversations"
    stray.mkdir()
    (stray / f"{'a' * 32}.verdict").write_text(json.dumps({"token": "a" * 32, "risks": {}}))

    _step()

    assert list(stray.iterdir()) == []


@pytest.mark.parametrize("change", [
    pytest.param({"lines": []}, id="no-texts"),
    pytest.param({"lines": [_line("in", "a", 1)] * 21}, id="too-many-texts"),
    pytest.param({"lines": [_line("sideways", "a", 1)]}, id="unknown-direction"),
    pytest.param({"lines": [_line("in", "a" * 513, 1)]}, id="text-too-long"),
    pytest.param({"lines": [{"direction": "in", "text": "a"}]}, id="text-without-time"),
    pytest.param({"id": "not an id!"}, id="bad-id"),
    pytest.param({"party": 7}, id="party-not-text"),
    pytest.param({"risks": []}, id="no-risks"),
    pytest.param({"risks": ["violence"]}, id="unknown-risk"),
    pytest.param({"risks": "grooming"}, id="risks-not-a-list"),
    pytest.param({"tripped": 3}, id="tripped-past-the-texts"),
    pytest.param({"tripped": -1}, id="tripped-before-the-texts"),
    pytest.param({"tripped": True}, id="tripped-not-a-number"),
    pytest.param({"tripped": "1"}, id="tripped-as-text"),
])
def test_a_window_that_isnt_well_formed_is_refused(scanning, jobs, change):
    _device, phone = scanning

    assert _send(phone, {**_window(), **change}).status_code == 400
    assert not (jobs / "conversations").exists()


def test_a_window_needs_a_signed_phone(api_client, jobs):
    assert api_client.post("/managed/api/v1/safety/conversations", json=_window(),
                           headers=KIDS_FRONT).status_code in (401, 403)


def test_a_window_becomes_a_finding_the_phone_could_not_send():
    window = ConversationWindow.from_json(_window())

    finding = window.finding(["bullying"])

    assert isinstance(finding, Finding) and finding.conversation and finding.message
    assert finding.phone_id == "conv-w-1"
    with pytest.raises(ValueError):
        Finding.from_json({"id": "w-1", "kind": "other_flag", "category": "bullying", "found_ms": SENT_MS,
                           "record": finding.record})


def test_a_window_keeps_where_its_tripped_text_is_and_an_older_phones_means_its_last():
    tripped = ConversationWindow.from_json({**_window(), "tripped": 1})
    older = ConversationWindow.from_json(_window())

    assert ConversationWindow.from_json(tripped.to_json()).tripped == 1
    assert "tripped" not in older.to_json()
    assert tripped.only(["grooming"]).tripped == 1
    assert (older.finding(["grooming"]).record["text"], older.finding(["grooming"]).record["after"]) == (
        "made-up text last", [])


@pytest.mark.parametrize(("before", "after", "kept"), [
    pytest.param(5, 14, True, id="19-around"),
    pytest.param(6, 14, False, id="20-around"),
])
def test_a_conversations_alert_has_at_most_19_texts_around_its_own(before, after, kept):
    finding = ConversationWindow.from_json({**_window(count=20), "tripped": 5}).finding(["grooming"])
    record = {**finding.record, "before": [_line("in", "a", 1)] * before, "after": [_line("in", "a", 1)] * after}

    if kept:
        assert Finding(finding.phone_id, finding.kind, finding.category, finding.found_ms, record).conversation
    else:
        with pytest.raises(ValueError):
            Finding(finding.phone_id, finding.kind, finding.category, finding.found_ms, record)


def test_the_folder_reads_only_tokens_it_could_have_written(jobs):
    folder = ConversationFolder(jobs)
    folder.leave("b" * 32, {"lines": []})
    (jobs / "conversations" / "not-a-token.window").write_text("{}")
    (jobs / "conversations" / f"{'c' * 32}.window").write_text("not json")

    assert [token for token, _ in folder.windows()] == ["b" * 32]
    assert not (jobs / "conversations" / f"{'c' * 32}.window").exists()


@pytest.fixture
def second_phone(scanning, signed_in, api_client):
    device = make_device(mac="02:00:00:00:00:99")
    phone = Phone(api_client)
    assert phone.enrol(_token(device)).status_code == 201
    signed_in.put(f"/api/v1/devices/{device}/managed/safety", json={"scanning": True})
    return device, phone


def _forget(device: int) -> None:
    _with_conn(lambda conn: conn.execute("DELETE FROM managed_devices WHERE device_id = ?", (device,)))


def test_a_phone_no_longer_managed_doesnt_hold_up_the_others(scanning, second_phone, jobs, signed_in, sender):
    gone, phone = scanning
    other, other_phone = second_phone
    _send(phone, _window("w-gone"))
    _send(other_phone, _window("w-other"))
    _verdict(jobs, grooming=BARS["grooming"], bullying=0.02)
    _forget(gone)

    _step()

    assert len(_alerts(signed_in, other)) == 1
    assert list((jobs / "conversations").iterdir()) == []


def test_a_window_whose_alert_cant_be_kept_doesnt_hold_up_the_others(scanning, jobs, signed_in, sender, monkeypatch):
    device, phone = scanning
    _send(phone, _window("w-bad"))
    _send(phone, _window("w-good"))
    _verdict(jobs, grooming=BARS["grooming"], bullying=0.02)
    receive = SafetyFindings.receive

    def fails_for_one(self, managed_id, device_id, findings):
        if findings[0].phone_id == "conv-w-bad":
            raise RuntimeError("the database is busy")
        return receive(self, managed_id, device_id, findings)

    monkeypatch.setattr(SafetyFindings, "receive", fails_for_one)

    with pytest.raises(RuntimeError):
        _step()

    assert len(_alerts(signed_in, device)) == 1
    assert [window["id"] for window in _waiting(jobs)] == ["w-bad"], "kept for the next round"

    later = time.time() + SafetyConversations.MAX_WAIT_SECONDS + 1
    with pytest.raises(RuntimeError):
        _with_conn(lambda conn: SafetyConversations(conn, gate=_Gate(), now=lambda: later).step())
    assert _waiting(jobs) == [], "but not for ever"


def test_a_text_dated_past_the_year_3000_is_refused(scanning, jobs):
    _device, phone = scanning
    window = _window()
    window["lines"][-1]["sent_ms"] = LATEST_MS + 1

    assert _send(phone, window).status_code == 400
