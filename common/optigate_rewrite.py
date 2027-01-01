#!/usr/bin/env python3
"""OptiGate's own hostname (`optigate.home` by default) and the address it
answers with.

The OptiGate DNS App answers the hostname from the policy: controller/
dns_policy.py puts it first in policy.json's local_names, with the address
parse_block_page_ip() takes from DASHBOARD_URL. So it resolves for every
device whose DNS goes through OptiGate, and not for a `bypass_login` or
ignored device, whose DNS nftables never redirects (phase3/nftables-manager
baselineRules): those ask their own resolver, which says NXDOMAIN. An
unmanaged device has nothing to self-diagnose on the troubleshooting page
anyway; its admin reaches the dashboard by IP. The Settings page hint says
so.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlparse


def parse_block_page_ip(dashboard_url: str | None) -> str | None:
    """Extracts a plain IPv4 host from a DASHBOARD_URL-shaped value
    (e.g. "http://192.168.1.50:8787" -> "192.168.1.50"): policy.json's
    block_page_ip and OptiGate's own hostname need a literal IP, not a
    hostname (a hostname would itself need DNS resolution, circular for an
    answer that stands in for one). Returns None for anything that isn't a
    plain IPv4 address (including a genuine hostname, or an unset/
    malformed URL) -- a device then gets the plain deny and the hostname
    doesn't resolve; not something worth failing loudly over."""
    if not dashboard_url:
        return None
    host = urlparse(dashboard_url).hostname
    if not host:
        return None
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return None
    return host
