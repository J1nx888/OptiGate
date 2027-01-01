"""Times transcription (and optionally the box's text model) on this machine,
while measuring DNS latency and temperature, so we can see whether the
safety worker can run on the box without slowing the household's internet
(the internal design notes section 12.3).

Usage:
  python3 /opt/bench/bench.py --dns 192.168.1.200 [--threads 2] [--quick] [--with-guardian]

Prints one JSON report on stdout; progress goes to stderr.
"""

import argparse
import json
import math
import os
import pathlib
import random
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import wave

DATA = pathlib.Path("/data")

# whisper.cpp's own sample: 11 seconds of a public-domain speech, 16 kHz mono.
SHORT_SAMPLE = pathlib.Path("/opt/bench/jfk.wav")
LOOPED_SPEECH = DATA / "speech-looped-16k.wav"

WHISPER_MODELS = [
    "ggml-base.en-q5_1.bin",
    "ggml-base.en-q8_0.bin",
    "ggml-distil-small.en.bin",
    "ggml-small.en-q5_1.bin",
    "ggml-small.en-q8_0.bin",
]

GUARDIAN_MODEL = "granite-guardian-4.1-8b-Q4_K_M.gguf"

# Low priority for everything heavy: the box's network work comes first.
LOW_PRIORITY = ["nice", "-n", "19", "ionice", "-c", "3"]

# The exit code when the DNS guard stopped the runs (the report is still printed).
STOPPED_EXIT_CODE = 3


class Percentiles:
    """Nearest-rank percentiles of a list of numbers."""

    FULL = 100

    def __init__(self, values: list):
        self.sorted = sorted(values)

    def at(self, percent: int):
        if not self.sorted:
            return None

        rank = (percent * len(self.sorted) + self.FULL - 1) // self.FULL

        return round(self.sorted[rank - 1], 2)

    def summary(self) -> dict:
        return {
            "n": len(self.sorted),
            "p50": self.at(50),
            "p95": self.at(95),
            "p99": self.at(99),
            "max": round(self.sorted[-1], 2) if self.sorted else None,
        }


class Children:
    """Runs the heavy programs one at a time, so the DNS guard can stop the one running."""

    STOPPED_RETURN_CODE = -1

    def __init__(self):
        self.process = None
        self.stopped = None
        self.lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self.process is not None

    def run(self, command: list) -> subprocess.CompletedProcess:
        with self.lock:
            if self.stopped:
                return subprocess.CompletedProcess(command, self.STOPPED_RETURN_CODE, "", self.stopped)

            # Its own process group, so stopping it also stops what it started (time -v forks).
            self.process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )

        stdout, stderr = self.process.communicate()

        with self.lock:
            code = self.process.returncode
            self.process = None

        return subprocess.CompletedProcess(command, code, stdout, stderr)

    def stop(self, reason: str) -> None:
        with self.lock:
            if self.stopped:
                return

            self.stopped = reason

            print(f"stop    {reason}", file=sys.stderr)

            if self.process:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


class DnsGuard:
    """Stops the benchmark if the box's DNS slows down while a heavy program runs."""

    TIMEOUT_LIMIT = 3
    SLOW_MS = 100
    SLOW_RUN_LIMIT = 20

    def __init__(self, children: Children):
        self.children = children
        self.timeouts = 0
        self.slow_run = 0

    def answered(self, delay_ms: float) -> None:
        if not self.children.busy:
            self.slow_run = 0
            return

        self.slow_run = self.slow_run + 1 if delay_ms > self.SLOW_MS else 0

        if self.slow_run >= self.SLOW_RUN_LIMIT:
            self.children.stop(f"DNS answers over {self.SLOW_MS} ms for {self.SLOW_RUN_LIMIT} queries in a row")

    def unanswered(self) -> None:
        if not self.children.busy:
            return

        self.timeouts += 1

        if self.timeouts >= self.TIMEOUT_LIMIT:
            self.children.stop(f"{self.TIMEOUT_LIMIT} DNS queries without an answer during the runs")


class DnsProbe:
    """Sends one DNS query every interval and records each answer's delay against the current phase."""

    PORT = 53
    TIMEOUT_SECONDS = 2.0
    INTERVAL_SECONDS = 0.25
    RECURSION_DESIRED = 256
    QUERY_TYPE_A = 1
    QUERY_CLASS_IN = 1
    MAX_QUERY_ID = 65535
    ANSWER_BUFFER_BYTES = 4096
    ROOT_LABEL = bytes([0])
    MS_PER_SECOND = 1000

    def __init__(self, server: str, name: str, guard: DnsGuard = None):
        self.server = server
        self.name = name
        self.guard = guard
        self.phase = "starting"
        self.delays = {}
        self.timeouts = {}
        self.running = False
        self.thread = threading.Thread(target=self.loop, daemon=True)

    def start(self) -> None:
        self.running = True
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        self.thread.join()

    def summary(self) -> dict:
        phases = sorted(set(self.delays) | set(self.timeouts))

        return {
            phase: {**Percentiles(self.delays.get(phase, [])).summary(), "timeouts": self.timeouts.get(phase, 0)}
            for phase in phases
        }

    def loop(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.settimeout(self.TIMEOUT_SECONDS)

            while self.running:
                self.ask(udp)
                time.sleep(self.INTERVAL_SECONDS)

    def ask(self, udp: socket.socket) -> None:
        query_id = random.randint(0, self.MAX_QUERY_ID)

        phase = self.phase

        started = time.monotonic()

        try:
            udp.sendto(self.packet(query_id), (self.server, self.PORT))

            while True:
                answer, _ = udp.recvfrom(self.ANSWER_BUFFER_BYTES)

                if struct.unpack("!H", answer[:2])[0] == query_id:
                    break

            delay = (time.monotonic() - started) * self.MS_PER_SECOND

            self.delays.setdefault(phase, []).append(delay)

            if self.guard:
                self.guard.answered(delay)
        except OSError:  # no answer in time, or no way to send at all
            self.timeouts[phase] = self.timeouts.get(phase, 0) + 1

            if self.guard:
                self.guard.unanswered()

    def packet(self, query_id: int) -> bytes:
        header = struct.pack("!HHHHHH", query_id, self.RECURSION_DESIRED, 1, 0, 0, 0)

        labels = b"".join(bytes([len(part)]) + part.encode() for part in self.name.split("."))

        return header + labels + self.ROOT_LABEL + struct.pack("!HH", self.QUERY_TYPE_A, self.QUERY_CLASS_IN)


class Sensors:
    """The hottest thermal zone and the average CPU clock, read from /sys."""

    THERMAL = pathlib.Path("/sys/class/thermal")
    CPUS = pathlib.Path("/sys/devices/system/cpu")
    MILLI = 1000

    def read(self) -> dict:
        temperatures = [self.number(zone / "temp") for zone in self.THERMAL.glob("thermal_zone*")]

        clocks = [self.number(cpu / "cpufreq" / "scaling_cur_freq") for cpu in self.CPUS.glob("cpu[0-9]*")]

        temperatures = [value / self.MILLI for value in temperatures if value is not None]

        clocks = [value / self.MILLI for value in clocks if value is not None]

        return {
            "maxTempC": max(temperatures) if temperatures else None,
            "avgClockMHz": round(sum(clocks) / len(clocks)) if clocks else None,
        }

    def number(self, path: pathlib.Path):
        try:
            return int(path.read_text().strip())
        except (OSError, ValueError):
            return None


class SensorLog:
    """Samples the sensors every few seconds, keeping the peak per phase."""

    INTERVAL_SECONDS = 5

    def __init__(self, sensors: Sensors, probe: DnsProbe):
        self.sensors = sensors
        self.probe = probe
        self.peaks = {}
        self.running = False
        self.thread = threading.Thread(target=self.loop, daemon=True)

    def start(self) -> None:
        self.running = True
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        self.thread.join()

    def loop(self) -> None:
        while self.running:
            reading = self.sensors.read()

            peak = self.peaks.setdefault(self.probe.phase, {"maxTempC": None, "minClockMHz": None})

            peak["maxTempC"] = max(self.known(peak["maxTempC"], reading["maxTempC"]), default=None)
            peak["minClockMHz"] = min(self.known(peak["minClockMHz"], reading["avgClockMHz"]), default=None)

            time.sleep(self.INTERVAL_SECONDS)

    @staticmethod
    def known(*values) -> list:
        """The values that were read; zero is one."""
        return [value for value in values if value is not None]


class Audio:
    """Prepares the long test audio: the short sample looped to the wanted length."""

    SECONDS_PER_MINUTE = 60

    def __init__(self, minutes: int):
        self.minutes = minutes

    def prepare(self) -> pathlib.Path:
        loops = math.ceil(self.minutes * self.SECONDS_PER_MINUTE / self.seconds(SHORT_SAMPLE))

        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", "-stream_loop", str(loops - 1), "-i", str(SHORT_SAMPLE),
             "-c:a", "copy", str(LOOPED_SPEECH)],
            check=True,
        )

        return LOOPED_SPEECH

    @staticmethod
    def seconds(path: pathlib.Path) -> float:
        with wave.open(str(path)) as clip:
            return clip.getnframes() / clip.getframerate()


class WhisperRun:
    """One transcription with whisper-cli, timed, with its peak memory."""

    RSS = re.compile(r"Maximum resident set size \(kbytes\): (\d+)")
    KB_PER_MB = 1024
    TRANSCRIPT_SAMPLE = 160

    def __init__(self, model: str, threads: int, children: Children):
        self.model = DATA / model
        self.threads = threads
        self.children = children

    def run(self, audio: pathlib.Path) -> dict:
        command = LOW_PRIORITY + [
            "/usr/bin/time", "-v",
            "whisper-cli", "-m", str(self.model), "-f", str(audio),
            "-t", str(self.threads), "-l", "en", "-nt", "-np",
        ]

        started = time.monotonic()

        result = self.children.run(command)

        wall = time.monotonic() - started

        audio_seconds = Audio.seconds(audio)

        rss = self.RSS.search(result.stderr)

        return {
            "ok": result.returncode == 0,
            "audioSeconds": round(audio_seconds, 1),
            "wallSeconds": round(wall, 1),
            "realTimeFactor": round(wall / audio_seconds, 3),
            "peakMemoryMB": round(int(rss.group(1)) / self.KB_PER_MB) if rss else None,
            "transcriptStart": result.stdout.strip()[: self.TRANSCRIPT_SAMPLE],
            "error": "" if result.returncode == 0 else result.stderr.strip()[-self.TRANSCRIPT_SAMPLE :],
        }


class GuardianRun:
    """llama-bench on the text model: prompt and generation speed, and the time for one message window."""

    WINDOW_TOKENS = 640
    ANSWER_TOKENS = 8
    REPEATS = 2

    def __init__(self, threads: int, children: Children):
        self.model = DATA / GUARDIAN_MODEL
        self.threads = threads
        self.children = children

    def run(self) -> dict:
        command = LOW_PRIORITY + [
            "llama-bench", "-m", str(self.model),
            "-p", str(self.WINDOW_TOKENS), "-n", str(self.ANSWER_TOKENS),
            "-t", str(self.threads), "-r", str(self.REPEATS), "-o", "json",
        ]

        result = self.children.run(command)

        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.strip()[-WhisperRun.TRANSCRIPT_SAMPLE :]}

        rows = json.loads(result.stdout)

        prompt = next(row["avg_ts"] for row in rows if row.get("n_prompt", 0) > 0)

        answer = next(row["avg_ts"] for row in rows if row.get("n_gen", 0) > 0)

        return {
            "ok": True,
            "promptTokensPerSecond": round(prompt, 1),
            "answerTokensPerSecond": round(answer, 1),
            "secondsPerWindow": round(self.WINDOW_TOKENS / prompt + self.ANSWER_TOKENS / answer, 1),
        }


class Benchmark:
    """Runs the phases in order: idle baseline, each model, a cool-down after each."""

    def __init__(self, arguments: argparse.Namespace):
        self.arguments = arguments
        self.quick = arguments.quick
        self.children = Children()
        guard = DnsGuard(self.children)
        self.probe = DnsProbe(arguments.dns, arguments.dns_name, guard) if arguments.dns else None
        self.sensors = SensorLog(Sensors(), self.probe or DnsProbe("127.0.0.1", "localhost"))
        self.results = {}

    def phase(self, name: str) -> None:
        print(f"phase   {name}", file=sys.stderr)

        # The sensor log reads the phase from the probe it was given.
        self.sensors.probe.phase = name

    def run(self) -> dict:
        audio = SHORT_SAMPLE if self.quick else Audio(self.arguments.minutes).prepare()

        self.phase("idle")

        if self.probe:
            self.probe.start()

        self.sensors.start()

        time.sleep(self.arguments.baseline_seconds)

        for model in WHISPER_MODELS:
            if not self.children.stopped:
                self.whisper(model, audio)

        if self.arguments.with_guardian and not self.children.stopped:
            self.phase("guardian")
            self.results["guardian"] = GuardianRun(self.arguments.threads, self.children).run()
            self.cool_down("guardian")

        self.sensors.stop()

        if self.probe:
            self.probe.stop()

        return {
            "settings": {
                "threads": self.arguments.threads,
                "quick": self.quick,
                "dnsServer": self.arguments.dns,
                "dnsName": self.arguments.dns_name,
            },
            "stopped": self.children.stopped,
            "runs": self.results,
            "dnsMs": self.probe.summary() if self.probe else {},
            "sensors": self.sensors.peaks,
        }

    def whisper(self, model: str, audio: pathlib.Path) -> None:
        if not (DATA / model).exists():
            self.results[model] = {"ok": False, "error": "not fetched"}
            return

        self.phase(model)
        self.results[model] = WhisperRun(model, self.arguments.threads, self.children).run(audio)
        print(f"        {json.dumps(self.results[model])}", file=sys.stderr)
        self.cool_down(model)

    def cool_down(self, after: str) -> None:
        self.phase(f"cool-down after {after}")
        time.sleep(self.arguments.cool_down_seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dns", help="the box's DNS server address, to measure its latency during the runs")
    parser.add_argument("--dns-name", default="example.com", help="the name to look up (cached by the server)")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--minutes", type=int, default=10, help="length of the long test audio")
    parser.add_argument("--baseline-seconds", type=int, default=60)
    parser.add_argument("--cool-down-seconds", type=int, default=30)
    parser.add_argument("--quick", action="store_true", help="the 11-second sample only: checks the setup")
    parser.add_argument("--with-guardian", action="store_true", help="also time the 8B text model (needs 6 GB of memory)")
    arguments = parser.parse_args()

    report = Benchmark(arguments).run()

    print(json.dumps(report, indent=2))

    return STOPPED_EXIT_CODE if report["stopped"] else 0


if __name__ == "__main__":
    sys.exit(main())
