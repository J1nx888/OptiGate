#!/usr/bin/env bash
# One-command setup: writes .env if needed, installs the host pieces (Linux),
# builds and starts the containers, then checks that everything came up.
set -euo pipefail
# mapfile, and an empty "${array[@]}" under set -u, need bash 4.4 (macOS ships 3.2).
if [ "${BASH_VERSINFO[0]}" -lt 4 ] || { [ "${BASH_VERSINFO[0]}" -eq 4 ] && [ "${BASH_VERSINFO[1]}" -lt 4 ]; }; then
  echo "setup.sh needs bash 4.4 or newer; this is bash $BASH_VERSION." >&2
  echo "On a Mac: brew install bash, then run it with that bash: \$(brew --prefix)/bin/bash ./setup.sh" >&2
  exit 1
fi
cd "$(dirname "$0")"

# ---------------------------------------------------------------------------
# Helpers. tests/test_setup_script.py sources this file with OG_SETUP_LIB=1
# to exercise them without running the setup below.
# ---------------------------------------------------------------------------

# Answers a prompt; EOF (a non-interactive run) counts as an empty answer
# instead of ending the script under `set -e`.
ask() {  # ask VAR "prompt"
  local __answer=""
  read -rp "$2" __answer || __answer=""
  printf -v "$1" '%s' "$__answer"
}

random_secret() {  # random_secret BYTES
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 "$1"
  else
    head -c "$1" /dev/urandom | base64
  fi
}

# The interface, router and time zone this machine uses, for the prompts.
# Each prints nothing if it can't tell.
detect_iface() {
  ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n1 || true
}
detect_gateway_ip() {
  ip route show default 2>/dev/null | sed -n 's/^default via \([0-9.]*\).*/\1/p' | head -n1 || true
}
detect_gateway_mac() {  # detect_gateway_mac GATEWAY_IP
  [ -n "${1:-}" ] || return 0
  # One ping so the kernel has a fresh neighbour entry to read.
  ping -c 1 -W 1 "$1" >/dev/null 2>&1 || true
  ip neigh show "$1" 2>/dev/null | sed -n 's/.* lladdr \([0-9a-fA-F:]*\).*/\1/p' | head -n1 || true
}
detect_time_zone() {
  local tz=""
  if command -v timedatectl >/dev/null 2>&1; then
    tz="$(timedatectl show -p Timezone --value 2>/dev/null || true)"
  fi
  if [ -z "$tz" ] && [ -r /etc/timezone ]; then
    tz="$(head -n1 /etc/timezone)"
  fi
  if [ -z "$tz" ] && [ -L /etc/localtime ]; then
    tz="$(readlink /etc/localtime | sed -n 's|.*/zoneinfo/||p')"
  fi
  printf '%s' "$tz"
}

valid_mac() { [[ ${1:-} =~ ^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$ ]]; }
valid_ipv4() { [[ ${1:-} =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; }

# LOCAL_NETWORK's form: IPv4 addresses or CIDRs, separated by spaces.
valid_cidr_list() {
  local item
  [ -n "${1:-}" ] || return 1
  for item in $1; do
    [[ $item =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}(/([0-9]|[12][0-9]|3[0-2]))?$ ]] || return 1
  done
}

# A value from .env, read the way Docker Compose reads it: the single or
# double quotes setup.sh writes removed, and on an unquoted value a trailing
# " # comment" dropped. A Windows line ending is ignored.
env_value() {  # env_value KEY
  [ -f .env ] || return 0
  sed -n "s/^$1=//p" .env | tail -n1 | tr -d '\r' | sed \
    -e "s/^'\(.*\)'[[:space:]]*\(#.*\)\{0,1\}\$/\1/" -e t \
    -e "s/^\"\(.*\)\"[[:space:]]*\(#.*\)\{0,1\}\$/\1/" -e t \
    -e 's/[[:space:]]\{1,\}#.*$//' -e 's/[[:space:]]*$//'
}

# Sets KEY in .env if it's missing or blank; never changes a value that's set.
env_blank() {  # env_blank KEY
  local tmp
  tmp="$(mktemp)"
  sed "s|^$1=.*|$1=''|" .env > "$tmp"
  cat "$tmp" > .env
  rm -f "$tmp"
}

env_fill() {  # env_fill KEY VALUE
  local key=$1 value=$2 tmp
  [ -n "$value" ] || return 1
  [ -z "$(env_value "$key")" ] || return 1
  if grep -qE "^$key=" .env; then
    tmp="$(mktemp)"
    sed "s|^$key=.*|$key='$value'|" .env > "$tmp"
    cat "$tmp" > .env
    rm -f "$tmp"
  else
    # A last line without its line break would run into the new one.
    [ -z "$(tail -c1 .env)" ] || echo >> .env
    printf "%s='%s'\n" "$key" "$value" >> .env
  fi
}

# The ports other LAN devices must be able to reach on this machine:
#   80    block page for DNS-blocked sites (dashboard's block_page_server)
#   443   https://optigate.home, the kids' pages (kids-tls)
#   3129  Squid, HTTP of bump-enabled devices (interception redirect)
#   3130  sni-router, HTTPS of bump-enabled devices (interception redirect)
#   3131  captive portal for devices not yet signed in (interception redirect)
#   DNS_PORT (tcp+udp)  Technitium, every device's DNS (interception redirect)
#   8787  the dashboard, only when DASHBOARD_BIND isn't loopback
# Prints two lines: "tcp <comma list>" and "udp <comma list>".
lan_ports() {
  local dns bind tcp
  dns="$(env_value DNS_PORT)"; dns="${dns:-5356}"
  bind="$(env_value DASHBOARD_BIND)"; bind="${bind:-127.0.0.1}"
  tcp="80,443,3129,3130,3131,$dns"
  case "$bind" in
    127.*|localhost) ;;
    *) tcp="$tcp,8787" ;;
  esac
  echo "tcp $tcp"
  echo "udp $dns"
}

# Away from home and remote admin (internal #214, #247): phones reach this machine
# on this UDP port from the internet, then over the tunnel interface.
TUNNEL_IFACE=optigate0
tunnel_port() {
  local port
  port="$(env_value TUNNEL_PORT)"
  printf '%s' "${port:-51820}"
}

# Host tools the host services use, as "command:package" (Debian/Ubuntu names).
HOST_TOOLS="ethtool:ethtool conntrack:conntrack nft:nftables tc:iproute2 ip:iproute2 ping:iputils-ping python3:python3 systemd-sysusers:systemd"

missing_host_packages() {
  local pair cmd pkg out=""
  for pair in $HOST_TOOLS; do
    cmd=${pair%%:*}; pkg=${pair#*:}
    if ! command -v "$cmd" >/dev/null 2>&1; then
      case " $out " in *" $pkg "*) ;; *) out="$out $pkg" ;; esac
    fi
  done
  printf '%s' "${out# }"
}

# power-profiles-daemon's unit-file state: "absent" (not installed), "masked",
# or what systemd reports otherwise (enabled, disabled, static...) -- each of
# which still lets it start, at boot or on demand over D-Bus, and put back its
# own "balanced" CPU profile over the NIC tuning's performance one.
power_profiles_state() {
  local state
  state=$(systemctl is-enabled power-profiles-daemon.service 2>/dev/null) || true
  case "$state" in
    ""|not-found) echo absent ;;
    masked|masked-runtime) echo masked ;;
    *) echo "$state" ;;
  esac
}

# Ports OptiGate's default services listen on with host networking, as
# "proto:port:service". On a first install anything already holding one of
# them (a web server on 80, a dev server on 3000...) makes that service
# crash-loop with "address already in use".
listen_ports() {
  local dns api p
  dns="$(env_value DNS_PORT)"; dns="${dns:-5356}"
  api="$(env_value TECHNITIUM_API_PORT)"; api="${api:-5380}"
  for p in 80:dashboard 443:kids-tls 3128:proxy 3129:proxy 3130:sni-router \
           3131:dashboard 3140:proxy 8404:sni-router 8787:dashboard-tls 8788:dashboard \
           "$dns:technitium" "$api:technitium"; do
    echo "tcp:$p"
  done
  echo "udp:$dns:technitium"
}

# Which of listen_ports() something on this machine already listens on,
# as "proto/port(service)" words. Prints nothing without `ss`.
busy_ports() {
  command -v ss >/dev/null 2>&1 || return 0
  local listening entry proto rest port out=""
  # Local address is the 4th column; keep only the port after its last colon.
  listening="$( { ss -ltn 2>/dev/null | awk 'NR > 1 {print "tcp " $4}'
                  ss -lun 2>/dev/null | awk 'NR > 1 {print "udp " $4}'; } | sed 's/ .*:/ /')"
  for entry in $(listen_ports); do
    proto=${entry%%:*}; rest=${entry#*:}; port=${rest%%:*}
    if printf '%s\n' "$listening" | grep -qx "$proto $port"; then
      case "$out " in *" $proto/$port("*) ;; *) out="$out $proto/$port(${rest#*:})" ;; esac
    fi
  done
  printf '%s' "${out# }"
}

# Whether root should not trust a path: a link, not root's own, or writable
# by group or others. The upgrade service's CheckoutOwner uses the same rule.
unsafe_path() {  # unsafe_path PATH
  local info
  [ -L "$1" ] && return 0
  info="$(stat -c '%u %a' "$1" 2>/dev/null)" || return 1
  [ "${info%% *}" = 0 ] || return 0
  (( 8#${info##* } & 8#022 )) && return 0
  return 1
}

# What root runs or trusts from this checkout that another account could
# change, one path per line: whoever can edit setup.sh or .git/config while
# root runs them has root. The folders above count too.
checkout_unsafe_paths() {
  local place dir
  for place in . .git .git/config setup.sh upgrade upgrade/allowed_signers; do
    [ -e "$place" ] || [ -L "$place" ] || continue
    if unsafe_path "$place"; then
      if [ "$place" = . ]; then echo "$PWD"; else echo "$PWD/$place"; fi
    fi
  done
  dir="$(dirname "$PWD")"
  while :; do
    unsafe_path "$dir" && echo "$dir"
    [ "$dir" = / ] && break
    dir="$(dirname "$dir")"
  done
  return 0
}

# A layer's state from its containers: "running" if any runs, "stopped" if
# they exist but none runs, nothing if it was never started.
layer_state() {  # layer_state CONTAINER...
  local c state out=""
  for c in "$@"; do
    state="$(docker inspect -f '{{.State.Status}}' "$c" 2>/dev/null || true)"
    case "$state" in
      "") ;;
      running) out=running ;;
      *) [ -n "$out" ] || out=stopped ;;
    esac
  done
  printf '%s' "$out"
}

# The interception layer's state: "running" if any of its containers runs,
# "stopped" if they exist but none runs, nothing if it was never started.
interception_state() {
  layer_state optigate-controller optigate-arp-worker optigate-nftables-manager
}

# ---------------------------------------------------------------------------
# Safety scanning's checker: the `safety-worker` service, optional. It judges
# conversations and writes down what flagged videos say, with models of about
# 5 GB. SAFETY_CHECKER in .env says whether this box has it (yes or no).
# ---------------------------------------------------------------------------
checker_service=safety-worker
checker_container=optigate-safety-worker
checker_min_cores=4
checker_min_memory_gb=14  # what a 16 GB machine reports once its graphics took a share
checker_min_disk_gb=30    # the image and what building it leaves

# What this machine can't do without for the checker, nothing when it has it
# all: Docker refuses the container on fewer cores, and its programs stop on
# another CPU.
checker_cannot() {
  local cpuinfo="${OG_CPUINFO_PATH:-/proc/cpuinfo}" flags f
  if [ "$(nproc 2>/dev/null || echo 0)" -lt "$checker_min_cores" ]; then
    printf '%s' "at least $checker_min_cores processor cores"
    return
  fi
  flags=" $(sed -n 's/^flags[[:space:]]*: //p' "$cpuinfo" 2>/dev/null | head -n1) "
  for f in avx2 fma f16c; do
    case "$flags" in *" $f "*) ;; *) printf '%s' "an x86-64 processor with AVX2"; return ;; esac
  done
}

# What this machine is short of for installing the checker, nothing when it isn't.
checker_short_of() {
  local kb_per_gb=$((1024 * 1024)) memory_kb disk_kb root
  memory_kb="$(sed -n 's/^MemTotal:[[:space:]]*\([0-9]*\) kB.*/\1/p' "${OG_MEMINFO_PATH:-/proc/meminfo}" 2>/dev/null || true)"
  if [ "${memory_kb:-0}" -lt $((checker_min_memory_gb * kb_per_gb)) ]; then
    printf '%s' "16 GB of memory"
    return
  fi
  root="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)"
  disk_kb="$(df -Pk "${root:-/}" 2>/dev/null | awk 'NR == 2 { print $4 }' || true)"
  if [ "${disk_kb:-0}" -lt $((checker_min_disk_gb * kb_per_gb)) ]; then
    printf '%s' "$checker_min_disk_gb GB of free disk space"
  fi
}

# Settles SAFETY_CHECKER once somebody answers: a run without a terminal, or on
# a machine that can't take the checker now, leaves it blank and asks next time.
# A box that has the checker already, from before it was a choice, keeps it.
choose_checker() {
  local missing answer=""
  [ -z "$(env_value SAFETY_CHECKER)" ] || return 0
  if [ -n "$(layer_state "$checker_container")" ]; then
    env_fill SAFETY_CHECKER yes
    return 0
  fi

  echo
  missing="$(checker_cannot)"
  [ -n "$missing" ] || missing="$(checker_short_of)"
  if [ -n "$missing" ]; then
    echo "Safety scanning's checker is left out: it needs $missing."
    echo "Everything else works without it (docs/features/safety-scanning.md)."
    return 0
  fi

  echo "Safety scanning is an optional check of a child's Android phone, off until"
  echo "you turn it on. Its checker on this machine looks for bullying and grooming"
  echo "in conversations, and writes down what flagged videos say. It takes a"
  echo "download of about 5 GB and up to 8 GB of memory while it works. The phones"
  echo "check photos, videos and words without it."
  if ! read -rp "Install safety scanning's checker? [y/N]: " answer; then
    echo
    echo "No answer, so it's left out for now. Setup asks again next time."
    return 0
  fi
  case "$answer" in
    y|Y|yes|YES) env_fill SAFETY_CHECKER yes ;;
    *) env_fill SAFETY_CHECKER no
       echo "Left out. To add it later, set SAFETY_CHECKER=yes in .env and run this again."
       ;;
  esac
}

# Installs, updates or removes the checker, as .env says. On its own, after the
# rest is up: a download that fails leaves the household filtered.
apply_checker() {
  local wanted
  wanted="$(env_value SAFETY_CHECKER)"
  case "${wanted,,}" in
    yes) install_checker ;;
    no) remove_checker ;;
    "") ;;
    *) echo
       echo "  warn  SAFETY_CHECKER in .env is '$wanted', neither yes nor no: safety scanning's checker is left as it is"
       ;;
  esac
}

remove_checker() {
  [ -n "$(layer_state "$checker_container")" ] || return 0
  echo
  if docker rm -f "$checker_container" >/dev/null 2>&1; then
    echo "  ok    safety scanning's checker removed (SAFETY_CHECKER in .env is no)"
  else
    echo "  warn  couldn't remove safety scanning's checker -- run: sudo docker rm -f $checker_container"
  fi
}

install_checker() {
  local missing settle="${OG_SETUP_SETTLE_SECONDS:-5}"
  echo
  missing="$(checker_cannot)"
  if [ -n "$missing" ]; then
    echo "  warn  safety scanning's checker isn't started: it needs $missing"
    return 0
  fi
  echo "Installing safety scanning's checker (the first time downloads about 5 GB)..."
  if docker compose "${compose_files[@]}" --profile safety up -d --build "$checker_service" \
      && sleep "$settle" && [ "$(layer_state "$checker_container")" = running ]; then
    echo "  ok    safety scanning's checker running"
  else
    echo "  warn  couldn't install, update or start safety scanning's checker. The rest of"
    echo "        OptiGate isn't affected; run ./setup.sh again to retry, or see:"
    echo "        docker logs $checker_container"
  fi
}

# What this script is about to start, kept on disk until it has started
# (internal #823): a run cut short leaves some containers stopped or gone, and the
# next one would take a half-started layer for one stopped on purpose.
unfinished_file=.setup-unfinished
unfinished_start() {  # unfinished_start interception|files|service
  sed -n "s/^$1=//p" "$unfinished_file" 2>/dev/null || true
}

remember_start() {
  local f files=""
  for f in "${compose_files[@]}"; do [ "$f" = -f ] || files="${files:+$files,}$f"; done
  {
    echo "interception=$interception"
    echo "files=$files"
    printf 'service=%s\n' "${services[@]}"
  } > "$unfinished_file.tmp"
  mv "$unfinished_file.tmp" "$unfinished_file"
  # On disk before anything stops: a power cut may be what ends this run.
  sync
}

forget_start() { rm -f "$unfinished_file"; }

running_names() { docker ps --filter 'name=^optigate-' --format '{{.Names}}' 2>/dev/null | sort; }

# Whether every container that ran when this run began runs again.
all_back() { [ -z "$(comm -23 <(printf '%s\n' "$names_before") <(running_names))" ]; }

# The compose files a container was started with, comma-separated.
recorded_compose_files() {  # recorded_compose_files CONTAINER
  docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$1" 2>/dev/null || true
}

# The compose files the running box was started with (internal #463), as -f
# arguments in the array `compose_files`: an upgrade run with the default
# file alone recreates the services without an overlay's mounts and
# leaves the overlay's own services on their old images. Compose records
# the files on every container it creates. Nothing recorded (a first
# install), or a file outside this folder or gone: the default file.
compose_files=()
read_compose_files() {
  local recorded longest="" f IFS=,
  for recorded in "$(recorded_compose_files optigate-dashboard)" "$(recorded_compose_files optigate-controller)" \
                  "$(unfinished_start files)"; do
    [ "${#recorded}" -gt "${#longest}" ] && longest="$recorded"
  done
  compose_files=()
  for f in $longest; do
    case "$f" in
      "$PWD"/*) [ -f "$f" ] || { compose_files=(); return 0; } ;;
      *) compose_files=(); return 0 ;;
    esac
    compose_files+=(-f "$f")
  done
}

# The services to start: every default one (and every interception one
# when that layer runs: $profile, set before this is called), and every one running now,
# whatever its profile (naming a service starts it even when its profile
# isn't on), or meant to run by a run that was cut short. An upgrade then
# restarts what ran, and nothing it didn't.
# A running service this version no longer defines is left out: Compose
# refuses the whole command for one unknown name ("no such service"), and
# a box upgraded from 1.0.x still runs its old DNS server (internal #729). A Compose
# too old for --profile '*' is asked for each profile by name instead.
upgrade_services() {
  local project known
  known="$(docker compose "${compose_files[@]}" --profile '*' config --services 2>/dev/null || true)"
  [ -n "$known" ] || known="$(docker compose "${compose_files[@]}" --profile interception --profile away \
    config --services 2>/dev/null || true)"
  {
    # $profile: with the interception layer running, its services too,
    # including one this version adds (technitium-builder, new since 1.0).
    docker compose "${compose_files[@]}" $profile config --services 2>/dev/null
    project="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' optigate-dashboard \
      2>/dev/null || true)"
    {
      [ -z "$project" ] || docker ps --filter "label=com.docker.compose.project=$project" \
        --format '{{.Label "com.docker.compose.service"}}' 2>/dev/null
      unfinished_start service
    } | if [ -n "$known" ]; then grep -Fx -f <(printf '%s\n' "$known") || true; else cat; fi
  } | sed -e '/^$/d' -e "/^$checker_service\$/d" | sort -u  # apply_checker() has the checker
}

# Starts the services: `up "$@"`, tried twice. If that fails, everything that
# can run is started, whether this version's container or the one before it,
# and the run ends: a failed start must not leave the box down.
start_services() {  # start_services [--build]
  docker compose "${compose_files[@]}" $profile up -d "$@" "${services[@]}" && return 0
  echo "Starting the containers failed; trying once more..."
  docker compose "${compose_files[@]}" $profile up -d "$@" "${services[@]}" && return 0
  start_what_there_is
  return 1
}

start_what_there_is() {
  local there
  there="$(docker compose "${compose_files[@]}" $profile ps -aq "${services[@]}" 2>/dev/null || true)"
  echo "Still failing: starting again the containers there are." >&2
  [ -z "$running_before$there" ] || docker start $running_before $there >/dev/null 2>&1 || true
  # With everything back, the next run sees for itself what runs, and a layer
  # stopped on purpose until then stays stopped. The note of a run cut short stays.
  if [ -z "$cut_short_before" ] && all_back; then forget_start; fi
}

[ "${OG_SETUP_LIB:-}" = 1 ] && return 0

# ---------------------------------------------------------------------------

echo "=== OptiGate setup ==="
echo

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required but wasn't found."
  echo "Install Docker Desktop (Mac/Windows) or Docker Engine (Linux):"
  echo "  https://docs.docker.com/get-docker/"
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "This needs the 'docker compose' plugin (bundled with recent"
  echo "Docker Desktop / Docker Engine installs)."
  exit 1
fi

# Before anything on the host changes: `docker compose version` works
# without the daemon, so check the daemon itself too.
if ! docker info >/dev/null 2>&1; then
  echo "Docker is installed, but this account can't reach the Docker daemon."
  echo "Start it (sudo systemctl start docker), then run this again as root"
  echo "(sudo ./setup.sh) or as a member of the docker group."
  exit 1
fi

os="$(uname -s 2>/dev/null || echo unknown)"
is_root=0
[ "$(id -u)" = "0" ] && is_root=1

# One run at a time: an upgrade from the dashboard and a run by hand would
# both rewrite .env and start containers. install.sh takes the same lock
# before it touches the checkout, and passes it down (OG_SETUP_LOCKED).
if [ -z "${OG_SETUP_LOCKED:-}" ] && command -v flock >/dev/null 2>&1; then
  if [ "$is_root" = 1 ]; then
    setup_lock="${OG_SETUP_LOCK:-/run/optigate-setup.lock}"
  else
    setup_lock="${OG_SETUP_LOCK:-${XDG_RUNTIME_DIR:-/tmp}/optigate-setup-$(id -u).lock}"
  fi
  exec 9>"$setup_lock"
  if ! flock -n 9; then
    echo "Another setup.sh run, or an upgrade from the dashboard, is still going." >&2
    echo "Run this again once it has finished." >&2
    exit 1
  fi
fi

password_untold=0
guess=""
host_ip_guess=""
if command -v ip >/dev/null 2>&1; then
  host_ip_guess="$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' || true)"
fi
if [ -z "${host_ip_guess:-}" ] && command -v ipconfig >/dev/null 2>&1; then
  # Git Bash on Windows: pull the first IPv4 address out of ipconfig.
  host_ip_guess="$(ipconfig 2>/dev/null | sed -n 's/.*IPv4 Address[^:]*: *\([0-9.]*\).*/\1/p' | head -n1 | tr -d '\r')"
fi
if [ -n "${host_ip_guess:-}" ]; then
  guess="$(printf '%s' "$host_ip_guess" | awk -F. '{print $1"."$2"."$3".0/24"}')"
fi

iface_guess="$(detect_iface)"
gateway_ip_guess="$(detect_gateway_ip)"
gateway_mac_guess="$(detect_gateway_mac "$gateway_ip_guess")"
tz_guess="$(detect_time_zone)"

if [ -f .env ]; then
  echo ".env already exists -- leaving your answers as they are."
  echo "(Delete .env first if you want to redo the questions below. The admin"
  echo "password stays the one the dashboard already stored, if it has one.)"
else
  echo "A few questions, then this will build and start everything."
  echo
  echo "LAN CIDR: the network your kids' devices connect from. This is a"
  echo "belt-and-suspenders check on top of each device's own assignment."
  echo "It only works with host networking (Linux); under Docker Desktop the"
  echo "proxy can't see real client IPs, so enter 'none' to disable it there."
  for attempt in 1 2 3; do
    ask local_network "LAN CIDR devices will connect from [${guess:-192.168.1.0/24}]: "
    local_network="${local_network:-${guess:-192.168.1.0/24}}"
    case "$local_network" in
      none|NONE|off|disabled) local_network=""; break ;;
    esac
    valid_cidr_list "$local_network" && break
    echo "  '$local_network' isn't a CIDR like 192.168.1.0/24 (several: separate them with spaces)."
    [ "$attempt" != 3 ] || { echo "Run setup.sh again." >&2; exit 1; }
  done

  ask household_tz "Household time zone, for schedules [${tz_guess:-UTC}]: "
  household_tz="${household_tz:-${tz_guess:-UTC}}"

  ask dash_user "Dashboard admin username [admin]: "
  dash_user="${dash_user:-admin}"

  dash_pass=""
  read -rsp "Dashboard admin password (leave blank to generate one): " dash_pass || dash_pass=""
  echo
  if [ -z "$dash_pass" ]; then
    dash_pass="$(random_secret 12)"
    # Only on the terminal itself: a run without one (install.sh from
    # cloud-init, a provisioning tool) has its output kept in logs.
    setup_tty="${OG_SETUP_TTY:-/dev/tty}"
    if { : > "$setup_tty"; } 2>/dev/null; then
      echo "Generated password: $dash_pass" > "$setup_tty"
      echo "(Save this now -- it isn't shown again, and it's removed from .env once"
      echo "the dashboard has started and stored its own hash of it.)"
    else
      password_untold=1
      echo "Generated an admin password. It isn't printed: this run has no terminal,"
      echo "and its output may be logged. Read it with: sudo grep DASHBOARD_PASSWORD $PWD/.env"
      echo "It stays in .env until you've logged in and run ./setup.sh again."
    fi
  fi

  ask lan_dash "Allow the dashboard from other devices on your LAN (not just this machine)? [y/N]: "
  dash_bind="127.0.0.1"
  case "${lan_dash:-N}" in
    y|Y) dash_bind="0.0.0.0" ;;
  esac

  # DASHBOARD_URL's address is what devices reach this machine at: the
  # certificate download and block page (port 80), https://optigate.home
  # (443) and the quarantine page all need it, so it isn't optional. A
  # dashboard limited to this machine costs a child's device nothing.
  dash_ip=""
  for attempt in 1 2 3; do
    ask dash_ip "This machine's LAN IP address, which devices reach it at [${host_ip_guess:-<enter manually>}]: "
    dash_ip="${dash_ip:-${host_ip_guess:-}}"
    if [ -z "$dash_ip" ] || valid_ipv4 "$dash_ip"; then
      break
    fi
    echo "  '$dash_ip' isn't an IPv4 address like 192.168.1.200."
    dash_ip=""
  done
  dashboard_url=""
  if [ -n "$dash_ip" ]; then
    dashboard_url="http://${dash_ip}:8787"
  else
    echo "  No address given: the certificate download, the block page,"
    echo "  https://optigate.home and the quarantine page stay off until"
    echo "  DASHBOARD_URL='http://<this machine's IP>:8787' is set in .env."
  fi

  # The interception layer (started separately, later) needs the LAN
  # interface and the router's address; arp-worker and controller refuse to
  # start without them (no safe default exists). Asked now, prefilled from
  # this machine's own routing table, so nobody has to edit .env by hand.
  echo
  echo "Interception settings -- only used once you start the interception layer"
  echo "(see the end of this script). Press Enter to accept what was detected."
  ask arp_iface "  LAN network interface [${iface_guess:-<enter manually>}]: "
  arp_iface="${arp_iface:-$iface_guess}"
  if [ -n "$arp_iface" ] && command -v ip >/dev/null 2>&1 && ! ip link show "$arp_iface" >/dev/null 2>&1; then
    echo "  This machine has no interface called '$arp_iface' (ip link lists them);"
    echo "  arp-worker won't start until ARP_WORKER_IFACE in .env names one."
  fi
  ask gateway_ip "  Your router's IP address [${gateway_ip_guess:-<enter manually>}]: "
  gateway_ip="${gateway_ip:-$gateway_ip_guess}"
  if [ "$gateway_ip" != "$gateway_ip_guess" ]; then
    gateway_mac_guess="$(detect_gateway_mac "$gateway_ip")"
  fi
  ask gateway_mac "  Your router's MAC address [${gateway_mac_guess:-<enter manually>}]: "
  gateway_mac="${gateway_mac:-$gateway_mac_guess}"
  if [ -n "$gateway_ip" ] && ! valid_ipv4 "$gateway_ip"; then
    echo "  '$gateway_ip' isn't an IPv4 address -- left blank; set GATEWAY_IP in .env later."
    gateway_ip=""
  fi
  if [ -n "$gateway_mac" ] && ! valid_mac "$gateway_mac"; then
    echo "  '$gateway_mac' isn't a MAC address -- left blank; set GATEWAY_MAC in .env later."
    gateway_mac=""
  fi

  # Values are single-quoted: Docker Compose takes a single-quoted .env
  # value literally, so a typed password containing `$` or ` #` isn't
  # expanded or cut short (internal #128). A single quote itself can't be
  # represented that way, so it's refused.
  case "${local_network}${dash_user}${dash_pass}${household_tz}${arp_iface}" in
    *"'"*) echo "Answers can't contain a single quote ('). Run setup.sh again." >&2; exit 1 ;;
  esac
  # umask 077: .env holds plaintext passwords, so owner-only from the
  # moment it exists (internal #128).
  ( umask 077
  cat > .env << EOF
LOCAL_NETWORK='${local_network}'
HOUSEHOLD_TIME_ZONE='${household_tz}'
DASHBOARD_USER='${dash_user}'
DASHBOARD_PASSWORD='${dash_pass}'
DASHBOARD_BIND='${dash_bind}'
DASHBOARD_URL='${dashboard_url}'
ARP_WORKER_IFACE='${arp_iface}'
GATEWAY_IP='${gateway_ip}'
GATEWAY_MAC='${gateway_mac}'
EOF
  )
  echo
  echo "Wrote .env"
fi

# An install made before setup.sh asked for these (internal #136), or one where
# the box's address was left out: fill in what can be detected, never
# overwriting a value that's already set.
filled=""
for pair in "ARP_WORKER_IFACE:$iface_guess" "GATEWAY_IP:$gateway_ip_guess" \
            "GATEWAY_MAC:$gateway_mac_guess" "HOUSEHOLD_TIME_ZONE:$tz_guess" \
            "DASHBOARD_URL:http://$host_ip_guess:8787"; do
  key=${pair%%:*}; value=${pair#*:}
  case "$key:$value" in
    GATEWAY_MAC:*) valid_mac "$value" || value="" ;;
    GATEWAY_IP:*) valid_ipv4 "$value" || value="" ;;
    DASHBOARD_URL:*) valid_ipv4 "$host_ip_guess" || value="" ;;
    *"'"*) value="" ;;
  esac
  if env_fill "$key" "$value"; then filled="$filled $key=$value"; fi
done
if [ -n "$filled" ]; then
  echo "Filled in missing .env settings from this machine:$filled"
  echo "(Check them; edit .env if any is wrong.)"
fi

choose_checker

# .env holds plaintext passwords: owner-only, including on an install made
# before setup.sh restricted it (internal #128).
[ -f .env ] && chmod 600 .env

# A first install only: once OptiGate's containers exist, they're what holds
# these ports.
if [ -z "$(docker ps -aq --filter 'name=^optigate-' 2>/dev/null || true)" ]; then
  busy="$(busy_ports)"
  if [ -n "$busy" ]; then
    echo
    echo "WARNING: something on this machine already listens on ports OptiGate needs:"
    echo "  $busy"
    echo "The service named after each port can't start until that port is free"
    echo "(sudo ss -ltnup shows what holds it). For the DNS port, DNS_PORT in .env"
    echo "chooses another."
  fi
fi

# A host step that fails is reported and counted, and the rest of the run
# still happens: a machine without systemd (WSL, a container), a missing
# sysusers, a sysctl key whose module isn't loaded. Each step chains its
# commands with &&, since set -e is off inside a function an if runs.
host_failed=0
host_step() {  # host_step "what it installs" FUNCTION
  if "$2"; then
    return 0
  fi
  echo "  warn  couldn't install $1 -- see the messages above; the rest of setup carries on"
  host_failed=$((host_failed + 1))
  return 1
}
has_systemd() { [ -d "${OG_SYSTEMD_RUN_DIR:-/run/systemd/system}" ]; }

install_nic_tuning() {
  install -m 755 nic-tuning/optigate-nic-tuning.sh /usr/local/bin/optigate-nic-tuning.sh &&
    install -m 644 nic-tuning/optigate-nic-tuning.service /etc/systemd/system/optigate-nic-tuning.service &&
    systemctl daemon-reload &&
    systemctl enable optigate-nic-tuning.service &&
    systemctl restart optigate-nic-tuning.service
}

install_diagnostics() {
  # The unprivileged account both services run as (internal #34).
  install -D -m 644 diagnostic-poller/optigate-diag.sysusers.conf /etc/sysusers.d/optigate-diag.conf &&
    systemd-sysusers /etc/sysusers.d/optigate-diag.conf &&
    install -m 755 diagnostic-poller/optigate-diagnostic-poller.sh /usr/local/bin/optigate-diagnostic-poller.sh &&
    install -m 644 diagnostic-poller/optigate-diagnostic-poller.service /etc/systemd/system/optigate-diagnostic-poller.service &&
    systemctl daemon-reload &&
    systemctl enable optigate-diagnostic-poller.service &&
    systemctl restart optigate-diagnostic-poller.service &&
    installed_units="$installed_units optigate-diagnostic-poller" &&
    echo "Installed optigate-diagnostic-poller.service (starts at every boot, restarts if it dies)." &&
    install -m 755 diagnostic-poller/optigate-path-probe.sh /usr/local/bin/optigate-path-probe.sh &&
    install -m 644 diagnostic-poller/optigate-path-probe.service /etc/systemd/system/optigate-path-probe.service &&
    systemctl daemon-reload &&
    systemctl enable optigate-path-probe.service &&
    systemctl restart optigate-path-probe.service &&
    installed_units="$installed_units optigate-path-probe" &&
    echo "Installed optigate-path-probe.service (the box's own gateway/internet reachability, logged when it goes wrong)." &&
    install -m 755 diagnostic-poller/optigate-ipv6-watch.py /usr/local/bin/optigate-ipv6-watch.py &&
    install -m 644 diagnostic-poller/optigate-ipv6-watch.service /etc/systemd/system/optigate-ipv6-watch.service &&
    systemctl daemon-reload &&
    systemctl enable optigate-ipv6-watch.service &&
    systemctl restart optigate-ipv6-watch.service &&
    installed_units="$installed_units optigate-ipv6-watch" &&
    echo "Installed optigate-ipv6-watch.service (warns on the Health page if the network starts handing out IPv6, which OptiGate doesn't filter)."
}

install_sysctls() {
  local f dest failed=0
  # Load nf_conntrack before the sysctl files are applied at boot: its
  # net.netfilter.* keys don't exist until then (see the file's own comment).
  if install -m 644 conntrack-tuning/modules-load/optigate-nf_conntrack.conf /etc/modules-load.d/optigate-nf_conntrack.conf; then
    echo "Installed /etc/modules-load.d/optigate-nf_conntrack.conf (nf_conntrack loads early at every boot)."
  else
    failed=1
  fi
  modprobe nf_conntrack 2>/dev/null || true
  for f in conntrack-tuning/*.conf; do
    dest="/etc/sysctl.d/$(basename "$f")"
    if install -m 644 "$f" "$dest" && sysctl -p "$dest" >/dev/null; then
      echo "Installed $dest (re-applied at every boot)."
    else
      failed=1
    fi
  done
  return "$failed"
}

install_upgrade_service() {
  install -d -m 755 /usr/local/lib/optigate/upgrade /var/lib/optigate/upgrade &&
    install -m 644 upgrade/optigate_upgrade.py /usr/local/lib/optigate/upgrade/optigate_upgrade.py &&
    install -m 644 common/release_version.py /usr/local/lib/optigate/upgrade/release_version.py &&
    # The one host folder the dashboard (uid 13 in its image) may write to.
    # On Debian and Ubuntu uid 13 is also the host's own "proxy" account
    # (docs/server/host-services.md, Upgrade service).
    install -d -m 700 -o 13 -g 13 /var/lib/optigate/upgrade-request &&
    printf 'OPTIGATE_CHECKOUT=%s\n' "$PWD" > "${OG_UPGRADE_DEFAULTS:-/etc/default/optigate-upgrade}" &&
    install -m 644 upgrade/optigate-upgrade.service /etc/systemd/system/optigate-upgrade.service &&
    install -m 644 upgrade/optigate-upgrade.path /etc/systemd/system/optigate-upgrade.path &&
    systemctl daemon-reload &&
    # At boot, it finishes an upgrade the box was turned off in the middle of.
    systemctl enable optigate-upgrade.service &&
    # Only the watch: an upgrade runs this script from the service itself.
    systemctl enable optigate-upgrade.path &&
    systemctl restart optigate-upgrade.path
}

installed_units=""
if [ "$os" = "Linux" ]; then
  echo
  echo "Checking the host tools OptiGate's host services use..."
  missing="$(missing_host_packages)"
  if [ -z "$missing" ]; then
    echo "All present."
  elif [ "$is_root" = 1 ] && command -v apt-get >/dev/null 2>&1; then
    echo "Missing packages: $missing"
    echo "(Without them the NIC tuning skips part of its work and the diagnostic"
    echo "poller loses its conntrack/firewall counters.)"
    ask install_pkgs "Install them now with apt-get? [Y/n]: "
    case "${install_pkgs:-Y}" in
      n|N) echo "Skipped -- install later with: sudo apt-get install $missing" ;;
      *) if ! { apt-get update -qq && apt-get install -y $missing; }; then
           echo "apt-get failed -- install them later with: sudo apt-get install $missing"
         fi ;;
    esac
  else
    echo "Missing packages: $missing"
    echo "Install them with your package manager (Debian/Ubuntu: sudo apt-get install $missing)."
  fi

  echo
  echo "OptiGate's interception mode does real kernel packet forwarding for"
  echo "every intercepted device's traffic -- a real production box hit a"
  echo "sustained-upload bottleneck on a cheap single-queue NIC with all"
  echo "interrupts pinned to one CPU core (docs/server/host-services.md)."
  echo "Installing a small, reversible boot-time tuning step (RPS + interrupt"
  echo "coalescing) to reduce that risk on similar hardware..."
  if [ "$is_root" = 1 ] && ! has_systemd; then
    echo "Skipped -- this machine doesn't run systemd, so OptiGate's host services"
    echo "(this tuning, the diagnostics, the upgrade service) can't be installed."
  elif [ "$is_root" = 1 ]; then
    if host_step "the NIC tuning" install_nic_tuning; then
      installed_units="$installed_units optigate-nic-tuning"
      echo "Installed optigate-nic-tuning.service (re-applies at every boot)."
    fi
  else
    echo "Skipped -- needs root. To install it later:"
    echo "  sudo install -m 755 nic-tuning/optigate-nic-tuning.sh /usr/local/bin/optigate-nic-tuning.sh"
    echo "  sudo install -m 644 nic-tuning/optigate-nic-tuning.service /etc/systemd/system/optigate-nic-tuning.service"
    echo "  sudo systemctl daemon-reload && sudo systemctl enable --now optigate-nic-tuning.service"
  fi

  echo
  echo "Checking for power-profiles-daemon (on by default on Ubuntu desktop"
  echo "installs). It applies its own 'balanced' CPU profile after the tuning"
  echo "above, so after every reboot the Health page reports the CPU settings"
  echo "drifted. A box that only forwards traffic doesn't need it."
  ppd_state=$(power_profiles_state)
  if [ "$ppd_state" = absent ]; then
    echo "Not installed -- nothing to do."
  elif [ "$ppd_state" = masked ]; then
    echo "Already masked."
  elif [ "$is_root" = 1 ] && has_systemd; then
    ask mask_ppd "Mask it (stops it now and keeps it from starting again)? [Y/n]: "
    case "${mask_ppd:-Y}" in
      n|N) echo "Skipped -- mask it later with: sudo systemctl mask --now power-profiles-daemon.service" ;;
      *) if systemctl mask --now power-profiles-daemon.service; then
           # Put the performance policy back over what it had applied.
           systemctl restart optigate-nic-tuning.service || true
           echo "Masked power-profiles-daemon."
         else
           echo "Could not mask it -- try: sudo systemctl mask --now power-profiles-daemon.service"
         fi ;;
    esac
  else
    echo "Skipped -- needs root. To mask it later:"
    echo "  sudo systemctl mask --now power-profiles-daemon.service"
    echo "  sudo systemctl restart optigate-nic-tuning.service"
  fi

  echo
  echo "Installing the diagnostic poller: a small host service that logs NIC,"
  echo "softnet and conntrack counter changes to /var/log/optigate/ -- how"
  echo "every intermittent drop/stall so far was actually diagnosed. The"
  echo "dashboard's Health page shows whether it's running."
  if [ "$is_root" = 1 ] && has_systemd; then
    host_step "the diagnostic services" install_diagnostics || true
  elif [ "$is_root" = 1 ]; then
    echo "Skipped -- no systemd on this machine."
  else
    echo "Skipped -- needs root. To install it later:"
    echo "  sudo install -D -m 644 diagnostic-poller/optigate-diag.sysusers.conf /etc/sysusers.d/optigate-diag.conf"
    echo "  sudo systemd-sysusers /etc/sysusers.d/optigate-diag.conf"
    echo "  sudo install -m 755 diagnostic-poller/optigate-diagnostic-poller.sh /usr/local/bin/optigate-diagnostic-poller.sh"
    echo "  sudo install -m 644 diagnostic-poller/optigate-diagnostic-poller.service /etc/systemd/system/optigate-diagnostic-poller.service"
    echo "  sudo systemctl daemon-reload && sudo systemctl enable --now optigate-diagnostic-poller.service"
    echo "  sudo install -m 755 diagnostic-poller/optigate-path-probe.sh /usr/local/bin/optigate-path-probe.sh"
    echo "  sudo install -m 644 diagnostic-poller/optigate-path-probe.service /etc/systemd/system/optigate-path-probe.service"
    echo "  sudo systemctl daemon-reload && sudo systemctl enable --now optigate-path-probe.service"
    echo "  sudo install -m 755 diagnostic-poller/optigate-ipv6-watch.py /usr/local/bin/optigate-ipv6-watch.py"
    echo "  sudo install -m 644 diagnostic-poller/optigate-ipv6-watch.service /etc/systemd/system/optigate-ipv6-watch.service"
    echo "  sudo systemctl daemon-reload && sudo systemctl enable --now optigate-ipv6-watch.service"
  fi

  echo
  echo "OptiGate's interception mode is a single-NIC ARP-spoofing relay, which"
  echo "the kernel's default networking behavior doesn't expect -- a real"
  echo "production box hit intermittent mid-download/mid-game-session stalls"
  echo "(conntrack silently marking legitimate retransmitted packets 'invalid'"
  echo "and dropping them) and per-destination inconsistency (the box's own"
  echo "kernel sending clients ICMP redirects to bypass it, defeating the"
  echo "whole point of the relay) -- see docs/server/host-services.md."
  echo "Installing sysctl drop-ins for both fixes..."
  if [ "$is_root" = 1 ]; then
    host_step "the conntrack and redirect settings" install_sysctls || true
  else
    echo "Skipped -- needs root. To install it later:"
    echo "  sudo install -m 644 conntrack-tuning/modules-load/optigate-nf_conntrack.conf -t /etc/modules-load.d/"
    echo "  sudo install -m 644 conntrack-tuning/*.conf -t /etc/sysctl.d/"
    echo "  sudo sysctl --system"
  fi

  # The upgrade service (internal #749, the internal design notes). The dashboard
  # can only drop a request in one folder; this root service checks the
  # release's signature itself before installing it.
  echo
  echo "Installing the upgrade service, which lets the dashboard's Upgrade now"
  echo "install a newer OptiGate release, signed by OptiGate's release key..."
  unsafe="$(checkout_unsafe_paths)"
  if [ "$is_root" = 1 ] && [ -n "$unsafe" ]; then
    # The upgrade service would refuse this checkout, and another account
    # could change what root runs from it.
    echo "  warn  not installed: another account can change this checkout, and the"
    echo "        upgrade service runs as root:"
    printf '%s\n' "$unsafe" | sed 's/^/          /'
    echo "        Make it root's alone, then run this again:"
    echo "          sudo chown -R root:root '$PWD' && sudo chmod -R go-w '$PWD'"
    echo "        (or keep upgrading by hand: git pull, then sudo ./setup.sh)"
  elif [ "$is_root" = 1 ] && has_systemd; then
    if host_step "the upgrade service" install_upgrade_service; then
      installed_units="$installed_units optigate-upgrade.path"
      echo "Installed optigate-upgrade.path (starts the upgrade service when the dashboard asks)."
    fi
  elif [ "$is_root" = 1 ]; then
    echo "Skipped -- no systemd on this machine."
  else
    echo "Skipped -- needs root. Run sudo ./setup.sh to install it."
  fi

  # The host firewall (internal #136). A firewall that drops incoming connections
  # blocks the ports interception redirects devices to, and the dashboard,
  # with nothing in OptiGate's own logs to say why. Rules are only ever
  # added after asking, and only from the LAN CIDR(s) in .env.
  echo
  echo "Checking the host firewall..."
  tcp_ports="$(lan_ports | sed -n 's/^tcp //p')"
  udp_ports="$(lan_ports | sed -n 's/^udp //p')"
  lan_cidrs="$(env_value LOCAL_NETWORK)"
  tunnel_udp="$(tunnel_port)"
  ufw_active=0
  if command -v ufw >/dev/null 2>&1; then
    if [ "$is_root" = 1 ]; then
      ufw status 2>/dev/null | grep -q "^Status: active" && ufw_active=1
    # Without root, UFW's own config says whether it's enabled (the ufw
    # service runs on Ubuntu even when the firewall is disabled).
    elif grep -qs '^ENABLED=yes' "${OG_UFW_CONF:-/etc/ufw/ufw.conf}"; then
      ufw_active=2
    fi
  fi
  firewalld_active=0
  if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
    firewalld_active=1
  fi
  echo "Other devices on the LAN need to reach this machine on TCP $tcp_ports and UDP $udp_ports"
  echo "(the dashboard, the block page, and -- once interception runs -- the ports it redirects to)."
  echo "Phones away from home (if you use it) need UDP $tunnel_udp from anywhere, and their"
  echo "tunnel ($TUNNEL_IFACE) needs the same ports as the LAN (docs/features/away-from-home.md)."
  if [ "$ufw_active" != 0 ]; then
    if [ -z "$lan_cidrs" ]; then
      echo "UFW is on, and LOCAL_NETWORK is empty, so no rule is suggested -- allow those"
      echo "ports from your LAN yourself, e.g.: sudo ufw allow from <your LAN CIDR> to any port $tcp_ports proto tcp"
    else
      echo "UFW is on. These rules allow exactly those ports, from your LAN only:"
      for cidr in $lan_cidrs; do
        echo "  ufw allow from $cidr to any port $tcp_ports proto tcp comment 'OptiGate'"
        echo "  ufw allow from $cidr to any port $udp_ports proto udp comment 'OptiGate DNS'"
      done
      echo "  ufw allow $tunnel_udp/udp comment 'OptiGate away from home'"
      echo "  ufw allow in on $TUNNEL_IFACE to any port $tcp_ports proto tcp comment 'OptiGate away from home'"
      echo "  ufw allow in on $TUNNEL_IFACE to any port $udp_ports proto udp comment 'OptiGate away from home'"
      echo "  ufw route allow in on $TUNNEL_IFACE comment 'OptiGate away from home'"
      if [ "$ufw_active" = 1 ]; then
        ask add_ufw "Add them now? (UFW skips rules it already has) [y/N]: "
        case "${add_ufw:-N}" in
          y|Y)
            for cidr in $lan_cidrs; do
              ufw allow from "$cidr" to any port "$tcp_ports" proto tcp comment 'OptiGate'
              ufw allow from "$cidr" to any port "$udp_ports" proto udp comment 'OptiGate DNS'
            done
            ask add_away "Also add the four away-from-home rules (only if you use it)? [y/N]: "
            case "${add_away:-N}" in
              y|Y)
                ufw allow "$tunnel_udp/udp" comment 'OptiGate away from home'
                ufw allow in on "$TUNNEL_IFACE" to any port "$tcp_ports" proto tcp comment 'OptiGate away from home'
                ufw allow in on "$TUNNEL_IFACE" to any port "$udp_ports" proto udp comment 'OptiGate away from home'
                ufw route allow in on "$TUNNEL_IFACE" comment 'OptiGate away from home' ;;
            esac ;;
          *) echo "Not added. Run the lines above with sudo if devices can't reach this machine." ;;
        esac
      else
        echo "Run them with sudo."
      fi
    fi
  elif [ "$firewalld_active" = 1 ]; then
    echo "firewalld is running. Allow those ports from your LAN, e.g. (a rich rule per CIDR):"
    for cidr in ${lan_cidrs:-<your-LAN-CIDR>}; do
      for p in ${tcp_ports//,/ }; do
        echo "  sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=$cidr port port=$p protocol=tcp accept'"
      done
      for p in ${udp_ports//,/ }; do
        echo "  sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=$cidr port port=$p protocol=udp accept'"
      done
    done
    echo "  For away from home, if you use it:"
    echo "  sudo firewall-cmd --permanent --add-port=$tunnel_udp/udp"
    echo "  sudo firewall-cmd --permanent --zone=trusted --add-interface=$TUNNEL_IFACE"
    echo "  sudo firewall-cmd --reload"
  else
    echo "No active UFW or firewalld found -- nothing to change. If you run another"
    echo "firewall, allow the ports above from your LAN."
  fi
else
  echo
  echo "This isn't Linux ($os), so the host pieces were skipped: the NIC tuning,"
  echo "the diagnostic poller, path probe and IPv6 watch, the conntrack settings,"
  echo "and the host firewall check. OptiGate's supported target is a Linux host:"
  echo "its services use host networking, and the interception layer can't run"
  echo "here. The dashboard and filtering containers still start, for trying it out."
fi

# The interception layer is never started here, but when it already runs,
# or ran when an earlier run was cut short, it's rebuilt with the rest: its
# images copy common/*.py too, and a controller left on the old code
# disagrees with the new dashboard and proxy (stored secrets, settings,
# schema).
interception="$(interception_state)"
profile=""
echo
if [ "$interception" != running ] && [ "$(unfinished_start interception)" = running ]; then
  interception=running
  echo "The last run stopped before everything had started again, and the"
  echo "interception layer ran before it: this run starts it again."
fi
echo "Building and starting containers (this can take a minute the first time)..."
if [ "$interception" = running ]; then
  profile="--profile interception"
  echo "The interception layer is running, so it's rebuilt and restarted too"
  echo "(devices' traffic pauses for a few seconds)."
fi
read_compose_files
mapfile -t services < <(upgrade_services)
running_before="$(docker ps -q --filter 'name=^optigate-' 2>/dev/null || true)"
names_before="$(running_names || true)"
cut_short_before=""
if [ -f "$unfinished_file" ]; then cut_short_before=1; fi
remember_start
# Going back to the release before an upgrade (internal #749): the upgrade service
# puts the database copy back here, once the running state above is read and
# before the containers are recreated on the older images. The images are
# built first: putting the copy back stops the box, and a build takes long.
if [ -n "${OG_SETUP_BEFORE_UP:-}" ]; then
  # A run cut short may have left the box stopped, so neither step may end with it down.
  if ! docker compose "${compose_files[@]}" $profile build "${services[@]}" || ! bash -c "$OG_SETUP_BEFORE_UP"; then
    start_what_there_is
    exit 1
  fi
  start_services
else
  start_services --build
fi
forget_start
# A stopped layer gets this version's images too, so it runs them when it's
# started again; it stays stopped. A failed build is reported, not fatal:
# the box above is already up on the new version.
if [ "$interception" = stopped ]; then
  echo "The interception layer is stopped: building its images too, so it runs"
  echo "this version when it's started again (it stays stopped)..."
  if ! docker compose "${compose_files[@]}" --profile interception build controller arp-worker nftables-manager technitium-builder; then
    echo "  warn  couldn't build the interception layer's images; build them before starting it:"
    echo "        cd $PWD && sudo docker compose --profile interception build"
  fi
fi
if [ "$(layer_state optigate-tunnel-manager)" = stopped ]; then
  echo "Away from home's tunnel is stopped: building its image too (it stays stopped)..."
  if ! docker compose "${compose_files[@]}" --profile away build tunnel-manager; then
    echo "  warn  couldn't build the tunnel's image; build it before starting it again"
  fi
fi

# A box upgraded from 1.0.x still has its AdGuard Home container (internal #729).
# Nothing in this version starts, reads or answers through it: Compose only
# warns about it as an orphan, and it keeps holding its ports. It goes now,
# after the containers above, so devices are already on the new DNS server.
# Its two volumes stay: AdGuardHome.yaml on them is how an admin looks up
# what they had set in AdGuard's own screens (docs/server/deployment.md,
# "Moving from AdGuard").
if [ -n "$(docker ps -aq --filter 'name=^optigate-adguard$' 2>/dev/null || true)" ]; then
  echo
  echo "Removing the AdGuard Home container left from OptiGate 1.0 (its volumes are kept)..."
  if docker rm -f optigate-adguard >/dev/null 2>&1; then
    echo "  ok    AdGuard Home's container removed; DNS is now OptiGate's own server"
  else
    echo "  warn  couldn't remove it -- run: sudo docker rm -f optigate-adguard"
  fi
fi

# The release this checkout is on, and its release key list, for the
# dashboard's update notice and the next upgrade (internal #749). Recorded once the
# containers run this version, before the slow steps below.
upgrade_program=/usr/local/lib/optigate/upgrade/optigate_upgrade.py
if [ "$is_root" = 1 ] && [ -f "$upgrade_program" ]; then
  if ! python3 -E -s -B "$upgrade_program" record-installed --checkout "$PWD" >/dev/null; then
    echo "  warn  couldn't record the installed version (the update notice won't know it)"
  fi
fi

host_ip=""
if command -v ip >/dev/null 2>&1; then
  host_ip="$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' || true)"
fi
if [ -z "$host_ip" ] && command -v hostname >/dev/null 2>&1; then
  host_ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
fi
host_ip="${host_ip:-<this-machine-ip>}"

# ---------------------------------------------------------------------------
# Check the end state instead of assuming it (internal #136): every default
# container running (and still running a few seconds later, so a crash loop
# isn't counted as up), every host service this run installed active, and
# the dashboard answering.
# ---------------------------------------------------------------------------
echo
echo "Checking that everything came up..."
problems=$host_failed
[ "$host_failed" = 0 ] || echo "  FAIL  $host_failed host step(s) didn't install (warn lines above)"
timeout_s="${OG_SETUP_VERIFY_TIMEOUT:-120}"
# Its own name: `services` is the array the restart below names again, and
# assigning a string to it replaced its first element with every name at once.
expected_services="${services[*]}"

containers_down() {
  local s state down=""
  for s in $expected_services; do
    state="$(docker compose "${compose_files[@]}" $profile ps -a --format '{{.State}}' "$s" 2>/dev/null | head -n1 || true)"
    [ "$state" = "running" ] || down="$down $s(${state:-not created})"
  done
  printf '%s' "${down# }"
}

deadline=$((SECONDS + timeout_s))
down="$(containers_down)"
while [ -n "$down" ] && [ "$SECONDS" -lt "$deadline" ]; do
  sleep 3
  down="$(containers_down)"
done
if [ -z "$down" ]; then
  sleep "${OG_SETUP_SETTLE_SECONDS:-5}"
  down="$(containers_down)"
fi
if [ -z "$down" ]; then
  echo "  ok    containers running: $(echo $expected_services)"
else
  echo "  FAIL  not running: $down"
  echo "        see: docker compose logs <service>"
  problems=$((problems + 1))
fi

for unit in $installed_units; do
  # A name without a type is a .service; optigate-upgrade.path keeps its own.
  case "$unit" in
    *.*) label="$unit" ;;
    *) label="$unit.service" ;;
  esac
  if systemctl is-active --quiet "$unit"; then
    echo "  ok    $label active"
  else
    echo "  FAIL  $label is not active -- see: systemctl status $unit"
    problems=$((problems + 1))
  fi
done

dash_bind_now="$(env_value DASHBOARD_BIND)"
case "${dash_bind_now:-127.0.0.1}" in
  0.0.0.0|127.*|localhost|"") dash_check_host="127.0.0.1" ;;
  *) dash_check_host="$dash_bind_now" ;;
esac
if command -v curl >/dev/null 2>&1; then
  code=""
  while [ "$SECONDS" -lt "$deadline" ] || [ -z "$code" ]; do
    code="$(curl -sk -o /dev/null -m 5 -w '%{http_code}' "https://$dash_check_host:8787/" 2>/dev/null || true)"
    case "$code" in 2??|3??|401) break ;; esac
    [ "$SECONDS" -lt "$deadline" ] || break
    sleep 3
  done
  case "$code" in
    2??|3??|401) echo "  ok    dashboard answers at https://$dash_check_host:8787/ (HTTP $code)" ;;
    *) echo "  FAIL  dashboard didn't answer at https://$dash_check_host:8787/ (${code:-no response})"
       echo "        see: docker compose logs dashboard dashboard-tls"
       problems=$((problems + 1)) ;;
  esac
else
  echo "  skip  dashboard check (curl isn't installed)"
fi

apply_checker

# ---------------------------------------------------------------------------
# Safety scanning's models (internal #730). The box serves the phones the set
# safety-models/shipped.json names, from its models volume; a new box has
# none. When the volume's shipped.json isn't this checkout's, the box's
# files are downloaded from their release (each refused unless its SHA-256
# matches) and installed (safety-models/README.md). A warning, not a failed
# check: everything else works without them, and the phones scan with the
# models inside the app until they come. OG_SKIP_SAFETY_MODELS=1 skips it.
# ---------------------------------------------------------------------------
safety_models_current() {
  local installed
  installed="$(docker compose exec -T dashboard cat /models/shipped.json 2>/dev/null || true)"
  [ -n "$installed" ] && [ "$installed" = "$(cat safety-models/shipped.json)" ]
}

dashboard_running() { [ "$(docker compose "${compose_files[@]}" ps -a --format '{{.State}}' dashboard 2>/dev/null | head -n1)" = running ]; }
models_timeout="${OG_SETUP_MODELS_TIMEOUT:-30m}"

if dashboard_running && [ -f safety-models/shipped.json ] && [ "${OG_SKIP_SAFETY_MODELS:-}" != 1 ]; then
  echo
  models_release="$(sed -n 's/.*"release": *"\([^"]*\)".*/\1/p' safety-models/shipped.json | head -n1)"
  if safety_models_current; then
    echo "  ok    safety scanning models: $models_release installed"
  else
    echo "Installing safety scanning's box models ($models_release, about 170 MB)..."
    models_tmp="$(mktemp -d)"
    bounded=()
    command -v timeout >/dev/null 2>&1 && bounded=(timeout "$models_timeout")
    if "${bounded[@]}" python3 -I safety-models/fetch.py --where box --out "$models_tmp" \
        && python3 -I safety-models/install_box.py --from "$models_tmp" >/dev/null; then
      echo "  ok    safety scanning models: $models_release installed"
    else
      echo "  warn  couldn't install safety scanning's box models; the phones scan without"
      echo "        them until they are. Run ./setup.sh again later, or see"
      echo "        safety-models/README.md (step 6) to install them by hand."
    fi
    rm -rf "$models_tmp"
  fi
fi

# ---------------------------------------------------------------------------
# First-run passwords (internal #176). DASHBOARD_PASSWORD is read exactly once:
# the dashboard stores a hash of it in its database. After that a copy in
# .env (and in the container's environment, which `docker inspect` shows) is
# only a risk, so it is removed -- but only once the dashboard confirms it
# has it. ADGUARD_PASSWORD, left by an older install, is read by nothing
# since AdGuard was removed and no container is given it, so it is removed
# without a restart.
# ---------------------------------------------------------------------------
first_run_stored() {
  # Prints "admin" once the admin login is stored, and "matches" when it is
  # the password in its environment (a redone .env's new one is not used).
  docker compose "${compose_files[@]}" exec -T dashboard python3 -c '
import os, auth, db
stored = db.get_setting(db.get_conn(), "admin_password_hash", "")
if stored:
    print("admin")
    if auth.verify_password(os.environ.get("DASHBOARD_PASSWORD", ""), stored):
        print("matches")
' 2>/dev/null || true
}

# Gated on the dashboard alone: a check that failed elsewhere is no reason
# to leave a plaintext password on disk.
if dashboard_running && [ -n "$(env_value DASHBOARD_PASSWORD)$(env_value ADGUARD_PASSWORD)" ]; then
  echo
  echo "Removing the first-run passwords from .env..."
  if [ -n "$(env_value ADGUARD_PASSWORD)" ]; then
    env_blank ADGUARD_PASSWORD
    echo "  ok    removed from .env: ADGUARD_PASSWORD (nothing reads it since AdGuard was removed)"
  fi
  removed=""
  if [ -n "$(env_value DASHBOARD_PASSWORD)" ]; then
    stored="$(first_run_stored)"
    case "$stored" in
      *matches*) ;;
      *admin*)
        echo "  note  the dashboard already has an admin password, and it isn't the one"
        echo "        in .env: that one is never used. Log in with the existing password, or"
        echo "        reset it (docs/security/stored-secrets.md, \"A lost admin password\")." ;;
    esac
    case "$stored" in
      *admin*)
        if [ "$password_untold" = 1 ]; then
          echo "  kept  DASHBOARD_PASSWORD: it was generated without a terminal to show it on;"
          echo "        read it from .env, log in, then run ./setup.sh again to remove it."
        else
          env_blank DASHBOARD_PASSWORD; removed="$removed DASHBOARD_PASSWORD"
        fi ;;
      *) echo "  kept  DASHBOARD_PASSWORD: the dashboard hasn't confirmed its admin login yet." ;;
    esac
  fi
  if [ -n "$removed" ]; then
    echo "  ok    removed from .env:$removed"
    echo "        The dashboard keeps only a hash of the admin password. Restarting the"
    echo "        containers that still held a copy..."
    docker compose "${compose_files[@]}" up -d "${services[@]}"
    down="$(containers_down)"
    deadline=$((SECONDS + timeout_s))
    while [ -n "$down" ] && [ "$SECONDS" -lt "$deadline" ]; do
      sleep 3
      down="$(containers_down)"
    done
    if [ -n "$down" ]; then
      echo "  FAIL  not running after the restart: $down"
      problems=$((problems + 1))
    fi
  elif [ -n "$(env_value DASHBOARD_PASSWORD)" ] && [ "$password_untold" = 0 ]; then
    echo "        Run ./setup.sh again in a minute to finish this."
  fi
fi

echo
if [ "$problems" = 0 ]; then
  echo "=== Done -- all checks passed ==="
else
  echo "=== Setup finished, but $problems check(s) failed (above) ==="
fi
echo
echo "1. Open https://${host_ip}:8787/ (or https://127.0.0.1:8787/ if you kept"
echo "   the dashboard local-only) and log in with your admin credentials."
echo "   The certificate is signed by OptiGate's own CA: expect a browser"
echo "   warning until you install that CA (http://${host_ip}/ca-cert, from"
echo "   any device on the LAN)."
echo "2. Add each child, under Children."
echo "3. For rules about single pages and shows (e.g. Crunchyroll): under"
echo "   Devices, open the child's device, turn on \"Single pages and shows\","
echo "   then install the CA certificate on that one device"
echo "   (http://${host_ip}/ca-cert) -- no proxy address, port, or password"
echo "   to configure anywhere."
echo "4. Approve shows and sites for a child ahead of time, or just let them"
echo "   try and approve from Activity as blocks show up."
echo "5. When you're ready, start the interception layer. It changes how the"
echo "   LAN's traffic is routed, so it's never started automatically:"
echo "     cd $PWD && sudo docker compose --profile interception up -d"
echo "   To stop it again (leaving the rest running):"
echo "     cd $PWD && sudo docker compose stop controller arp-worker nftables-manager technitium-builder"
unset_keys=""
for key in ARP_WORKER_IFACE GATEWAY_IP GATEWAY_MAC; do
  [ -n "$(env_value "$key")" ] || unset_keys="$unset_keys $key"
done
if [ -n "$unset_keys" ]; then
  echo "   It needs these .env settings first, which are still blank:$unset_keys"
fi
# The relay is the kernel forwarding devices' packets. Docker turns
# forwarding on when it starts, unless its "ip-forward" setting is false;
# nothing else in OptiGate sets it, so say so before interception is tried.
ip_forward_path="${OG_IP_FORWARD_PATH:-/proc/sys/net/ipv4/ip_forward}"
if [ "$os" = "Linux" ] && [ "$(cat "$ip_forward_path" 2>/dev/null || true)" = 0 ]; then
  echo "   It also needs IP forwarding, which is off on this machine"
  echo "   (net.ipv4.ip_forward=0). Docker normally turns it on: check that"
  echo "   \"ip-forward\" isn't false in /etc/docker/daemon.json."
fi
if [ "$os" = "Linux" ]; then
  echo "6. Set this machine to power on by itself when power returns after a"
  echo "   cut (a firmware setting, usually \"Restore on AC Power Loss\" or"
  echo "   \"State After G3\"): see \"Power after an outage\" in"
  echo "   docs/server/deployment.md."
fi
echo
echo "Full instructions: see README.md"
[ "$problems" = 0 ]
