#!/usr/bin/env bash
# One-command setup: writes .env if needed, installs the host pieces (Linux),
# builds and starts the containers, then checks that everything came up.
set -euo pipefail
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

# A value from .env, with the single or double quotes setup.sh writes removed.
env_value() {  # env_value KEY
  [ -f .env ] || return 0
  sed -n "s/^$1=//p" .env | tail -n1 | sed "s/^'\(.*\)'\$/\1/; s/^\"\(.*\)\"\$/\1/"
}

# Sets KEY in .env if it's missing or blank; never changes a value that's set.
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
    printf "%s='%s'\n" "$key" "$value" >> .env
  fi
}

# The ports other LAN devices must be able to reach on this machine:
#   80    block page for DNS-blocked sites (dashboard's block_page_server)
#   443   https://optigate.home, the kids' pages (kids-tls)
#   3129Squid, HTTP of bump-enabled devices (interception redirect)
#   3130  sni-router, HTTPS of bump-enabled devices (interception redirect)
#   3131  captive portal for devices not yet signed in (interception redirect)
#   ADGUARD_DNS_PORT (tcp+udp)  AdGuard, every device's DNS (interception redirect)
#   8787  the dashboard, only when DASHBOARD_BIND isn't loopback
# Prints two lines: "tcp <comma list>" and "udp <comma list>".
lan_ports() {
  local dns bind tcp
  dns="$(env_value ADGUARD_DNS_PORT)"; dns="${dns:-5354}"
  bind="$(env_value DASHBOARD_BIND)"; bind="${bind:-127.0.0.1}"
  tcp="80,443,3129,3130,3131,$dns"
  case "$bind" in
    127.*|localhost) ;;
    *) tcp="$tcp,8787" ;;
  esac
  echo "tcp $tcp"
  echo "udp $dns"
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

os="$(uname -s 2>/dev/null || echo unknown)"
is_root=0
[ "$(id -u)" = "0" ] && is_root=1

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
  echo "(Delete .env first if you want to redo the questions below.)"
else
  echo "A few questions, then this will build and start everything."
  echo
  echo "LAN CIDR: the network your kids' devices connect from. This is a"
  echo "belt-and-suspenders check on top of each device's own assignment."
  echo "It only works with host networking (Linux); under Docker Desktop the"
  echo "proxy can't see real client IPs, so enter 'none' to disable it there."
  ask local_network "LAN CIDR devices will connect from [${guess:-192.168.1.0/24}]: "
  local_network="${local_network:-${guess:-192.168.1.0/24}}"
  case "$local_network" in
    none|NONE|off|disabled) local_network="" ;;
  esac

  ask household_tz "Household time zone, for schedules [${tz_guess:-UTC}]: "
  household_tz="${household_tz:-${tz_guess:-UTC}}"

  ask dash_user "Dashboard admin username [admin]: "
  dash_user="${dash_user:-admin}"

  dash_pass=""
  read -rsp "Dashboard admin password (leave blank to generate one): " dash_pass || dash_pass=""
  echo
  if [ -z "$dash_pass" ]; then
    dash_pass="$(random_secret 12)"
    echo "Generated password: $dash_pass"
    echo "(Save this now -- it isn't shown again, and it's removed from .env once"
    echo "the dashboard has started and stored its own hash of it.)"
  fi

  ask lan_dash "Allow the dashboard from other devices on your LAN (not just this machine)? [y/N]: "
  dash_bind="127.0.0.1"
  case "${lan_dash:-N}" in
    y|Y) dash_bind="0.0.0.0" ;;
  esac

  ask want_blocked "Show a friendly 'blocked' page for blocked sites (recommended)? [Y/n]: "
  dashboard_url=""
  case "${want_blocked:-Y}" in
    n|N) dashboard_url="" ;;
    *)
      ask dash_ip "  This machine's LAN IP, for the block-page link [${host_ip_guess:-<enter manually>}]: "
      dash_ip="${dash_ip:-${host_ip_guess:-}}"
      if [ -n "$dash_ip" ]; then
        dashboard_url="http://${dash_ip}:8787"
      fi
      ;;
  esac

  # The blocked page for decrypted (bump) sites and the certificate
  # download are served on ports 443 and 80 (internal #209), so a dashboard
  # limited to this machine costs a child's device nothing.

  # The interception layer (started separately, later) needs the LAN
  # interface and the router's address; arp-worker and controller refuse to
  # start without them (no safe default exists). Asked now, prefilled from
  # this machine's own routing table, so nobody has to edit .env by hand.
  echo
  echo "Interception settings -- only used once you start the interception layer"
  echo "(see the end of this script). Press Enter to accept what was detected."
  ask arp_iface "  LAN network interface [${iface_guess:-<enter manually>}]: "
  arp_iface="${arp_iface:-$iface_guess}"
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

  # Generated silently, not asked about: this is AdGuard Home's OWN admin
  # account (separate login surface from the dashboard above), not
  # something used day-to-day. Real bug found live 2026-09-07 (the internal development log,
  # "Soak test paused after ~15 minutes"): leaving this blank is
  # documented as "safe, a random one gets generated" -- true for
  # adguard/entrypoint.sh's own first-run bootstrap, but that generated
  # value only ever lands in the adguard container's own logs, never in
  # .env, so controller has no way to know it once the interception
  # profile starts (its argparse just refuses to start:
  # "--adguard-url requires --adguard-username and --adguard-password").
  # Generating it here instead, before any container ever exists, means
  # every service reads the exact same value from .env from the very
  # first `docker compose up` -- no propagation gap, nothing to grep out
  # of a log and paste back in by hand later.
  adguard_pass="$(random_secret 15)"

  # Values are single-quoted: Docker Compose takes a single-quoted .env
  # value literally, so a typed password containing `$` or ` #` isn't
  # expanded or cut short (internal #128). A single quote itself can't be
  # represented that way, so it's refused.
  case "${dash_user}${dash_pass}${household_tz}${arp_iface}" in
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
ADGUARD_USERNAME='admin'
ADGUARD_PASSWORD='${adguard_pass}'
ARP_WORKER_IFACE='${arp_iface}'
GATEWAY_IP='${gateway_ip}'
GATEWAY_MAC='${gateway_mac}'
EOF
  )
  echo
  echo "Wrote .env"
fi

# Runs regardless of whether .env was just created above or already
# existed -- covers an existing install made before this check existed
# (like the real production box that surfaced this bug), not just a
# brand new one. Idempotent: only ever fills in a value that's
# currently blank, never touches one you've since set or changed
# (including from the dashboard's own Settings page -- this only ever
# looks at .env, never the database).
# Not once the first-run passwords have been removed again (internal #176, at the
# end of this script): AdGuard is configured by then and never reads it.
if grep -qE '^ADGUARD_PASSWORD=' .env && [ -z "$(env_value ADGUARD_PASSWORD)" ] \
    && [ -z "$(env_value FIRST_RUN_PASSWORDS_REMOVED)" ]; then
  env_fill ADGUARD_PASSWORD "$(random_secret 15)" || true
  if ! grep -qE '^ADGUARD_USERNAME=' .env; then
    echo "ADGUARD_USERNAME='admin'" >> .env
  fi
  echo "Generated a random ADGUARD_PASSWORD in .env (was blank) -- fixes a real"
  echo "bug where controller couldn't authenticate to AdGuard once the"
  echo "interception profile starts. See the internal development log's 2026-09-07 entry."
fi

# An install made before setup.sh asked for these (internal #136): fill in what
# can be detected, never overwriting a value that's already set.
filled=""
for pair in "ARP_WORKER_IFACE:$iface_guess" "GATEWAY_IP:$gateway_ip_guess" \
            "GATEWAY_MAC:$gateway_mac_guess" "HOUSEHOLD_TIME_ZONE:$tz_guess"; do
  key=${pair%%:*}; value=${pair#*:}
  case "$key:$value" in
    GATEWAY_MAC:*) valid_mac "$value" || value="" ;;
    GATEWAY_IP:*) valid_ipv4 "$value" || value="" ;;
    *"'"*) value="" ;;
  esac
  if env_fill "$key" "$value"; then filled="$filled $key=$value"; fi
done
if [ -n "$filled" ]; then
  echo "Filled in missing .env settings from this machine:$filled"
  echo "(Check them; edit .env if any is wrong.)"
fi

# .env holds plaintext passwords: owner-only, including on an install made
# before setup.sh restricted it (internal #128).
[ -f .env ] && chmod 600 .env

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
  echo "interrupts pinned to one CPU core (see the internal development log, \"Item 3"
  echo "revisited\"). Installing a small, reversible boot-time tuning step"
  echo "(RPS + interrupt coalescing) to reduce that risk on similar hardware..."
  if [ "$is_root" = 1 ]; then
    install -m 755 nic-tuning/optigate-nic-tuning.sh /usr/local/bin/optigate-nic-tuning.sh
    install -m 644 nic-tuning/optigate-nic-tuning.service /etc/systemd/system/optigate-nic-tuning.service
    systemctl daemon-reload
    systemctl enable --now optigate-nic-tuning.service
    installed_units="$installed_units optigate-nic-tuning"
    echo "Installed optigate-nic-tuning.service (re-applies at every boot)."
  else
    echo "Skipped -- needs root. To install it later:"
    echo "  sudo install -m 755 nic-tuning/optigate-nic-tuning.sh /usr/local/bin/optigate-nic-tuning.sh"
    echo "  sudo install -m 644 nic-tuning/optigate-nic-tuning.service /etc/systemd/system/optigate-nic-tuning.service"
    echo "  sudo systemctl daemon-reload && sudo systemctl enable --now optigate-nic-tuning.service"
  fi

  echo
  echo "Installing the diagnostic poller: a small host service that logs NIC,"
  echo "softnet and conntrack counter changes to /var/log/optigate/ -- how"
  echo "every intermittent drop/stall so far was actually diagnosed. The"
  echo "dashboard's Health page shows whether it's running."
  if [ "$is_root" = 1 ]; then
    # The unprivileged account both services run as (internal #34).
    install -D -m 644 diagnostic-poller/optigate-diag.sysusers.conf /etc/sysusers.d/optigate-diag.conf
    systemd-sysusers /etc/sysusers.d/optigate-diag.conf
    install -m 755 diagnostic-poller/optigate-diagnostic-poller.sh /usr/local/bin/optigate-diagnostic-poller.sh
    install -m 644 diagnostic-poller/optigate-diagnostic-poller.service /etc/systemd/system/optigate-diagnostic-poller.service
    systemctl daemon-reload
    systemctl enable --now optigate-diagnostic-poller.service
    installed_units="$installed_units optigate-diagnostic-poller"
    echo "Installed optigate-diagnostic-poller.service (starts at every boot, restarts if it dies)."
    install -m 755 diagnostic-poller/optigate-path-probe.sh /usr/local/bin/optigate-path-probe.sh
    install -m 644 diagnostic-poller/optigate-path-probe.service /etc/systemd/system/optigate-path-probe.service
    systemctl daemon-reload
    systemctl enable --now optigate-path-probe.service
    installed_units="$installed_units optigate-path-probe"
    echo "Installed optigate-path-probe.service (the box's own gateway/internet reachability, logged when it goes wrong)."
    install -m 755 diagnostic-poller/optigate-ipv6-watch.py /usr/local/bin/optigate-ipv6-watch.py
    install -m 644 diagnostic-poller/optigate-ipv6-watch.service /etc/systemd/system/optigate-ipv6-watch.service
    systemctl daemon-reload
    systemctl enable --now optigate-ipv6-watch.service
    installed_units="$installed_units optigate-ipv6-watch"
    echo "Installed optigate-ipv6-watch.service (warns on the Health page if the network starts handing out IPv6, which OptiGate doesn't filter)."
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
  echo "whole point of the relay) -- see the internal development log's 2026-09-19 entries."
  echo "Installing sysctl drop-ins for both fixes..."
  if [ "$is_root" = 1 ]; then
    # Load nf_conntrack before the sysctl files are applied at boot: its
    # net.netfilter.* keys don't exist until then (see the file's own comment).
    install -m 644 conntrack-tuning/modules-load/optigate-nf_conntrack.conf /etc/modules-load.d/optigate-nf_conntrack.conf
    modprobe nf_conntrack 2>/dev/null || true
    echo "Installed /etc/modules-load.d/optigate-nf_conntrack.conf (nf_conntrack loads early at every boot)."
    for f in conntrack-tuning/*.conf; do
      dest="/etc/sysctl.d/$(basename "$f")"
      install -m 644 "$f" "$dest"
      sysctl -p "$dest" >/dev/null
      echo "Installed $dest (re-applied at every boot)."
    done
  else
    echo "Skipped -- needs root. To install it later:"
    echo "  sudo install -m 644 conntrack-tuning/modules-load/optigate-nf_conntrack.conf -t /etc/modules-load.d/"
    echo "  sudo install -m 644 conntrack-tuning/*.conf -t /etc/sysctl.d/"
    echo "  sudo sysctl --system"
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
      if [ "$ufw_active" = 1 ]; then
        ask add_ufw "Add them now? (UFW skips rules it already has) [y/N]: "
        case "${add_ufw:-N}" in
          y|Y)
            for cidr in $lan_cidrs; do
              ufw allow from "$cidr" to any port "$tcp_ports" proto tcp comment 'OptiGate'
              ufw allow from "$cidr" to any port "$udp_ports" proto udp comment 'OptiGate DNS'
            done ;;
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
      echo "  sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=$cidr port port=$udp_ports protocol=udp accept'"
    done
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

echo
echo "Building and starting containers (this can take a minute the first time)..."
docker compose up -d --build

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
problems=0
timeout_s="${OG_SETUP_VERIFY_TIMEOUT:-120}"
services="$(docker compose config --services 2>/dev/null || true)"

containers_down() {
  local s state down=""
  for s in $services; do
    state="$(docker compose ps -a --format '{{.State}}' "$s" 2>/dev/null | head -n1 || true)"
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
  echo "  ok    containers running: $(echo $services)"
else
  echo "  FAIL  not running: $down"
  echo "        see: docker compose logs <service>"
  problems=$((problems + 1))
fi

for unit in $installed_units; do
  if systemctl is-active --quiet "$unit"; then
    echo "  ok    $unit.service active"
  else
    echo "  FAIL  $unit.service is not active -- see: systemctl status $unit"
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

# ---------------------------------------------------------------------------
# First-run passwords (internal #176). DASHBOARD_PASSWORD and ADGUARD_PASSWORD are
# read exactly once: the dashboard stores a hash of the first and an
# encrypted copy of the second in its database, and AdGuard writes its own
# configuration. After that a copy in .env (and in the containers'
# environments, which `docker inspect` shows) is only a risk, so it is
# removed -- but only once the dashboard confirms it has what it needs.
# ---------------------------------------------------------------------------
first_run_stored() {
  # Prints "admin" and/or "adguard" for what is safely stored.
  docker compose exec -T dashboard python3 -c '
import os, db, stored_secrets
conn = db.get_conn()
if db.get_setting(conn, "admin_password_hash", ""):
    print("admin")
if stored_secrets.get_secret(conn, "adguard_password") and os.path.exists("/opt/adguardhome/conf/AdGuardHome.yaml"):
    print("adguard")
' 2>/dev/null || true
}

env_blank() {  # env_blank KEY
  local tmp
  tmp="$(mktemp)"
  sed "s|^$1=.*|$1=''|" .env > "$tmp"
  cat "$tmp" > .env
  rm -f "$tmp"
}

if [ "$problems" = 0 ] && [ -n "$(env_value DASHBOARD_PASSWORD)$(env_value ADGUARD_PASSWORD)" ]; then
  echo
  echo "Removing the first-run passwords from .env..."
  stored="$(first_run_stored)"
  removed=""
  if [ -n "$(env_value DASHBOARD_PASSWORD)" ]; then
    case "$stored" in
      *admin*) env_blank DASHBOARD_PASSWORD; removed="$removed DASHBOARD_PASSWORD" ;;
      *) echo "  kept  DASHBOARD_PASSWORD: the dashboard hasn't confirmed its admin login yet." ;;
    esac
  fi
  if [ -n "$(env_value ADGUARD_PASSWORD)" ]; then
    case "$stored" in
      *adguard*) env_blank ADGUARD_PASSWORD; removed="$removed ADGUARD_PASSWORD" ;;
      *) echo "  kept  ADGUARD_PASSWORD: AdGuard isn't configured yet, or the dashboard has no copy." ;;
    esac
  fi
  if [ -n "$removed" ]; then
    grep -qE '^FIRST_RUN_PASSWORDS_REMOVED=' .env || echo "FIRST_RUN_PASSWORDS_REMOVED='yes'" >> .env
    echo "  ok    removed from .env:$removed"
    echo "        The dashboard keeps only a hash of the admin password, and the AdGuard"
    echo "        password encrypted. Restarting the containers that still held a copy"
    echo "        (DNS pauses for a few seconds if AdGuard is one of them)..."
    docker compose up -d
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
  else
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
echo "   warning until you install that CA (http://${host_ip}:8787/ca-cert)."
echo "2. Create a user for each person, under Users."
echo "3. On each device that needs SSL-Bump refinement (e.g. Crunchyroll):"
echo "   under Devices, add its MAC address and assign it to that person,"
echo "   then just install the CA certificate on that one device (Users"
echo "   page has a download link) -- no proxy address, port, or password"
echo "   to configure anywhere."
echo "4. Approve shows/sites per user, or just let them try and approve from"
echo "   the Report page as blocks show up."
echo "5. When you're ready, start the interception layer. It changes how the"
echo "   LAN's traffic is routed, so it's never started automatically:"
echo "     docker compose --profile interception up -d"
echo "   To stop it again (leaving the rest running):"
echo "     docker compose stop controller arp-worker nftables-manager"
unset_keys=""
for key in ARP_WORKER_IFACE GATEWAY_IP GATEWAY_MAC; do
  [ -n "$(env_value "$key")" ] || unset_keys="$unset_keys $key"
done
if [ -n "$unset_keys" ]; then
  echo "   It needs these .env settings first, which are still blank:$unset_keys"
fi
echo
echo "Full instructions: see README.md"
[ "$problems" = 0 ]
