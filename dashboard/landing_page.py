"""The OptiGate Troubleshooting Page at optigate.home (internal #153, internal #174):
who this device belongs to, how OptiGate treats it, a link to the Kids
Dashboard, and a way to the parents' dashboard.

Rendered on the server with no script, so it still works when the rest
is broken: it is the page a kid shows a parent. It names only the
requesting device and its own person. What it says about the device
comes from services/kid_home.py, as the Kids Dashboard's does.
"""
from __future__ import annotations

import html
import sqlite3
from dataclasses import dataclass
from string import Template

import db
from household_origins import HouseholdOrigins
from services import kid_home

_PAGE = Template("""\
<!doctype html><html lang='en'><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>$title</title>
<style>
:root{color-scheme:light dark;}
body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:30rem;margin:3rem auto;
padding:0 1.25rem;color:#1e293b;}
a{color:#1d4ed8;}
@media (prefers-color-scheme:dark){body{color:#e5eaf3;}a{color:#93c5fd;}}
h1{font-size:1.4rem;margin:0;}
h2{font-size:1rem;margin:1.75rem 0 .5rem;}
p.label{margin:.25rem 0 0;opacity:.75;}
p.page{margin:0 0 .75rem;font-size:.85rem;opacity:.75;}
.card{margin-top:1.5rem;padding:1rem 1.1rem;border:1px solid rgba(128,128,128,.35);border-radius:12px;}
.card p{margin:.4rem 0 0;font-size:.92rem;}
a.button{display:inline-block;margin-top:.75rem;padding:.6rem 1.1rem;border-radius:999px;
background:#1d4ed8;color:#fff;text-decoration:none;font-weight:600;}
table{width:100%;border-collapse:collapse;font-size:.92rem;}
th{text-align:left;padding:.5rem .4rem;opacity:.75;font-weight:600;white-space:nowrap;vertical-align:top;}
td{padding:.5rem .4rem;word-break:break-word;}
tr+tr th,tr+tr td{border-top:1px solid rgba(128,128,128,.25);}
ol{margin:.5rem 0 0;padding-left:1.25rem;font-size:.92rem;}
p.hint{font-size:.9rem;opacity:.8;margin-top:1.5rem;}
p.parents{font-size:.85rem;margin-top:2rem;text-align:center;}
</style></head><body>
<header>
<p class='page'>OptiGate Troubleshooting Page</p>
<h1>$heading</h1>
$label
</header>
$kids
<h2>This device</h2>
<table>
$rows
</table>
<p class='hint'>$trouble</p>
$certificate
<p class='parents'><a href='$dashboard_url'>Parents: open the dashboard</a></p>
</body></html>
""")

_KIDS_CARD = Template("""<section class='card'>
<strong>Looking for the Kids Dashboard?</strong>
<p>Your schedule and the services a parent turned on for you.</p>
<a class='button' href='$kids_url'>Open the Kids Dashboard</a>
</section>""")

_CERTIFICATE_HELP = Template("""\
<section class='card'>
<strong>Getting a security warning?</strong>
<p>This device needs OptiGate's certificate. A parent can install it:</p>
<ol>
<li><a href='$certificate_url'>Download the certificate</a>.</li>
<li>Install it as a trusted certificate. Android: Settings, Security, Install a certificate,
CA certificate. iPhone or iPad: Settings, Profile Downloaded, Install; then General, About,
Certificate Trust Settings, and turn it on. Windows: open the file, Install Certificate, and
place it in Trusted Root Certification Authorities.</li>
<li>Open <a href='$secure_url'>$secure_url</a>.</li>
</ol>
</section>""")


_STATUS_WORDS = {
    kid_home.STATUS_FILTERED: "Filtered",
    kid_home.STATUS_NOT_FILTERED: "Ignored (never filtered)",
    kid_home.STATUS_PAUSED: "Paused by a parent",
    kid_home.STATUS_SIGNING_IN: "Waiting for sign-in",
}


@dataclass(frozen=True)
class LandingPage:
    """What the page shows one device. Every text field is plain text;
    html() escapes it."""

    hostname: str
    client_ip: str
    secure: bool
    dashboard_origin: str
    kids_origin: str
    person: str | None = None
    device_label: str | None = None
    assigned_to: str | None = None
    status: str | None = None
    mac_address: str | None = None
    internet_off: bool = False

    @classmethod
    def unrecognized(cls, hostname: str, client_ip: str, secure: bool) -> "LandingPage":
        origins = HouseholdOrigins(hostname)

        return cls(hostname, client_ip, secure, origins.dashboard, origins.kids)

    @classmethod
    def for_client(cls, conn: sqlite3.Connection, client_ip: str, *, secure: bool) -> "LandingPage":
        hostname = db.optigate_hostname(conn)
        origins = HouseholdOrigins.for_household(conn)
        device = kid_home.KidDevice.at(conn, client_ip)

        if device is None:
            return cls(hostname, client_ip, secure, origins.dashboard, origins.kids)

        rules = kid_home.NowAndNext(conn, device).now()
        status = _STATUS_WORDS[device.status]

        if rules.kind == kid_home.RulesInEffect.KIND_LOCKOUT:
            names = ", ".join(schedule["name"] for schedule in rules.schedules)
            status = f"The internet is off right now ({names})"

        return cls(
            hostname=hostname,
            client_ip=client_ip,
            secure=secure,
            dashboard_origin=origins.dashboard,
            kids_origin=origins.kids,
            person=device.person,
            device_label=device.name,
            assigned_to=device.person or device.group or "Unassigned",
            status=status,
            mac_address=device.mac_address,
            internet_off=rules.internet_off,
        )

    @property
    def recognized(self) -> bool:
        return self.mac_address is not None

    def html(self) -> str:
        escape = html.escape

        rows = [("IP address", self.client_ip)]
        if self.recognized:
            rows = [
                ("Assigned to", self.assigned_to or "Unassigned"),
                ("Status", self.status or ""),
                ("IP address", self.client_ip),
                ("MAC address", self.mac_address or ""),
            ]

        label = ""
        if self.recognized:
            label = f"<p class='label'>{escape(self.device_label or 'Unnamed device')}</p>"

        trouble = (
            "Having trouble connecting? Show this page to a parent."
            if self.recognized
            else "Not recognized on this network yet. If you're having trouble connecting, show this page to a parent."
        )

        return _PAGE.substitute(
            title=escape(f"OptiGate Troubleshooting Page: {self.hostname}"),
            heading=escape(f"Hi, {self.person}" if self.person else self.hostname),
            label=label,
            kids=_KIDS_CARD.substitute(kids_url=escape(f"{self.kids_origin}/kids")) if self.recognized else "",
            rows="\n".join(f"<tr><th>{escape(name)}</th><td>{escape(value)}</td></tr>" for name, value in rows),
            trouble=trouble,
            certificate="" if self.secure else self._certificate_help(),
            dashboard_url=escape(f"{self.dashboard_origin}/"),
        )

    def _certificate_help(self) -> str:
        # Port 80 serves the certificate (block_page_server.py), for
        # exactly this: a device that can't trust the HTTPS page yet.
        return _CERTIFICATE_HELP.substitute(
            certificate_url=html.escape(HouseholdOrigins(self.hostname).certificate),
            secure_url=html.escape(self.kids_origin),
        )
