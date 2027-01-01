# Safety worker benchmark

Can the box transcribe the children's flagged videos (and, later for #535, run the text model) without slowing the household's internet? This benchmark answers that on the real N100 before anything is built. The plan is in the internal design notes, sections 7.3 and 12.3.

What it measures:
- the real-time factor (seconds of work per second of audio), peak memory and a transcript sample, for each Whisper model;
- optionally, the 8B Granite Guardian text model's speed and its time per 20-message window;
- **DNS latency to the box's own DNS server**, every 250 ms (p50/p95/p99, timeouts), idle and during each run;
- peak temperature and lowest CPU clock in each phase (the box is fanless).

It runs with the worker's planned limits: two pinned cores (2 and 3), a 2-CPU quota, a 2 GB memory cap with no swap, `nice 19` and idle disk priority, no capabilities, a read-only root, no core dumps.

Nothing in it touches the household's data:
- The test audio is whisper.cpp's own public-domain sample (11 seconds of a 1961 speech), built into the image and looped to 10 minutes. Nothing else is downloaded for it.
- No child's video is involved. Accuracy on real videos is measured later, when the worker exists.

## Files

| File | What it is |
|---|---|
| `Dockerfile` | Builds whisper.cpp v1.9.5 and llama.cpp b12193 from pinned commits (the build fails if a commit doesn't match), portable AVX2 so it runs on the N100 |
| `manifest.txt` | Every model to download, with its SHA-256 |
| `fetch.py` | Downloads them into the `optigate-safety-bench` volume; refuses a file whose checksum doesn't match |
| `bench.py` | The benchmark; prints one JSON report |
| `run.sh` | Runs either script in the container with the limits above |

The models, from the license audit (design note section 6):
- base.en and small.en, each in two quantisations;
- distil-small.en, for comparison only;
- Granite Guardian 4.1 8B Q4_K_M (opt-in: 5 GB download, needs 7 GB of memory).

Small Granite Guardian models (2B, 3B-A800M) have no official GGUF file. If the 8B is too slow, converting one is a follow-up.

## Running it

### 1. Build the image

On the box (it takes a few minutes of all four cores, so at a quiet hour), from the repo checkout:

```bash
docker build -t optigate-safety-bench:1 safety-worker/bench
```

Or build it on another x86-64 Linux machine and copy it over:

```bash
docker save optigate-safety-bench:1 | gzip > safety-bench.tar.gz
```

```bash
gunzip -c safety-bench.tar.gz | docker load
```

### 2. Fetch the models (about 1 GB; 6 GB with the text model)

```bash
safety-worker/bench/run.sh fetch
```

For a first check on a machine short of disk, fetch one small model:

```bash
safety-worker/bench/run.sh fetch --only ggml-base.en-q5_1.bin
```

### 3. A quick check (11 seconds of audio per model, about 3 minutes)

Models that weren't fetched show as "not fetched".

On the box, the DNS server to probe is Technitium's own listener, `127.0.0.153`. It is on the host's loopback, so the bench needs the host network there (`BENCH_NETWORK=host`). The LAN address doesn't answer on port 53: the devices' DNS reaches Technitium on port 5356 through the interception rules. The host network also lets the container reach the box's other loopback services; the bench downloads nothing and has no capabilities, so this is only for the bench, never for `fetch`.

```bash
BENCH_NETWORK=host safety-worker/bench/run.sh bench --dns 127.0.0.153 --quick --baseline-seconds 10 --cool-down-seconds 5
```

### 4. The real run (10 minutes of audio per model, about 30 to 60 minutes), at a quiet hour

```bash
BENCH_NETWORK=host safety-worker/bench/run.sh bench --dns 127.0.0.153 > safety-bench-$(date +%F).json
```

With the text model, only if the box has at least 12 GB of memory (`run.sh` checks):

```bash
safety-worker/bench/run.sh fetch --with-guardian
```

```bash
BENCH_NETWORK=host safety-worker/bench/run.sh bench --dns 127.0.0.153 --with-guardian > safety-bench-guardian-$(date +%F).json
```

With `--dns`, a guard stops the benchmark if the box's DNS suffers while a model runs: 3 queries in total without an answer (or that couldn't be sent), or 20 answers in a row (5 seconds) slower than 100 ms. It kills the running model, skips the rest, prints the report with `"stopped"` set to the reason, and exits with code 3.

**Stop it at any time:**

```bash
docker stop optigate-safety-bench
```

### 5. Clean up afterwards

```bash
docker volume rm optigate-safety-bench
```

```bash
docker image rm optigate-safety-bench:1
```

Nothing else on the box changes: no compose file, no service, no restart of anything.

## Reading the report

- `runs.<model>.realTimeFactor`: under 1.0 means faster than real time. The owner accepted slower than real time, so the question is mainly the next point.
- `dnsMs.idle` against `dnsMs.<model>`: the p95 and p99 during a run should stay close to idle, with no timeouts. A large jump means the worker's limits need tightening (one core, a lower quota), or transcription moves to night hours only.
- `sensors.<phase>.maxTempC` and `minClockMHz`: a falling clock under load means the box is throttling.
- `runs.guardian.secondsPerWindow`: how long the box would take per 20-message conversation window for #535.

The results go into internal #534 and the design note's section 7.3, which then names the model and the worker's limits.

## Dry run on the test VM (2026-11-22)

Azure VM, 4 vCPUs, so these numbers are not the N100's:
- The image built: both pinned commits matched, and both binaries compiled.
- base.en-q5_1 with the full limits (cores 2-3, 2 GB, no capabilities, read-only root, lowest priority):
  - 11 s of audio: 0.24 of real time, 196 MB peak, transcript correct;
  - 66 s of looped audio: 0.148 of real time, 254 MB peak.
- The DNS probe recorded every phase with no timeouts. Temperature and clock read as empty: Azure exposes no sensors.
- Found and fixed: Wikimedia rate-limited the first test-audio download (HTTP 429), so the benchmark now loops the sample built into the image.
- Afterwards the image, volume and build cache were removed from the VM.
