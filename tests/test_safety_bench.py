"""safety-worker/bench/: the guard that keeps the benchmark from slowing the box's DNS, and the model downloads."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

BENCH = Path(__file__).resolve().parent.parent / "safety-worker" / "bench"


def _script(name: str):
    spec = importlib.util.spec_from_file_location(f"safety_bench_{name}", BENCH / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _script("bench")
fetch = _script("fetch")


class _NoRoute:
    def sendto(self, packet, address):
        raise OSError("Network is unreachable")


def test_queries_that_cannot_even_be_sent_stop_the_benchmark(monkeypatch):
    """They used to end the probe, and the models ran on with nothing watching the DNS."""
    monkeypatch.setattr(bench.os, "killpg", lambda *_: None, raising=False)
    monkeypatch.setattr(bench.signal, "SIGKILL", 9, raising=False)
    children = bench.Children()
    children.process = SimpleNamespace(pid=1)
    probe = bench.DnsProbe("192.168.1.200", "example.com", bench.DnsGuard(children))
    probe.phase = "a model"

    for _ in range(bench.DnsGuard.TIMEOUT_LIMIT):
        assert children.stopped is None
        probe.ask(_NoRoute())

    assert children.stopped == "3 DNS queries without an answer during the runs"
    assert probe.summary()["a model"]["timeouts"] == 3


def test_a_sensor_that_reads_zero_does_not_end_the_sensor_log(monkeypatch):
    monkeypatch.setattr(bench.SensorLog, "INTERVAL_SECONDS", 0)
    readings = [{"maxTempC": 0.0, "avgClockMHz": 0}, {"maxTempC": 61.0, "avgClockMHz": 800}]
    log = bench.SensorLog(SimpleNamespace(read=lambda: _next(log, readings)), SimpleNamespace(phase="idle"))
    log.running = True

    log.loop()

    assert log.peaks == {"idle": {"maxTempC": 61.0, "minClockMHz": 0}}


def _next(log, readings: list) -> dict:
    log.running = len(readings) > 1
    return readings.pop(0)


def test_a_named_model_is_fetched_and_an_unknown_name_is_refused():
    manifest = fetch.Manifest(BENCH / "manifest.txt")

    assert [entry.name for entry in manifest.wanted(False, [bench.GUARDIAN_MODEL])] == [bench.GUARDIAN_MODEL]
    assert bench.GUARDIAN_MODEL not in [entry.name for entry in manifest.wanted(False, [])]
    with pytest.raises(ValueError, match="ggml-bsae.bin"):
        manifest.wanted(False, ["ggml-bsae.bin"])
