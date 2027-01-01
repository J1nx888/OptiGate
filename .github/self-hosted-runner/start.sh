#!/usr/bin/env bash
# Starts self-hosted GitHub Actions runners for this repository as Docker
# containers, so the Tests workflow costs no GitHub-hosted minutes
# (docs/testing/overview.md, "Self-hosted runner").
#
#   start.sh <repo-url> [count]
#
# One registration token per runner is read from stdin, one per line. Make
# them on a machine that is signed in to GitHub as a repo admin:
#
#   gh api -X POST repos/OWNER/REPO/actions/runners/registration-token -q .token
#
# Needs only membership of the docker group, no sudo. Each runner is a
# container of GitHub's own runner image, without the Docker socket and
# without any host directory, so a job can't reach the host's files or its
# other containers' data. The containers restart with the Docker daemon, so
# booting the machine is enough to bring the runners back.
#
# The token is passed on stdin and used once; it is never stored in the
# container's configuration. The runner keeps its own long-lived credential
# inside the container, so removing the container removes the registration
# from this machine (delete the offline runner in the repo settings too).
set -euo pipefail

# GitHub's runner image, pinned by digest (runner 2.338.0 when pinned). The
# runner updates itself inside the container; the pin fixes only the base.
IMAGE="ghcr.io/actions/actions-runner@sha256:4ffadc0002b2581327e06101fc8c06cd189232baf79fe561fac9caeb76f5e807"
LABEL="optigate-ci"
# Each runner's memory cap: enough for pytest, Vitest and Gradle using every
# CPU (docs/testing/overview.md, "Self-hosted runner").
MEMORY="4g"

repo_url="${1:?usage: start.sh <repo-url> [count]  (tokens on stdin)}"
count="${2:-3}"

for i in $(seq 1 "$count"); do
  name="optigate-ci-runner-$i"
  if docker container inspect "$name" >/dev/null 2>&1; then
    echo "$name already exists, leaving it alone"
    continue
  fi
  IFS= read -r token || { echo "no registration token on stdin for $name" >&2; exit 1; }

  # --init reaps the browser processes Playwright leaves behind; the larger
  # /dev/shm is what Chromium needs. The container idles until it has been
  # registered, then runs the listener on every start.
  docker run -d --name "$name" --hostname "$name" \
    --restart unless-stopped --init --shm-size=1g --memory="$MEMORY" \
    "$IMAGE" bash -c 'until [ -f .runner ]; do sleep 2; done; exec ./run.sh' >/dev/null

  printf '%s\n' "$token" | docker exec -i "$name" bash -c '
    IFS= read -r token
    env -u ACTIONS_RUNNER_PRINT_LOG_TO_STDOUT ./config.sh --unattended --replace --url "$1" --name "$2" --labels "$3" --token "$token"
  ' _ "$repo_url" "$name" "$LABEL"
  echo "$name registered"
done
