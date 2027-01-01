#!/bin/sh
# Runs the safety-worker benchmark with the limits the real worker will
# have (the internal design notes 7.3): two pinned cores, a CPU
# quota, a memory cap with no swap, no capabilities, a read-only root,
# no core dumps, and lowest CPU and disk priority inside (bench.py).
#
#   run.sh fetch [--with-guardian]
#   run.sh bench --dns <box address> [--quick] [--with-guardian]
#
# Stop it at any time: docker stop optigate-safety-bench
set -eu

IMAGE="optigate-safety-bench:1"
VOLUME="optigate-safety-bench"
NAME="optigate-safety-bench"
CPUSET="${BENCH_CPUSET:-2,3}"
CPUS="${BENCH_CPUS:-2}"
# On the box, Technitium's own listener is 127.0.0.153 on the host, which
# only the host network reaches: BENCH_NETWORK=host for the bench there.
NETWORK="${BENCH_NETWORK:-bridge}"
MEMORY="2g"
GUARDIAN_MEMORY="7g"
GUARDIAN_MIN_HOST_KB=12000000

case "${1:-}" in
    fetch) SCRIPT=/opt/bench/fetch.py ;;
    bench) SCRIPT=/opt/bench/bench.py ;;
    *) echo "usage: run.sh fetch|bench [options]" >&2; exit 2 ;;
esac
shift

case " $* " in
    *" --with-guardian "*)
        if [ "$SCRIPT" = /opt/bench/bench.py ]; then
            host_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
            if [ "$host_kb" -lt "$GUARDIAN_MIN_HOST_KB" ]; then
                echo "the 8B text model needs a machine with at least 12 GB of memory; this one has ${host_kb} kB" >&2
                exit 1
            fi
            MEMORY="$GUARDIAN_MEMORY"
        fi
        ;;
esac

exec docker run --rm --name "$NAME" --network "$NETWORK" \
    --cpuset-cpus "$CPUSET" --cpus "$CPUS" \
    --memory "$MEMORY" --memory-swap "$MEMORY" \
    --pids-limit 256 --ulimit core=0 \
    --read-only --tmpfs /tmp:size=64m \
    --cap-drop ALL --security-opt no-new-privileges \
    -v "$VOLUME":/data \
    "$IMAGE" "$SCRIPT" "$@"
