#!/usr/bin/env python3
"""Names and numbers shared by everything that works with Technitium and
OptiGate's DNS plugin (docs/server/technitium.md): the files on the
optigate_dns volume, the probe name, the box's own resolver, the ports
and where the API token is kept. No imports: common/ is copied into the
proxy, dashboard and controller images."""
from __future__ import annotations

FIRST_PORT = 1
LAST_PORT = 65535
PLAIN_DNS_PORT = 53
DNS_OVER_TLS_PORT = 853
DEFAULT_TECHNITIUM_DNS_PORT = 5356
MAX_NAME_LENGTH = 253

DEFAULT_DIR = "/config/dns"
POLICY_FILE = "policy.json"
STATUS_FILE = "status.json"
SETS_DIR = "sets"
EVENTS_DIR = "events"
# The DNS App's per-hour lookup counts (internal #145), read and deleted like the events.
COUNTS_DIR = "counts"
PENDING_EVENTS_FILE = "pending.jsonl"
PROBE_NAME = "optigate-probe.home.arpa"
# The OptiGate DNS App's explain query's zone (dashboard/services/dns_explain.py).
EXPLAIN_ZONE = "explain." + PROBE_NAME
# The match of a policy rule that covers every name (controller/dns_rules.py).
EVERY_NAME_MATCH_BODY = "(?i)^.*$"  # the root name ("") too
# The rule that answers every name for a quarantined device is told by it.
QUARANTINE_MATCH_BODY = EVERY_NAME_MATCH_BODY
BOX_RESOLVER = ("127.0.0.153", PLAIN_DNS_PORT)
DEFAULT_API_PORT = 5380
STATUS_MAX_AGE_SECONDS = 30
# How many characters of a policy version messages and logs show.
POLICY_VERSION_SHOWN = 12
# The API token technitium/entrypoint.sh makes (internal #192), on the
# optigate_technitium_auth volume, mounted read-only by its readers
# (common/technitium_client.py's default token_file).
DEFAULT_API_TOKEN_FILE = "/auth/api-token"
# The setting the controller writes after each policy write: the version in policy.json now.
# The policy is applied when the plugin's status.json reports the same version.
POLICY_VERSION_SETTING = "dns_policy_version"


def is_port(number: int) -> bool:
    return FIRST_PORT <= number <= LAST_PORT
