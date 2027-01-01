#!/usr/bin/env bash
# OptiGate's one-line installer, for a fresh Linux machine:
#
#   curl -fsSL https://raw.githubusercontent.com/J1nx888/OptiGate/main/install.sh | sudo bash
#
# It installs what's missing to run OptiGate (git, and Docker Engine with
# the compose plugin, after asking), clones the repository into
# /opt/optigate (or updates the checkout already there), and runs its
# setup.sh, which asks its questions on this terminal. Run the same command
# again to upgrade.
#
# Optional settings, passed to bash (curl ... | sudo OPTIGATE_REF=v1.0.1 bash):
#   OPTIGATE_DIR             where the checkout lives (default /opt/optigate)
#   OPTIGATE_REF             a release tag or branch (default: the repository's
#                            default branch, which is the latest release)
#   OPTIGATE_REPO            the repository to clone
#   OPTIGATE_INSTALL_DOCKER  yes or no: install Docker without asking (needed
#                            to install it when there's no terminal to ask on)
#
# Everything runs inside main(), called on the last line, so a download cut
# off part-way runs nothing.
set -euo pipefail

OPTIGATE_REPO="${OPTIGATE_REPO:-https://github.com/J1nx888/OptiGate.git}"
OPTIGATE_DIR="${OPTIGATE_DIR:-/opt/optigate}"
OPTIGATE_REF="${OPTIGATE_REF:-}"
OPTIGATE_INSTALL_DOCKER="${OPTIGATE_INSTALL_DOCKER:-}"
# Where the questions are asked and answered. Under `curl | bash` this
# script's own stdin is the download, so the questions go to the terminal.
# tests/test_install_script.py points it at a file.
OG_INSTALL_TTY="${OG_INSTALL_TTY:-/dev/tty}"
# Docker's own install script for Debian, Ubuntu, Fedora, RHEL and others.
OG_DOCKER_SCRIPT_URL="${OG_DOCKER_SCRIPT_URL:-https://get.docker.com}"

# The lock setup.sh takes, held here from before the checkout is touched
# until setup.sh ends, so an upgrade from the dashboard can't run meanwhile.
OG_SETUP_LOCK="${OG_SETUP_LOCK:-/run/optigate-setup.lock}"

say() { printf '%s\n' "$*"; }
fail() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

# Whether there's a terminal to ask on: /dev/tty exists even without one,
# so try opening it.
have_tty() { { : < "$OG_INSTALL_TTY"; } 2>/dev/null; }

ask_yes() {  # ask_yes "question" DEFAULT(y|n): true for yes
  local answer=""
  if have_tty; then
    read -rp "$1" answer < "$OG_INSTALL_TTY" || answer=""
  fi
  case "${answer:-$2}" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

# git with the checkout's directory trusted: a checkout made by another
# account is otherwise refused as "dubious ownership" when root runs git.
g() { git -c safe.directory="$OPTIGATE_DIR" -C "$OPTIGATE_DIR" "$@"; }

install_packages() {  # install_packages PKG...
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -qq && apt-get install -y -qq "$@"
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y -q "$@"
  else
    fail "please install $* with your package manager, then run this again."
  fi
}

ensure_tools() {
  local missing=""
  command -v git >/dev/null 2>&1 || missing="$missing git"
  command -v curl >/dev/null 2>&1 || missing="$missing curl"
  [ -e /etc/ssl/certs/ca-certificates.crt ] || [ -e /etc/pki/tls/certs/ca-bundle.crt ] \
    || missing="$missing ca-certificates"
  if [ -n "$missing" ]; then
    say "Installing$missing..."
    # shellcheck disable=SC2086 # one word per package
    install_packages $missing
  fi
}

docker_ready() { command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; }

ensure_docker() {
  if docker_ready; then
    say "Docker and its compose plugin: found."
  else
    if command -v docker >/dev/null 2>&1; then
      say "Docker is installed, but without the 'docker compose' plugin."
    else
      say "Docker isn't installed."
    fi
    local yes=1
    case "$OPTIGATE_INSTALL_DOCKER" in
      yes|y|1) ;;
      no|n|0) yes=0 ;;
      *)
        if ! have_tty; then
          fail "no terminal to ask on: set OPTIGATE_INSTALL_DOCKER=yes to install Docker, or install it first (https://docs.docker.com/engine/install/)."
        fi
        ask_yes "Install Docker Engine now, with Docker's own install script ($OG_DOCKER_SCRIPT_URL)? [Y/n]: " y || yes=0 ;;
    esac
    [ "$yes" = 1 ] || fail "OptiGate needs Docker Engine with the compose plugin: https://docs.docker.com/engine/install/"
    local script
    script="$(mktemp)"
    curl -fsSL "$OG_DOCKER_SCRIPT_URL" -o "$script"
    sh "$script"
    rm -f "$script"
    docker_ready || fail "Docker's install finished, but 'docker compose' still doesn't work."
  fi
  # A fresh install, or a daemon that isn't running: start it now and at boot.
  if ! docker info >/dev/null 2>&1 && command -v systemctl >/dev/null 2>&1; then
    systemctl enable --now docker >/dev/null 2>&1 || true
  fi
}

# The ref to check out: OPTIGATE_REF, else the remote's default branch.
wanted_ref() {
  if [ -n "$OPTIGATE_REF" ]; then
    printf '%s' "$OPTIGATE_REF"
    return
  fi
  local head
  head="$(g symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null || true)"
  printf '%s' "${head#origin/}"
}

checkout_ref() {  # checkout_ref REF: a branch follows origin; a tag is checked out as is
  local ref=$1
  [ -n "$ref" ] || ref=main
  if g show-ref --verify -q "refs/remotes/origin/$ref"; then
    g checkout -q "$ref" 2>/dev/null || g checkout -q -b "$ref" "origin/$ref"
    g merge -q --ff-only "origin/$ref" || fail "$OPTIGATE_DIR's $ref has commits the repository doesn't; update it by hand."
  else
    g checkout -q "$ref" || fail "no release or branch called '$ref' in $OPTIGATE_REPO."
  fi
}

get_code() {
  if [ -d "$OPTIGATE_DIR/.git" ]; then
    say "Updating the checkout in $OPTIGATE_DIR..."
    # Untracked files (.env) are expected; changed tracked files would be
    # overwritten or block the update, so they stop it instead.
    if [ -n "$(g status --porcelain --untracked-files=no)" ]; then
      fail "$OPTIGATE_DIR has local changes to OptiGate's files (git status shows them); commit or undo them, then run this again."
    fi
    g fetch -q --tags origin
    g remote set-head origin --auto >/dev/null 2>&1 || true
  elif [ -e "$OPTIGATE_DIR" ] && [ -n "$(ls -A "$OPTIGATE_DIR" 2>/dev/null)" ]; then
    fail "$OPTIGATE_DIR exists and isn't an OptiGate checkout; choose another with OPTIGATE_DIR=..."
  else
    say "Downloading OptiGate into $OPTIGATE_DIR..."
    mkdir -p "$(dirname "$OPTIGATE_DIR")"
    git clone -q "$OPTIGATE_REPO" "$OPTIGATE_DIR"
  fi
  checkout_ref "$(wanted_ref)"
  say "OptiGate $(g describe --tags --always 2>/dev/null || echo '?') is in $OPTIGATE_DIR."
}

main() {
  say "=== OptiGate installer ==="
  [ "$(uname -s)" = Linux ] || fail "OptiGate runs on a Linux machine (with Docker Engine; Docker Desktop isn't supported)."
  [ "$(id -u)" = 0 ] || fail "run it as root, e.g.: curl -fsSL <this script's URL> | sudo bash"

  ensure_tools
  ensure_docker
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$OG_SETUP_LOCK"
    flock -n 9 || fail "an OptiGate setup or upgrade is already running; run this again once it has finished."
    export OG_SETUP_LOCKED=1
  fi
  get_code

  say
  cd "$OPTIGATE_DIR"
  local status=0
  if have_tty; then
    bash ./setup.sh < "$OG_INSTALL_TTY" || status=$?
  else
    say "No terminal to answer setup's questions on: it takes every default"
    say "(a generated admin password is printed below; save it)."
    bash ./setup.sh < /dev/null || status=$?
  fi

  say
  say "OptiGate lives in $OPTIGATE_DIR. To upgrade, run the same install command"
  say "again, or: cd $OPTIGATE_DIR && sudo git pull && sudo ./setup.sh"
  return "$status"
}

main "$@"
