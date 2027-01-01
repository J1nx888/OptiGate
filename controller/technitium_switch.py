#!/usr/bin/env python3
"""Technitium version switches (docs/server/technitium.md, "Technitium
versions"): one job at a time, relayed through the
optigate_technitium_versions volume.

A job asks technitium-builder for a build (requests/build.json), then
Technitium's entrypoint for a switch (requests/switch.json). A new version
is kept only when, within two minutes, Technitium's API answers with the
token, holds every setting OptiGate enforces, and the OptiGate DNS App
reports with the newest policy; otherwise it switches back. The job's
progress is mirrored into the settings the dashboard reads
(common/dns_versions.py), and each step is a dns_version event.

VersionSwitcher runs a job through its stages: JobIntake starts one,
BuildStage and SwitchStage move it, SwitchMemory keeps what was handled.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

import db
import dns_status
import dns_versions
import system_events
import technitium_sync
from atomic_file import AtomicFile
from dns_resolver import ResolverSettings
from dns_versions import BUNDLED, SHA256, Version, VersionRequest
from technitium_client import TechnitiumClient, TechnitiumError

EVENT_SOURCE = "dns_version"

# A switch job's phases; the last three are dns_versions.FINAL_PHASES.
QUEUED = "queued"
BUILDING = "building"
SWITCHING = "switching"
VERIFYING = "verifying"
SWITCHING_BACK = "switching_back"
DONE, FAILED, ROLLED_BACK = dns_versions.FINAL_PHASES


@dataclass(frozen=True)
class VolumeReports:
    """One reading of what the builder and Technitium's entrypoint report."""

    running: dict | None      # state/running.json
    switch: dict | None       # state/switch.json
    builder: dict | None      # status/builder.json
    build: dict | None        # status/build.json
    current: str | None       # state/current
    previous: str | None      # state/previous
    builds: tuple[dict, ...]  # dns/<version>/.optigate.json, with the plugin build ids next to it

    @property
    def running_version(self) -> str | None:
        return (self.running or {}).get("version")


class VersionsVolume:
    """The optigate_technitium_versions volume as the controller uses it: the
    reports there, and the two request files it writes (layout:
    docs/server/technitium.md, "Technitium versions")."""

    def __init__(self, root: str) -> None:
        if not root:
            raise ValueError("VersionsVolume needs the volume's path")
        self._root = root

    def reports(self) -> VolumeReports:
        return VolumeReports(
            self._json("state/running.json"), self._json("state/switch.json"),
            self._json("status/builder.json"), self._json("status/build.json"),
            self._word("state/current"), self._word("state/previous"), tuple(self._builds()),
        )

    def request(self, name: str, body: dict) -> None:
        """requests/<name>.json, replaced whole: one line of JSON, mode 0644."""
        directory = os.path.join(self._root, "requests")
        os.makedirs(directory, mode=0o755, exist_ok=True)
        AtomicFile(os.path.join(directory, f"{name}.json")).write_text(json.dumps(body, sort_keys=True) + "\n")

    def withdraw(self, name: str) -> None:
        try:
            os.remove(os.path.join(self._root, "requests", f"{name}.json"))
        except FileNotFoundError:
            pass

    def _json(self, relative: str) -> dict | None:
        try:
            with open(os.path.join(self._root, relative), encoding="utf-8", errors="replace") as file:
                data = json.load(file)
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _word(self, relative: str) -> str | None:
        try:
            with open(os.path.join(self._root, relative), encoding="utf-8", errors="replace") as file:
                text = file.read().strip()
        except OSError:
            return None
        return text if text == BUNDLED or Version.parse(text) is not None else None

    def _builds(self) -> list[dict]:
        builds = []
        for name in sorted(self._names("dns"), key=lambda text: Version.parse(text) or Version(0, 0, 0), reverse=True):
            meta = self._json(f"dns/{name}/.optigate.json")
            if Version.parse(name) is None or meta is None:
                continue
            plugin_ids = [build_id for build_id in self._names(f"dns/plugins/{name}")
                          if self._json(f"dns/plugins/{name}/{build_id}/.optigate.json") is not None]
            build = {key: meta.get(key) for key in ("source", "trust", "archive_sha256", "runtime", "built_at")}
            builds.append({"version": name, **build, "plugin_build_ids": plugin_ids})
        return builds

    def _names(self, relative: str) -> list[str]:
        try:
            return sorted(os.listdir(os.path.join(self._root, relative)))
        except OSError:
            return []


class RuntimeCheck:
    """Whether the .NET runtimes in Technitium's image (state/running.json
    "runtime": ["Microsoft.AspNetCore.App 10.0.0", ...]) run a build's
    frameworks ("Microsoft.AspNetCore.App/10.0.0 ..."): the same major
    version, at least the minor and patch asked for. technitium/entrypoint.sh's
    runtime_ok() applies the same rule before it starts a version."""

    def __init__(self, installed: object) -> None:
        self._installed: dict[str, list[tuple[int, int, int]]] = {}
        for line in installed if isinstance(installed, list) else []:
            name, _, text = str(line).partition(" ")
            numbers = self._numbers(text)
            if numbers is not None:
                self._installed.setdefault(name, []).append(numbers)

    def missing(self, needs: object) -> str | None:
        """The first framework nothing installed runs ("NAME X.Y.Z"), or None."""
        words = str(needs or "").split()
        if not words:
            return "an unknown runtime"
        for word in words:
            name, _, text = word.partition("/")
            wanted = self._numbers(text)
            if wanted is None or not any(self._runs(have, wanted) for have in self._installed.get(name, [])):
                return f"{name} {text}"
        return None

    @staticmethod
    def _runs(have: tuple[int, int, int], wanted: tuple[int, int, int]) -> bool:
        return have[0] == wanted[0] and have[1:] >= wanted[1:]

    @staticmethod
    def _numbers(text: str) -> tuple[int, int, int] | None:
        match = re.match(r"(\d+)\.(\d+)\.(\d+)", text)
        return (int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


class PostSwitchCheck:
    """After a switch: Technitium's API answers with OptiGate's token and holds
    every setting OptiGate enforces (controller/technitium_sync.py applies
    them every minute), and the OptiGate DNS App reports with the newest
    policy (common/dns_status.py)."""

    def __init__(self, conn: sqlite3.Connection, client: TechnitiumClient, dns_port: int, api_port: int,
                 dns_dir: str) -> None:
        self._conn = conn
        self._client = client
        self._ports = technitium_sync.TechnitiumPorts(dns_port, api_port)
        self._dns_dir = dns_dir

    def problem(self, since: str | None = None) -> str | None:
        """What is still wrong, or None when the version checks out. `since`:
        when this start began (state/running.json's started_at). The DNS
        App's status must come from a start no earlier than that: the
        previous server's status.json stays fresh for 30 s after its stop."""
        desired = technitium_sync.DesiredTechnitiumSettings(ResolverSettings.load(self._conn), self._ports).params()
        try:
            changed = technitium_sync.SettingsDiff(desired, self._client.get_settings()).changed_keys()
        except TechnitiumError as exc:
            return f"Technitium's API: {exc}"
        if changed:
            return "Technitium doesn't hold OptiGate's settings yet (" + ", ".join(changed) + ")"
        check = dns_status.DnsServerCheck.load(self._conn, self._dns_dir, True)
        problem = check.problem()
        if problem is not None:
            return f"the DNS server check reports {problem}"
        if since is not None and not self._reported_since(check.status, since):
            return "the OptiGate DNS App hasn't reported since Technitium started"
        return None

    @staticmethod
    def _reported_since(status: dns_status.PluginStatus | None, since: str) -> bool:
        try:
            began = datetime.strptime(since, dns_status.TIME_FORMAT)
            started = datetime.strptime(status.started_at or "", dns_status.TIME_FORMAT)
        except (AttributeError, ValueError):
            return False
        return started >= began


@dataclass(frozen=True)
class VersionName:
    """A version as the events and the dashboard say it: "Technitium 16.0.0",
    or "the bundled Technitium"."""

    version: object

    def __str__(self) -> str:
        if self.version == BUNDLED:
            return "the bundled Technitium"
        return f"Technitium {self.version or 'of an unknown version'}"

    def capital(self) -> str:
        text = str(self)
        return text[0].upper() + text[1:]


class VersionEvents:
    """The dns_version rows on the Events page, one per step of a switch."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def info(self, message: str) -> None:
        system_events.log_event(self._conn, EVENT_SOURCE, "info", message)

    def error(self, message: str) -> None:
        system_events.log_event(self._conn, EVENT_SOURCE, "error", message)


class JobPhases:
    """A job's move from one phase to the next, and how long it has waited in
    the one it is in."""

    def __init__(self, events: VersionEvents, clock: Callable[[], float]) -> None:
        self._events = events
        self._clock = clock

    def now(self) -> float:
        return self._clock()

    def enter(self, job: dict, phase: str, detail: str) -> dict:
        return dict(job, phase=phase, detail=detail, phase_since=self._clock(), updated_at=db.now_iso())

    def fail(self, job: dict, detail: str) -> dict:
        self._events.error(f"The switch to {VersionName(job.get('version'))} failed: {detail}")
        return self.enter(job, FAILED, detail)

    def waited(self, job: dict) -> float:
        return self._clock() - float(job.get("phase_since") or 0)


class SwitchMemory:
    """dns_versions.STATUS_SETTING: the dashboard's view of the switches, and
    what this controller already handled, kept across its restarts."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        stored = dns_versions.STATUS.load(conn)
        status = stored if isinstance(stored, dict) else {}
        job = status.get("job")
        self._job: dict | None = job if isinstance(job, dict) else None
        self._taken_request_id = status.get("taken_request_id")
        self._handled_switch_id = status.get("handled_switch_id")

    @property
    def job(self) -> dict | None:
        return self._job

    def takes_request(self, request_id: str) -> bool:
        """True once per request id: the first time it is seen."""
        if request_id == self._taken_request_id:
            return False
        self._taken_request_id = request_id
        return True

    def handled(self, switch_id: object) -> bool:
        return switch_id == self._handled_switch_id

    def handle(self, switch_id: object) -> None:
        self._handled_switch_id = switch_id

    def save(self, job: dict | None, reports: VolumeReports) -> None:
        self._job = job
        last_switch = {key: value for key, value in (reports.switch or {}).items() if key != "snapshot"} or None
        dns_versions.STATUS.save(self._conn, {
            "job": job,
            "taken_request_id": self._taken_request_id,
            "handled_switch_id": self._handled_switch_id,
            "running": reports.running,
            "selected": reports.current or BUNDLED,
            "previous": reports.previous,
            "last_switch": last_switch,
            "builder": reports.builder,
            "builds": list(reports.builds),
        })


class JobIntake:
    """The next job: the dashboard's request (dns_versions.REQUESTED_SETTING),
    or a rebuild Technitium's entrypoint asks for after an OptiGate update
    ("needs_build" in state/switch.json)."""

    def __init__(self, conn: sqlite3.Connection, memory: SwitchMemory, events: VersionEvents,
                 phases: JobPhases) -> None:
        self._conn = conn
        self._memory = memory
        self._events = events
        self._phases = phases

    def next_job(self, reports: VolumeReports) -> dict | None:
        request = VersionRequest.load(self._conn)
        if request is not None and self._memory.takes_request(request.id):
            how = " (from source)" if request.from_source else ""
            self._events.info(f"{VersionName(request.version).capital()}{how} was requested on the dashboard; "
                              f"{VersionName(reports.running_version)} runs now")
            return self._new_job(request.id, request.version, request.by, "request", request.from_source)

        switch = reports.switch or {}
        if switch.get("state") != "needs_build" or self._memory.handled(switch.get("id")):
            return None
        self._memory.handle(switch.get("id"))
        version = switch.get("version")
        if Version.parse(version) is None:
            return None
        # Rebuilt the way its build was made (dns/<version>/.optigate.json's source).
        built = next((build for build in reports.builds if build.get("version") == version), {})
        self._events.info(f"OptiGate was updated: building the OptiGate DNS App for Technitium {version} "
                          "again; the bundled version runs meanwhile")
        return self._new_job(VersionRequest.new_id(), version, "controller", "needs_build",
                             built.get("source") == "source")

    def _new_job(self, job_id: str, version: str, by: str, reason: str, from_source: bool) -> dict:
        now = db.now_iso()
        return {
            "id": job_id,
            "version": version,
            "target": version,
            "by": by,
            "reason": reason,
            "phase": QUEUED,
            "from_source": from_source,
            "switch_id": None,
            "detail": "Starting.",
            "log_tail": [],
            "check_problem": None,
            "started_at": now,
            "updated_at": now,
            "phase_since": self._phases.now(),
            "verify_until": None,
        }


class SwitchStage:
    """A job's switch: the request to Technitium's entrypoint, its outcome, and
    the check that decides whether the new version is kept or switched back."""

    PICKUP_SECONDS = 90
    SWITCH_SECONDS = 6 * 60
    VERIFY_SECONDS = 120

    def __init__(self, volume: VersionsVolume, check: PostSwitchCheck, events: VersionEvents, phases: JobPhases,
                 memory: SwitchMemory) -> None:
        self._volume = volume
        self._check = check
        self._events = events
        self._phases = phases
        self._memory = memory

    def request(self, job: dict, target: str, hashes: dict, phase: str) -> dict:
        switch_id = job["id"] if phase == SWITCHING else VersionRequest.new_id()
        self._volume.request("switch", {"id": switch_id, "version": target, **hashes})
        job = dict(job, target=target, switch_id=switch_id)
        return self._phases.enter(job, phase, f"Waiting for Technitium's container to switch to {VersionName(target)}.")

    def switching(self, job: dict, reports: VolumeReports) -> dict:
        switch = reports.switch
        if switch is None or switch.get("id") != job["switch_id"]:
            if self._phases.waited(job) > self.PICKUP_SECONDS:
                self._volume.withdraw("switch")
                return self._phases.fail(job, "Technitium's container didn't take the switch within 90 seconds: "
                                              "is it up?")
            return job
        self._memory.handle(switch.get("id"))
        state = switch.get("state")
        detail = str(switch.get("detail") or "")
        if state == "switching":
            if self._phases.waited(job) > self.SWITCH_SECONDS:
                # The entrypoint still finishes it; late() takes its result.
                return self._phases.fail(dict(job, late_switch=job["phase"]), "the switch took longer than 6 minutes")
            return dict(job, detail=detail or job["detail"])
        if job["phase"] == SWITCHING_BACK:
            return self._switched_back(job, state, detail)
        if state == "running":
            job = dict(job, verify_until=self._phases.now() + self.VERIFY_SECONDS)
            return self._phases.enter(job, VERIFYING, f"{VersionName(job['target']).capital()} started; checking "
                                                      "OptiGate's settings and the DNS App.")
        if state == "rolled_back":
            self._events.error(f"Technitium {job['version']} didn't start: {detail}")
            return self._phases.enter(job, ROLLED_BACK, detail)
        return self._phases.fail(job, detail or f"Technitium's container reported {state!r}")

    def late(self, job: dict, reports: VolumeReports) -> dict:
        """A switch that ended after its job gave up waiting: its result is
        taken as if in time, so a release that came up late is still checked."""
        switch = reports.switch or {}
        if switch.get("id") != job.get("switch_id") or switch.get("state") in (None, "switching"):
            return job
        self._events.info(f"Technitium's container finished the switch to {VersionName(job.get('target'))} after "
                          "OptiGate stopped waiting; taking its result now")
        return self.switching(dict(job, phase=job["late_switch"], late_switch=None, phase_since=self._phases.now()),
                              reports)

    def verifying(self, job: dict, reports: VolumeReports) -> dict:
        target = VersionName(job["target"])
        if reports.running_version != job["target"]:
            return self._phases.fail(job, f"Technitium's container restarted on {VersionName(reports.running_version)} "
                                          "while it was being checked")
        problem = self._check.problem((reports.running or {}).get("started_at"))
        if problem is None:
            self._events.info(f"{target.capital()} runs; OptiGate's API, settings and DNS App check passed")
            return self._phases.enter(job, DONE, f"{target.capital()} runs.")
        if self._phases.now() < float(job.get("verify_until") or 0):
            return dict(job, check_problem=problem, detail=f"Checking {target}: {problem}.")
        back = reports.previous if reports.previous not in (None, job["target"]) else BUNDLED
        self._events.error(f"{target.capital()} started, but OptiGate's check still failed after 2 minutes "
                           f"({problem}); switching back to {VersionName(back)}")
        return self.request(dict(job, check_problem=problem), back, {}, SWITCHING_BACK)

    def _switched_back(self, job: dict, state: object, detail: str) -> dict:
        target = VersionName(job["target"])
        if state != "running":
            return self._phases.fail(job, f"switching back to {target} failed too: {detail}")
        return self._phases.enter(job, ROLLED_BACK, f"Technitium {job['version']} started, but OptiGate's check "
                                                    f"failed ({job['check_problem']}); {target} runs again.")


class BuildStage:
    """A job's build: the request to technitium-builder, its progress, and the
    built release handed to SwitchStage."""

    PICKUP_SECONDS = 120
    BUILD_SECONDS = 45 * 60

    def __init__(self, conn: sqlite3.Connection, volume: VersionsVolume, events: VersionEvents, phases: JobPhases,
                 switch: SwitchStage) -> None:
        self._conn = conn
        self._volume = volume
        self._events = events
        self._phases = phases
        self._switch = switch

    def start(self, job: dict, reports: VolumeReports) -> dict:
        running = reports.running
        if running is None:
            return self._phases.fail(job, "Technitium's container hasn't reported what it runs (state/running.json): "
                                          "is it up?")
        if job["version"] == BUNDLED:
            return self._switch.request(job, BUNDLED, {}, SWITCHING)
        builder = reports.builder
        if builder is None:
            return self._phases.fail(job, "technitium-builder isn't running: docker compose --profile interception "
                                          "up -d")
        if builder.get("plugin_build_id") != running.get("plugin_build_id"):
            return self._phases.fail(job, "technitium-builder and Technitium's image hold different OptiGate DNS App "
                                          "sources: docker compose --profile interception up -d --build")
        entry = self._catalog_entry(job["version"])
        recorded = (dns_versions.HASHES.load(self._conn) or {}).get(job["version"]) or {}
        self._volume.request("build", {
            "id": job["id"],
            "version": job["version"],
            "from_source": job.get("from_source") is True,
            "archive_sha256": entry.get("archive_sha256") or recorded.get("archive_sha256"),
            "server_commit": entry.get("server_commit"),
            "library_commit": entry.get("library_commit"),
        })
        return self._phases.enter(job, BUILDING, f"Waiting for technitium-builder to build Technitium {job['version']}.")

    def building(self, job: dict, reports: VolumeReports) -> dict:
        build = reports.build
        if build is None or build.get("id") != job["id"]:
            if self._phases.waited(job) > self.PICKUP_SECONDS:
                self._volume.withdraw("build")
                return self._phases.fail(job, "technitium-builder didn't start the build within 2 minutes: is it "
                                              "running? (docker compose --profile interception up -d)")
            return job
        job = dict(job, detail=str(build.get("detail") or job["detail"]), log_tail=self._lines(build.get("log_tail")))
        if build.get("state") == "failed":
            return self._phases.fail(job, f"the build failed: {build.get('detail') or 'see the log'}")
        if build.get("state") == "ready":
            return self._built(job, build, reports)
        if self._phases.waited(job) > self.BUILD_SECONDS:
            self._volume.withdraw("build")
            return self._phases.fail(job, "the build took longer than 45 minutes")
        return job

    def _built(self, job: dict, build: dict, reports: VolumeReports) -> dict:
        hashes = {key: build.get(key) for key in ("app_sha256", "plugin_sha256")}
        if not all(isinstance(value, str) and SHA256.fullmatch(value) for value in hashes.values()):
            return self._phases.fail(job, "technitium-builder reported a build without its hashes")
        missing = RuntimeCheck((reports.running or {}).get("runtime")).missing(build.get("runtime"))
        if missing is not None:
            return self._phases.fail(job, f"Technitium {job['version']} needs .NET {missing}, which OptiGate's "
                                          "Technitium image doesn't have: update OptiGate first")
        if build.get("trust") == "first_use":
            self._record_first_use(job["version"], build.get("archive_sha256"))
        self._events.info(f"Technitium {job['version']} is built ({self._origin(build)})")
        return self._switch.request(job, job["version"], hashes, SWITCHING)

    def _catalog_entry(self, version: str) -> dict:
        catalog = dns_versions.CATALOG.load(self._conn)
        for entry in catalog.get("versions", []) if isinstance(catalog, dict) else []:
            if isinstance(entry, dict) and entry.get("version") == version:
                return entry
        return {}

    def _record_first_use(self, version: str, archive_sha256: object) -> None:
        if not isinstance(archive_sha256, str) or not SHA256.fullmatch(archive_sha256):
            return
        hashes = dns_versions.HASHES.load(self._conn)
        hashes = hashes if isinstance(hashes, dict) else {}
        if version not in hashes:
            hashes[version] = {"archive_sha256": archive_sha256, "first_seen_at": db.now_iso()}
            dns_versions.HASHES.save(self._conn, hashes)

    @staticmethod
    def _origin(build: dict) -> str:
        if build.get("source") == "source":
            return "built from its source at the release tags"
        return {
            "known": "release archive, checksum known to OptiGate",
            "recorded": "release archive, checksum recorded at its first download",
        }.get(build.get("trust"), "release archive, checksum trusted on its first download")

    @staticmethod
    def _lines(value: object) -> list[str]:
        if not isinstance(value, list):
            return []
        return [line for line in value if isinstance(line, str)][-dns_versions.LOG_LINES:]


class StraySwitchReports:
    """A switch report no job is waiting for (the entrypoint's start-up guard
    went back to an earlier version, or a stop cut a switch short): one event,
    once, when it has ended. A "needs_build" waits for JobIntake; a
    "switching" isn't handled yet, so its outcome is still reported."""

    def __init__(self, memory: SwitchMemory, events: VersionEvents) -> None:
        self._memory = memory
        self._events = events

    def note(self, reports: VolumeReports, job: dict | None) -> None:
        switch = reports.switch or {}
        switch_id, state = switch.get("id"), switch.get("state")
        if not switch_id or self._memory.handled(switch_id) or state in ("needs_build", "switching"):
            return
        if job is not None and switch_id == job.get("switch_id"):
            return
        self._memory.handle(switch_id)
        if state in ("rolled_back", "failed"):
            self._events.error(f"Technitium's container: {switch.get('detail')}")


class VersionSwitcher:
    """Runs the version switches, one job at a time. tick() moves the job a
    step and mirrors what the dashboard shows into dns_versions.STATUS_SETTING,
    which is also its memory across controller restarts."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        volume: VersionsVolume,
        check: PostSwitchCheck,
        events: VersionEvents,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._volume = volume
        self._memory = SwitchMemory(conn)
        self._phases = JobPhases(events, clock)
        self._intake = JobIntake(conn, self._memory, events, self._phases)
        self._switch = SwitchStage(volume, check, events, self._phases, self._memory)
        self._build = BuildStage(conn, volume, events, self._phases, self._switch)
        self._strays = StraySwitchReports(self._memory, events)
        self._steps = {
            QUEUED: self._build.start,
            BUILDING: self._build.building,
            SWITCHING: self._switch.switching,
            SWITCHING_BACK: self._switch.switching,
            VERIFYING: self._switch.verifying,
        }

    def busy(self) -> bool:
        job = self._memory.job
        return job is not None and job.get("phase") not in dns_versions.FINAL_PHASES

    def tick(self) -> None:
        reports = self._volume.reports()
        job = self._memory.job
        # Saved even when a step raises, so a taken request keeps its job and the next tick retries it.
        try:
            if job is not None and job.get("phase") == FAILED and job.get("late_switch"):
                job = self._switch.late(job, reports)
            if job is None or job.get("phase") in dns_versions.FINAL_PHASES:
                job = self._intake.next_job(reports) or job
            if job is not None and job.get("phase") not in dns_versions.FINAL_PHASES:
                job = self._advance(job, reports)
            self._strays.note(reports, job)
        finally:
            self._memory.save(job, reports)

    def _advance(self, job: dict, reports: VolumeReports) -> dict:
        step = self._steps.get(job.get("phase"))
        if step is None:
            return self._phases.fail(job, f"the job was in an unknown phase ({job.get('phase')})")
        return step(job, reports)
