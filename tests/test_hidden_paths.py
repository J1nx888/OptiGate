"""No spelling of an address hides another path from Crunchyroll's check or
the path rules (common/sent_path.py), from lines as Squid writes them."""
from __future__ import annotations

import io
import itertools

import pytest

import authz_helper
import crunchyroll_defaults
import series_resolve
import squid_helper
from helper_decisions import as_squid_writes, decided
from sent_path import SentPath
from test_helpers_protocol import _add_domain, _add_user, _bind_ip_to_user

KID_IP = "192.168.1.200"
OTHER_IP = "192.168.1.201"
SITE = "example.com"
CRUNCHYROLL = "www.crunchyroll.com"
APPROVED = "GAPPROVED"
OTHER = "GOTHER"


@pytest.fixture
def home(conn, monkeypatch):
    """A site with one path rule, and Crunchyroll with its own rules and
    one approved show; OTHER_IP's person isn't managed by Crunchyroll."""
    kid = _add_user(conn, "kid", "pw")
    other = _add_user(conn, "other", "pw")
    conn.execute("DELETE FROM integration_people WHERE user_id = ?", (other["id"],))
    _bind_ip_to_user(conn, kid["id"], KID_IP)
    _bind_ip_to_user(conn, other["id"], OTHER_IP)

    rules = {
        _add_domain(conn, r"example\.com", mode="bump")["id"]: [r"^/ok"],
        _add_domain(conn, r"crunchyroll\.com", mode="bump", kind="crunchyroll")["id"]:
            crunchyroll_defaults.CRUNCHYROLL_PATHS,
    }
    for domain_id, patterns in rules.items():
        conn.executemany("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
                         [(domain_id, pattern) for pattern in patterns])
    conn.execute("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, ?, 'Show')",
                 (kid["id"], APPROVED))
    conn.commit()
    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda _conn, ids: {object_id: object_id for object_id in ids})
    return kid


@pytest.fixture
def ask(home, monkeypatch):
    """The whole line protocol, as the proxy runs it: the allowed targets."""
    def allowed(host, targets, ip=KID_IP):
        lines = [f"{ip} {host}:443 {as_squid_writes(target).raw} 203.0.113.1 443 - GET {host} -" for target in targets]
        out = io.StringIO()
        monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines) + "\n"))
        monkeypatch.setattr("sys.stdout", out)
        squid_helper.run("authz_helper", authz_helper.FIELD_COUNT, authz_helper.decide)

        replies = out.getvalue().split()
        assert len(replies) == len(targets)
        return [target for target, reply in zip(targets, replies) if reply == "OK"]
    return allowed


def _reasons(conn, host, target, ip=KID_IP):
    found = authz_helper.decide(conn, ip, f"{host}:443", as_squid_writes(target), "-", "443", "-", "GET")
    return found.allowed, [entry.reason for entry in found.entries]


DOT = (".", "%2e", "%2E", "%252e", "%25252E", "%C0%AE", "%e0%80%ae")
DOT_PAIRS = ["".join(pair) for pair in itertools.product(DOT, repeat=2)]
DOT_SEGMENTS = DOT_PAIRS + [*DOT, "..;", "..;x=1", "..%3b", "..%20", "..%09", ".%00.", "%00..", "..%C2%A0", ".%C2%85."]
SLASH = ("/", "%2f", "%2F", "\\", "%5c", "%255C", "%252f", "%C0%AF", "%e0%80%af")
HIDING = sorted({f"{start}{before}{dots}{after}" for start in ("", "%3f", "%23", "%253f", "x")
                 for before in SLASH for dots in DOT_SEGMENTS for after in SLASH})


def test_no_spelling_of_a_dot_segment_passes_a_path_rule(ask):
    targets = [f"/ok{hiding}secret" for hiding in HIDING] + [f"/ok/{dots}" for dots in DOT_SEGMENTS]
    assert len(targets) > 5000
    assert ask(SITE, targets) == []


@pytest.mark.parametrize("shown", [
    f"/watch/{APPROVED}", f"/series/{APPROVED}", f"/content/v2/cms/objects/{APPROVED}", f"/playback/v1/{APPROVED}/web",
    f"/content/v2/cms/series/{APPROVED}", f"/content/v2/cms/seasons/{APPROVED}/episodes",
    f"/content/v2/discover/up_next/{APPROVED}", "/discover", "/assets/x.json",
], ids=["watch", "series", "objects", "playback", "cms series", "episodes", "up next", "rule", "asset"])
def test_no_spelling_of_a_dot_segment_passes_crunchyrolls_check(ask, shown):
    targets = [f"{shown}{hiding}watch/{OTHER}" for hiding in HIDING]
    assert ask(CRUNCHYROLL, targets) == []


GUARDED = [f"/playback/v1/{OTHER}", f"/watch/{OTHER}/v1/x", f"/content/v2/cms/objects/{OTHER}/v1/x"]


def _respelled(path):
    """Spelled so that no known shape and no guarded marker is seen."""
    slashes = [at for at, char in enumerate(path) if char == "/"]
    letters = [at for at, char in enumerate(path) if char.isalpha()]
    beside = ("%5c", "\\", ";a", "%3b", "%09", "%00", "%7f", "%C2%85", "%3f", "%23", "%253f")
    changed = {path[:at] + add + path[at:] for at in slashes[1:] for add in beside}
    changed |= {path[:at + 1] + add + path[at + 1:] for at in slashes for add in beside}
    changed |= {f"{path[:at]}%2525{ord(path[at]):02x}{path[at + 1:]}" for at in letters}
    return sorted(changed)


@pytest.mark.parametrize("path", GUARDED, ids=["playback", "watch", "objects"])
def test_no_spelling_of_a_guarded_route_passes_by_a_path_rule(home, conn, ask, path):
    """`/v1/` is a path rule of Crunchyroll's own."""
    targets = _respelled(path)
    allowed = ask(CRUNCHYROLL, targets)
    # Read as the route itself, metadata needs no approval and isn't logged.
    assert [target for target in allowed if _reasons(conn, CRUNCHYROLL, target)[1] != [] or "objects" not in path] == []


@pytest.mark.parametrize("target", [
    f"/%5cplayback/v1/{OTHER}", f"/\\playback/v1/{OTHER}", f"/playback;a/v1/{OTHER}", f"/playback%3ba/v1/{OTHER}",
    f"/pl%252561yback/v1/{OTHER}", f"/playback%09/v1/{OTHER}", f"/playback%7f/v1/{OTHER}", f"/playback%3f/v1/{OTHER}",
    f"/playback%23/v1/{OTHER}", f"/playback%C2%85/v1/{OTHER}", "/v1/a%2541",
], ids=["encoded backslash", "backslash", "semicolon", "encoded semicolon", "thrice", "tab", "delete", "question", "hash",
        "next line", "twice"])
def test_an_unclear_crunchyroll_path_never_falls_to_the_path_rules(home, conn, target):
    assert _reasons(conn, CRUNCHYROLL, target) == (False, ["blocked_shape"])


ORDINARY = [
    "/ok", "/ok/", "/ok/What_Is_Love%3F", "/ok/C%23", "/ok/100%25", "/ok/@scope%2fpkg", "/ok/https%3A%2F%2Fexample.com%2Fa",
    "/ok/w=1/https://example.com/a.png", "/ok/.well-known/x", "/ok/a...b/c..d/", "/ok/...", "/ok/%2e%2e%2e", "/ok/.x/..y",
    "/ok/caf%C3%A9", "/ok/caf%E9", "/ok/a%20b", "/ok/;jsessionid=1", "/ok/50%-off", "/ok?u=../%2e%2e/..%2f", "/ok?/../x",
    "/ok/[a]{b}|c~d'e", "/%6fk/x", "/ok#", "/ok/%252520",
]


def test_ordinary_addresses_still_pass_their_path_rule(ask):
    assert ask(SITE, ORDINARY) == ORDINARY


CRUNCHYROLL_ORDINARY = [
    "/", "/?x=../", "/login", "/discover", "/assets/a%20b.js", "/news/2026/1/don%27t", "/images/%E3%81%82.png",
    "/content/v2/discover/browse?n=1&q=a%3Fb%252f", "/cdn-cgi/image/w=1/https://example.com/a.png", "/api/a,b:c@d!e",
    f"/watch/{APPROVED}/what-is-it%3F", f"/series/{APPROVED}/a%3Bb%23c", f"/watch/{APPROVED}/50%25",
    f"/w%61tch//{APPROVED}", f"/content/v2/cms/objects/{APPROVED},{OTHER}?x=%2e%2e/", f"/playback/v1/{APPROVED}/web/firefox/play",
]


def test_ordinary_crunchyroll_addresses_still_pass(ask):
    assert ask(CRUNCHYROLL, CRUNCHYROLL_ORDINARY) == CRUNCHYROLL_ORDINARY


def test_an_unapproved_show_is_still_refused_by_name(home, conn):
    assert _reasons(conn, CRUNCHYROLL, f"/watch/{OTHER}/x") == (False, ["show_not_approved"])


def test_a_hidden_path_has_its_own_reason(home, conn):
    assert _reasons(conn, SITE, "/ok%3f/../secret") == (False, ["path_hidden"])
    assert _reasons(conn, SITE, "/secret") == (False, ["path_not_allowed"])
    assert _reasons(conn, CRUNCHYROLL, f"/watch/{APPROVED}%3f/../{OTHER}") == (False, ["blocked_shape"])


@pytest.mark.parametrize("host, target", [(SITE, "/ok"), (SITE, "/"), (CRUNCHYROLL, "/"), (CRUNCHYROLL, f"/watch/{APPROVED}"),
                                          (CRUNCHYROLL, "/discover")])
def test_an_address_that_isnt_as_squid_wrote_it_is_refused(home, conn, host, target):
    assert decided(authz_helper.decide, conn, KID_IP, f"{host}:443", target, "-", "443", "-", "GET") is False


def test_a_person_crunchyroll_isnt_on_for_is_not_affected(ask):
    targets = [f"/watch/{APPROVED}%3f/../{OTHER}", f"/%5cplayback/v1/{OTHER}"]
    assert ask(CRUNCHYROLL, targets, ip=OTHER_IP) == targets


@pytest.mark.parametrize("mode", ["splice", "trusted"])
def test_a_site_without_path_rules_is_not_affected(conn, home, mode):
    _add_domain(conn, r"plain\.test", mode=mode)
    assert _reasons(conn, "plain.test", "/ok%3f/../secret")[0] is True
    assert _reasons(conn, "unlisted.test", "/ok%3f/../secret")[0] is True


def test_a_decrypted_site_with_no_rules_opens_only_its_home_page(conn, home):
    _add_domain(conn, r"bare\.test", mode="bump")
    assert _reasons(conn, "bare.test", "/")[0] is True
    assert _reasons(conn, "bare.test", "/%2e")[0] is False
    assert _reasons(conn, "bare.test", "/%3f/../x") == (False, ["path_hidden"])


def test_a_path_encoded_very_often_is_refused_unread():
    def times(count):
        return SentPath("/a" + "%" + "25" * count + "41")

    assert not times(6).has_dot_segment()
    assert times(30).has_dot_segment() and SentPath("/" + "%25" * 3000).has_dot_segment() is False
