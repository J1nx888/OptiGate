"""Live network-card loss monitoring (internal #148): the poller log reader
(dashboard/nic_live_recorder.py), the per-second rows, the switch and
the Network card's view (dashboard/services/nic_live.py), and the API."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

import db
import diagnostic_poller_status
import nic_live_recorder as rec
from services import health as health_service
from services import nic_live
from services.result import ServiceError

REPO = Path(__file__).resolve().parent.parent
SOFT = "0000abcd 00000000 00000001|0000beef 00000000 00000000"


def _line(second: str, rxp: int, rxm: int = 0, rxd: int = 0, iface: str = "enp1s0", ms: str = "412") -> str:
    """A counters line exactly as diagnostic-poller writes it."""
    return (f"{second[:-1]}.{ms}Z iface={iface} soft={SOFT} rxm={rxm} rxd={rxd} txe=0 load=0.10 0.20 0.30 "
            f"fwd=1/1/0/0 link=1/up/1000/full ctn=42 rxp={rxp} rxb={rxp * 900} txp=10 txb=9000 bql=0 rq=0 ct=x|y")


def _sec(n: int) -> str:
    return f"2026-11-03T14:00:{n:02d}Z"


def test_the_poller_still_logs_the_fields_this_reads():
    script = (REPO / "diagnostic-poller" / "optigate-diagnostic-poller.sh").read_text()
    assert 'line="iface=${iface:-none} soft=$soft rxm=$rxm rxd=$rxd' in script
    assert " rxp=$rxp " in script


def test_a_counters_line_parses_and_anything_else_does_not():
    sample = rec.Sample.parse(_line(_sec(3), 900, 2, 1))
    assert sample == rec.Sample(_sec(3), "enp1s0", 900, 2, 1)
    assert rec.Sample.parse("2026-11-03T14:00:03.412Z GAP no sample for 2100ms") is None
    assert rec.Sample.parse("2026-11-03T14:00:03.412Z flows -") is None
    assert rec.Sample.parse(_line(_sec(3), 900).replace("rxm=0", "rxm=?")) is None
    assert rec.Sample.parse(_line(_sec(3), 900)[:60]) is None


def test_each_second_is_the_difference_of_its_last_counters():
    counter = rec.IntervalCounter()
    done = []
    for line in (_line(_sec(1), 100), _line(_sec(1), 150, ms="800"), _line(_sec(2), 400, 1),
                 _line(_sec(2), 900, 3, ms="600"), _line(_sec(5), 1000, 3)):
        done += counter.add(rec.Sample.parse(line))
    # Second 1 has no counters from before it; 3 and 4 had no line, so no change.
    assert done == [rec.Interval(_sec(2), 750, 3, 0)]
    assert counter.due(_sec(5)) == []
    assert counter.due(_sec(6)) == [rec.Interval(_sec(5), 100, 0, 0)]
    done = counter.add(rec.Sample.parse(_line(_sec(8), 1300, 4)))
    assert done == [] and counter.due(_sec(9)) == [rec.Interval(_sec(8), 300, 1, 0)]


@pytest.mark.parametrize("change", [{"rxp": 10}, {"rxm": 0, "rxp": 2000}, {"iface": "wlan0", "rxp": 2000}])
def test_a_reset_counter_or_another_card_starts_again(change):
    counter = rec.IntervalCounter()
    counter.add(rec.Sample.parse(_line(_sec(1), 1000, 5)))
    counter.add(rec.Sample.parse(_line(_sec(2), 1100, 5)))
    values = {"rxp": 1100, "rxm": 5, **change}
    assert counter.add(rec.Sample.parse(_line(_sec(3), values["rxp"], values["rxm"],
                                              iface=values.get("iface", "enp1s0")))) == []
    assert counter.due(_sec(9)) == []


def test_the_log_is_read_from_where_monitoring_started_and_across_a_rotation(tmp_path):
    log = tmp_path / "diagnostic-poller.log"
    log.write_text("old line\n")
    tail = rec.LogTail(log)
    assert tail.open_at_end()
    with log.open("a") as f:
        f.write("one\ntwo\nthree is half")
    assert tail.lines() == ["one", "two"]
    with log.open("a") as f:
        f.write(" written\n")
    assert tail.lines() == ["three is half written"]
    with log.open("a") as f:
        f.write("last of the old file\n")
    log.rename(tmp_path / "diagnostic-poller.log.1")
    log.write_text("first of the new file\n")
    assert tail.lines() == ["last of the old file", "first of the new file"]


def test_no_log_means_nothing_is_read(tmp_path, conn):
    _on(conn)
    assert rec.NicLiveRecorder(tmp_path / "missing.log").tick(conn) == 0


def _on(conn, until: str = "2999-01-01T00:00:00Z"):
    db.set_setting(conn, rec.UNTIL_SETTING, until)


def _rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT second, rx_packets, rx_missed, rx_dropped FROM nic_live_samples ORDER BY second")]


def test_the_recorder_reads_only_while_monitoring_is_on(tmp_path, conn):
    log = tmp_path / "diagnostic-poller.log"
    log.write_text(_line(_sec(0), 50) + "\n")
    recorder = rec.NicLiveRecorder(log)
    with log.open("a") as f:
        f.write(_line(_sec(1), 100) + "\n" + _line(_sec(2), 300, 2) + "\n")
    assert recorder.tick(conn, _sec(10)) == 0, "off: nothing read"

    _on(conn)
    recorder.tick(conn, _sec(10))
    with log.open("a") as f:
        f.write(_line(_sec(11), 400) + "\n" + _line(_sec(12), 1000, 1) + "\n" + _line(_sec(13), 1200, 1) + "\n")
    recorder.tick(conn, _sec(14))
    assert _rows(conn) == [(_sec(12), 600, 1, 0)], "the lines from before it was on are not read"
    recorder.tick(conn, _sec(16))
    assert _rows(conn)[-1] == (_sec(13), 200, 0, 0)


def test_rows_are_kept_24_hours_whether_on_or_off(conn):
    rec.store(conn, [rec.Interval("2026-11-02T13:59:59Z", 1, 0, 0), rec.Interval("2026-11-02T14:00:01Z", 2, 0, 0)])
    rec.NicLiveRecorder(Path("/nonexistent")).tick(conn, "2026-11-03T14:00:00Z")
    assert [r[0] for r in _rows(conn)] == ["2026-11-02T14:00:01Z"]


@pytest.fixture
def collector(monkeypatch):
    state = {"state": "running"}
    monkeypatch.setattr(diagnostic_poller_status, "status", lambda *a, **k: dict(state))
    return state


def test_turning_on_lasts_an_hour_and_needs_the_collector(conn, collector):
    monitor = nic_live.NicLiveMonitor(conn)
    collector["state"] = "stale"
    with pytest.raises(ServiceError) as refused:
        monitor.turn_on()
    assert refused.value.code == "health.nic_live.no_collector" and not monitor.on()

    collector["state"] = "running"
    assert monitor.turn_on().code == "health.nic_live.on"
    until = db.get_setting(conn, rec.UNTIL_SETTING)
    assert until == rec.shift(db.get_setting(conn, rec.STARTED_SETTING), 3600)
    assert monitor.on() and monitor.minutes_left() == 60
    assert not monitor.on(rec.shift(until, 1)), "it switches itself off"


def test_turning_off_keeps_the_samples(conn, collector):
    monitor = nic_live.NicLiveMonitor(conn)
    monitor.turn_on()
    rec.store(conn, [rec.Interval(db.now_iso(), 100, 1, 0)])
    assert monitor.turn_off().code == "health.nic_live.off"
    view = monitor.view()
    assert not view["on"] and view["until"] is None
    assert view["total"] == 1 and view["lossy_total"] == 1 and len(view["chart"]) == 1


def _seconds(*rows):
    return [nic_live.Second(_sec(i), packets, lost) for i, (packets, lost) in enumerate(rows)]


def test_losses_at_light_traffic_or_in_a_run_are_worth_a_look():
    burst = _seconds((10000, 3), (9000, 0), (2000, 1), (10000, 2), (9500, 4), (9800, 1), (100, 0))
    flagged = nic_live.flagged_seconds(burst)
    # Second 0: at full speed, alone. Second 2: at a fifth of the peak. 3-5: three in a row.
    assert flagged == {_sec(2), _sec(3), _sec(4), _sec(5)}
    assert nic_live.flagged_seconds([]) == set()


def test_the_view_charts_the_newest_half_hour_and_lists_every_lossy_second(conn):
    start = "2026-11-03T13:00:00Z"
    rows = [rec.Interval(rec.shift(start, i), 5000, 1 if i in (0, 2000, 2001, 2002) else 0, 0)
            for i in range(0, 2400)]
    rec.store(conn, rows)
    view = nic_live.NicLiveMonitor(conn).view()
    assert len(view["chart"]) == 1801 and view["chart"][0]["at"] == rec.shift(start, 599)
    assert [r["at"] for r in view["lossy"]] == [rec.shift(start, i) for i in (2002, 2001, 2000, 0)]
    assert [r["flagged"] for r in view["lossy"]] == [True, True, True, False]


# ---- API and Overview ----

@pytest.fixture
def api_collector(monkeypatch, tmp_path):
    heartbeat = tmp_path / "heartbeat"
    heartbeat.write_text(f"{int(time.time())} {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} enp1s0\n")
    monkeypatch.setattr(diagnostic_poller_status, "HEARTBEAT_PATH", heartbeat)


def test_the_switch_through_the_api_and_what_the_overview_and_sidebar_say(signed_in, api_collector):
    resp = signed_in.post("/api/v1/health/nic-live", json={"on": True})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "health.nic_live.on"
    view = signed_in.get("/api/v1/health").get_json()
    assert view["nic_live"]["on"] and view["nic_live"]["minutes_left"] == 60
    live = [a for a in view["summary"] if a["area"] == "nic_live"]
    assert live == [{"area": "nic_live", "tone": "warn", "state": "on", "count": 60, "items": [], "params": {},
                     "page": "host", "anchor": "nic"}]
    assert signed_in.get("/api/v1/meta").get_json()["health_warnings"] >= 1

    resp = signed_in.post("/api/v1/health/nic-live", json={"on": False})
    assert resp.get_json()["notice"]["code"] == "health.nic_live.off"
    view = signed_in.get("/api/v1/health").get_json()
    assert not view["nic_live"]["on"] and not [a for a in view["summary"] if a["area"] == "nic_live"]


def test_the_switch_needs_a_yes_or_no(signed_in):
    resp = signed_in.post("/api/v1/health/nic-live", json={})
    assert resp.status_code == 400


def test_the_summary_reads_no_rows(conn):
    rec.store(conn, [rec.Interval(_sec(1), 1, 0, 0)])
    assert set(health_service._summary_source(conn)["nic_live"]) == {"on", "minutes_left"}
