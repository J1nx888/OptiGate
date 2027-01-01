"""The proxy's join decision for Discord's site, step B3 of internal #140
(design "The join decision"), through authz_helper.decide(). The request
lines are the ones captures D1-D5 saw from Discord's web app, with
made-up codes and ids. Discord's API is faked: no test here reaches it."""
from __future__ import annotations

import io
import itertools
import json

import pytest

import authz_helper
import db
import integration_registry
import integration_switch as switch
import squid_helper
from helper_decisions import as_squid_writes
from test_helpers_protocol import _bind_ip_to_user
from og_integrations.discord import decision, lookup, proxy

DISCORD = "discord"
KID_IP = "192.168.1.200"
OTHER_IP = "192.168.1.201"
SERVER = "1000000000000000001"
OTHER_SERVER = "1000000000000000002"
CODE = "abcdefgh"

# Captures D1-D5: what the web app sends (method, path).
INVITE_PAGE = ("GET", f"/api/v9/invites/{CODE}?with_counts=true&with_expiration=true&with_permissions=true"
                      "&with_games=true")
INVITE_JOIN = ("POST", f"/api/v9/invites/{CODE}")
PREVIEW = ("PUT", f"/api/v9/guilds/{SERVER}/members/@me?lurker=true&location=Guild Discovery")
DISCOVER_JOIN = ("PUT", f"/api/v9/guilds/{SERVER}/members/@me?lurker=false")
JOIN_QUESTIONS = ("PUT", f"/api/v9/guilds/{SERVER}/requests/@me")
LEAVE = ("DELETE", f"/api/v9/users/@me/guilds/{SERVER}")


class RecordedLookups:
    """Stands in for lookup.BackgroundResolver: the codes it was asked for."""

    def __init__(self) -> None:
        self.codes: list[str] = []

    def start(self, code) -> None:
        self.codes.append(code.value)


class FakeDiscord:
    """Discord's API: one answer per invite code, and what was asked."""

    def __init__(self) -> None:
        self.invites: dict[str, object] = {}
        self.asked: list[str] = []

    def get(self, path, headers=None):
        self.asked.append(path)
        code = path.split("/invites/", 1)[1].split("?", 1)[0]
        answer = self.invites.get(code, lookup._Answer(404, b'{"code": 10006}'))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def invite(self, code=CODE, server=SERVER, name="Example Server"):
        self.invites[code] = lookup._Answer(200, json.dumps({
            "type": 0, "code": code, "expires_at": None, "guild": {"id": server, "name": name, "nsfw_level": 0},
        }).encode())


@pytest.fixture(autouse=True)
def started_lookups(monkeypatch) -> RecordedLookups:
    recorded = RecordedLookups()
    monkeypatch.setattr(proxy, "RESOLVER", recorded)
    return recorded


@pytest.fixture(autouse=True)
def discord_api(monkeypatch) -> FakeDiscord:
    fake = FakeDiscord()
    monkeypatch.setattr(lookup.DiscordApi, "get", fake.get)
    return fake


def _user(conn, name):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


@pytest.fixture
def kid(conn):
    """Discord on, switched on for one person (KID_IP's) and not for
    another (OTHER_IP's)."""
    kid = _user(conn, "kid")
    other = _user(conn, "other")
    _bind_ip_to_user(conn, kid, KID_IP)
    _bind_ip_to_user(conn, other, OTHER_IP)
    with db.transaction(conn):
        switch.set_enabled(conn, DISCORD, True)
        switch.set_person(conn, DISCORD, kid, True)
    return kid


def _approve(conn, user_id, server=SERVER, name="Example Server"):
    conn.execute("INSERT OR IGNORE INTO dc_servers (server_id, name, first_seen_at) VALUES (?, ?, ?)",
                 (server, name, db.now_iso()))
    conn.execute("INSERT INTO dc_approvals (user_id, server_id, approved_at) VALUES (?, ?, ?)",
                 (user_id, server, db.now_iso()))


def _check(conn, request, ip=KID_IP):
    method, path = request
    return authz_helper.decide(conn, ip, "discord.com:443", as_squid_writes(path), "-", "443", "-", method)


def _rows(found):
    """The log rows the check asks for: (path, reason, server id, server name)."""
    return [(entry.path, entry.reason, entry.series_id, entry.series_name) for entry in found.entries]


def _reason(found):
    [(_, reason, _, _)] = _rows(found)
    return reason


# ---- joining by invite ----

def test_an_approved_servers_invite_joins_and_is_logged_with_the_server(conn, kid, discord_api):
    discord_api.invite()
    _approve(conn, kid)
    found = _check(conn, INVITE_JOIN)
    assert found.allowed is True
    assert _rows(found) == [("/api/v9/invites/ab…", decision.SERVER_APPROVED, SERVER, "Example Server")]


def test_an_unapproved_servers_invite_is_refused_and_named(conn, kid, discord_api):
    discord_api.invite(name="Some Server")
    found = _check(conn, INVITE_JOIN)
    assert found.allowed is False
    assert _rows(found) == [("/api/v9/invites/ab…", decision.SERVER_NOT_APPROVED, SERVER, "Some Server")]


def test_an_approval_is_for_one_person_only(conn, kid, discord_api):
    """Design Q2: approved for another person is not approved here."""
    discord_api.invite()
    _approve(conn, _user(conn, "sibling"))
    assert _reason(_check(conn, INVITE_JOIN)) == decision.SERVER_NOT_APPROVED


def test_an_invite_discord_does_not_know_is_refused(conn, kid):
    assert _reason(_check(conn, INVITE_JOIN)) == decision.INVITE_UNKNOWN


def test_a_failed_lookup_refuses_the_join(conn, kid, discord_api):
    discord_api.invites[CODE] = lookup.LookupFailed("could not reach Discord (TimeoutError)")
    _approve(conn, kid)
    found = _check(conn, INVITE_JOIN)
    assert found.allowed is False and _reason(found) == decision.LOOKUP_FAILED


def test_a_join_after_the_invite_page_is_decided_from_the_kept_answer(conn, kid, discord_api, started_lookups):
    discord_api.invite()
    _approve(conn, kid)
    assert _check(conn, INVITE_PAGE).allowed is True
    assert started_lookups.codes == [CODE]
    lookup.InviteLookup(conn).resolve(lookup.InviteCode(CODE))  # what the background lookup does
    assert _check(conn, INVITE_JOIN).allowed is True
    assert len(discord_api.asked) == 1


def test_a_join_with_no_valid_code_is_refused_without_asking_discord(conn, kid, discord_api):
    found = _check(conn, ("POST", "/api/v9/invites/odd.code"))
    assert _rows(found) == [("/api/v9/invites/…", decision.INVITE_UNKNOWN, None, None)]
    assert discord_api.asked == []


def test_any_api_version_or_none_is_checked(conn, kid, discord_api):
    discord_api.invite()
    for path in (f"/api/v10/invites/{CODE}", f"/api/invites/{CODE}", f"/api/v9/invites/{CODE}/"):
        assert _check(conn, ("POST", path)).allowed is False


# ---- Discover: previews, joins, join questions ----

@pytest.mark.parametrize("request_line, refused", [
    (PREVIEW, decision.PREVIEW_NOT_APPROVED),
    (DISCOVER_JOIN, decision.SERVER_NOT_APPROVED),
    (JOIN_QUESTIONS, decision.SERVER_NOT_APPROVED),
], ids=["preview", "discover join", "join questions"])
def test_discover_requests_follow_the_servers_approval(conn, kid, request_line, refused):
    found = _check(conn, request_line)
    assert found.allowed is False
    assert _rows(found)[0][1:3] == (refused, SERVER)

    _approve(conn, kid)
    found = _check(conn, request_line)
    assert found.allowed is True and _reason(found) == decision.SERVER_APPROVED


def test_a_known_server_is_named_on_a_refused_preview(conn, kid):
    _approve(conn, _user(conn, "sibling"), name="Known Server")
    assert _rows(_check(conn, PREVIEW))[0][3] == "Known Server"


def test_an_approval_of_one_server_never_opens_another(conn, kid):
    _approve(conn, kid, server=OTHER_SERVER)
    assert _check(conn, DISCOVER_JOIN).allowed is False


# ---- always allowed, refused as unknown, not checked ----

@pytest.mark.parametrize("request_line", [
    INVITE_PAGE,
    LEAVE,
    ("GET", "/api/v9/users/@me/guilds"),
    ("GET", f"/api/v9/guilds/{SERVER}/onboarding"),
    ("POST", "/api/v9/channels/1/messages"),
    ("GET", "/channels/@me"),
], ids=["invite page", "leave", "server list", "onboarding", "a message", "the app"])
def test_everything_else_passes_unlogged(conn, kid, request_line):
    found = _check(conn, request_line)
    assert found.allowed is True and _rows(found) == []


def test_another_write_under_invites_is_refused_as_an_unknown_join_route(conn, kid):
    found = _check(conn, ("PUT", f"/api/v9/invites/{CODE}/something-new"))
    assert found.allowed is False
    # Not an invite join, so no code is read from it: the path is cut after /invites/.
    assert _rows(found) == [("/api/v9/invites/…", decision.UNKNOWN_JOIN_ROUTE, None, None)]


def test_a_person_discord_is_not_on_for_is_not_checked(conn, kid, discord_api):
    for request_line in (INVITE_JOIN, PREVIEW, DISCOVER_JOIN):
        found = _check(conn, request_line, ip=OTHER_IP)
        assert found.allowed is True and _rows(found) == []
    assert discord_api.asked == []


def test_a_person_switched_off_a_moment_ago_is_not_checked(conn, kid):
    with db.transaction(conn):
        switch.set_person(conn, DISCORD, kid, False)
    user = conn.execute("SELECT * FROM users WHERE id = ?", (kid,)).fetchone()
    path = as_squid_writes(f"/api/v9/invites/{CODE}")
    found = proxy.decide(conn, None, user, "discord.com", path, "-", KID_IP, "-", method="POST")
    assert found.allowed is True and found.entries == ()


def test_the_invite_page_starts_the_lookup_for_a_switched_on_person_only(conn, kid, started_lookups):
    _check(conn, INVITE_PAGE)
    _check(conn, INVITE_PAGE, ip=OTHER_IP)
    _check(conn, ("GET", "/api/v9/invites/not a code"))
    assert started_lookups.codes == [CODE]


# ---- the address Discord is sent is the one judged (K42 of internal #612) ----

JOINS = [
    ("POST", f"/api/v9/invites/{CODE}"),
    ("POST", f"/api/invites/{CODE}"),
    ("PUT", f"/api/v9/invites/{CODE}/new"),
    ("PUT", f"/api/v9/guilds/{SERVER}/members/@me"),
    ("PUT", f"/api/v10/guilds/{SERVER}/requests/@me"),
    ("PUT", f"/api/guilds/{SERVER}/members/@me?lurker=true"),
]
JOIN_IDS = ["invite", "no version", "under invites", "members", "requests", "preview"]
REFUSALS = {decision.SERVER_NOT_APPROVED, decision.PREVIEW_NOT_APPROVED, decision.INVITE_UNKNOWN,
            decision.UNKNOWN_JOIN_ROUTE}


def _spelled(char):
    """One character percent-encoded: in both cases, and twice and thrice."""
    once = f"%{ord(char):02x}"
    return {once, once.upper(), once.replace("%", "%25"), once.replace("%", "%2525")}


def _with_a_character_encoded(path):
    return {path[:at] + spelled + path[at + 1:] for at, char in enumerate(path) for spelled in _spelled(char)}


def _with_a_segment_added(path):
    up = {"".join(dots) for dots in itertools.product((".", "%2e", "%2E", "%252e"), repeat=2)}
    added = {".", "%2e", "", "x%3F/..", "x%23/..", "x/../", "x/..;", "x/..%3b", "%C0%AE%C0%AE"}
    added |= {before + dots for before in ("x/", "x%3f/", "x%2f", "x%5c", "x\\") for dots in up}
    return {f"{path[:at]}/{segment}{path[at:]}" for at, char in enumerate(path) if char == "/" for segment in added}


def _with_a_slash_changed(path):
    others = ("//", "/./", "%2f", "%2F", "%5c", "\\", "/\\", "%252f", "/%2f", "%C0%AF", "/%0a", "/%0D", "/%09", "/%20",
              "/%00", "/%7f", "/%")
    return {path[:at] + other + path[at + 1:] for at, char in enumerate(path) if char == "/" for other in others}


def _variants(target):
    """`target` spelled in every way that hides it from a plain pattern."""
    path, mark, query = target.partition("?")
    changed = _with_a_character_encoded(path) | _with_a_segment_added(path) | _with_a_slash_changed(path)
    changed |= {path + ending for ending in ("%3f", "%23", "#", "/..", "/.", "%2f", "//", "%00", "%20", "%")}
    changed |= {f"/channels/@me%3f/..{path}", f"/science%23/..{path}", f"//discord.com{path}", f"/.{path}"}
    return sorted(variant + mark + query for variant in changed)


@pytest.fixture
def ask_squid_helper(conn, monkeypatch):
    """The whole line protocol, as the proxy runs it: a reply per request."""
    def ask(requests):
        lines = [f"{KID_IP} discord.com:443 {as_squid_writes(path).raw} 162.159.1.1 443 - {method} -"
                 for method, path in requests]
        out = io.StringIO()
        monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines) + "\n"))
        monkeypatch.setattr("sys.stdout", out)
        squid_helper.run("authz_helper", 8, authz_helper.decide)

        replies = out.getvalue().split()
        assert len(replies) == len(requests)
        return list(zip(requests, replies))
    return ask


@pytest.mark.parametrize("join", JOINS, ids=JOIN_IDS)
def test_no_spelling_of_a_join_is_allowed(kid, ask_squid_helper, join):
    method, target = join
    requests = [join] + [(method, variant) for variant in _variants(target)]
    assert len(requests) > 300
    assert [request for request, reply in ask_squid_helper(requests) if reply != "ERR"] == []


@pytest.mark.parametrize("join", JOINS, ids=JOIN_IDS)
def test_every_spelling_of_a_join_is_logged_as_refused_without_the_code(conn, kid, join):
    """Not only a failed check, which would be refused unlogged."""
    method, target = join
    for variant in _variants(target):
        [(path, reason, _, _)] = _rows(_check(conn, (method, variant)))
        assert reason in REFUSALS, variant
        assert CODE[3:] not in path, variant


@pytest.mark.parametrize("path", [
    f"/api/v9/x%3f/../invites/{CODE}",
    f"/api/v9/%69nvites/{CODE}",
    f"/api/v9/%49nvites/{CODE}",
    f"/api/v9/x/..%3b/invites/{CODE}",
    f"/api/v9/invites%2f{CODE}",
    f"/api/v9//invites/{CODE}",
    f"/api/v9/x/..\\invites/{CODE}",
    f"/api/v9/guilds/{SERVER}%2fmembers/@me",
    f"/api/v9/guilds/{SERVER}/%C0%AE%C0%AE/{SERVER}/members/@me",
], ids=["hidden dots", "letter", "capital", "semicolon", "slash", "double slash", "backslash", "guild slash", "overlong dots"])
@pytest.mark.parametrize("method", ["POST", "PUT", "post"])
def test_a_hidden_join_is_refused_even_of_an_approved_server(conn, kid, discord_api, method, path):
    _approve(conn, kid)
    found = _check(conn, (method, path))
    assert found.allowed is False and _reason(found) == decision.UNKNOWN_JOIN_ROUTE
    assert discord_api.asked == []


@pytest.mark.parametrize("path, logged", [
    (f"/api/v9/x%3f/../invites/{CODE}", "/api/v9/x…"),
    (f"/api/v9/invites/{CODE}%2f", "/api/v9/invites…"),
    (f"/api/v9/INVITES/{CODE}/..", "/api/v9/INVITES…"),
    (f"/api/v9/invites/%61{CODE[1:]}?x={CODE}", "/api/v9/invites…"),
], ids=["before", "after", "capitals", "inside"])
def test_a_hidden_joins_row_stops_before_the_code(conn, kid, path, logged):
    assert _rows(_check(conn, ("POST", path)))[0][0] == logged


def test_the_at_sign_of_a_discover_join_may_be_encoded(conn, kid):
    encoded = ("PUT", f"/api/v9/guilds/{SERVER}/members/%40me?lurker=true")
    assert _reason(_check(conn, encoded)) == decision.PREVIEW_NOT_APPROVED

    _approve(conn, kid)
    assert _reason(_check(conn, encoded)) == decision.SERVER_APPROVED


REACTIONS = "/api/v9/channels/1/messages/2/reactions"
EMOJI = [
    "%F0%9F%91%8D", "%f0%9f%91%8d", "%E2%9D%A4%EF%B8%8F", "%F0%9F%87%BA%F0%9F%87%B8",
    "%F0%9F%91%A8%E2%80%8D%F0%9F%91%A9%E2%80%8D%F0%9F%91%A7",
    "party:1000000000000000003", "party%3A1000000000000000003",
    "1%EF%B8%8F%E2%83%A3", "*%EF%B8%8F%E2%83%A3", "%2A%EF%B8%8F%E2%83%A3", "%23%EF%B8%8F%E2%83%A3", "%23%E2%83%A3",
]
ORDINARY = [
    *(("PUT", f"{REACTIONS}/{emoji}/{me}") for emoji in EMOJI
      for me in ("@me", "%40me", "%40me?location=Message&type=0", "0/@me")),
    # Every other kind of write the captures saw (D1-D5, D14).
    ("POST", "/api/v9/science"),
    ("POST", "/api/v9/metrics/v2"),
    ("POST", "/api/v9/auth/login"),
    ("POST", "/api/v9/auth/conditional/start"),
    ("POST", "/cdn-cgi/challenge-platform/h/g/jsd/oneshot/b9d4778be3d9/0.1:1700:mlo-Bu_4/a609e2c7c83cf6e6"),
    ("POST", "/api/v9/users/@me/billing/user-offer"),
    ("PUT", "/api/v9/tutorial/indicators/voice-conversations"),
    ("POST", f"/api/v9/guilds/{SERVER}/onboarding-responses"),
    ("POST", f"/api/v9/guilds/{SERVER}/ack/4/5"),
    ("POST", f"/api/v9/guilds/{SERVER}/new-member-action/6"),
    ("POST", "/api/v9/channels/1/typing"),
    ("POST", "/api/v9/channels/1/messages"),
    ("POST", "/api/v9/channels/1/messages/2/ack"),
    # What a query carries never counts against a write.
    ("POST", "/api/v9/channels/1/messages?url=https%3A%2F%2Fexample.com%2F..%2Fx%3Fy%23z"),
    ("POST", "/api/v9/science?x=//a/../b%20c%25"),
]


def test_ordinary_writes_pass_unlogged(conn, kid, ask_squid_helper):
    assert [request for request, reply in ask_squid_helper(ORDINARY) if reply != "OK"] == []
    assert [request for request in ORDINARY if _rows(_check(conn, request))] == []


@pytest.mark.parametrize("path", [
    f"{REACTIONS}/%23%EF%B8%8F%E2%83%A3/../../../../../invites/{CODE}",
    f"{REACTIONS}/%23/../../../../../invites/{CODE}",
    f"{REACTIONS}/%23%EF%B8%8F%E2%83%A3/@me/../../../../../../invites/{CODE}",
    f"{REACTIONS}/%23x/@me",
    f"/x/..{REACTIONS}/%23%EF%B8%8F%E2%83%A3/@me",
    f"/api/v9/guilds/{SERVER}/members/@me%23%EF%B8%8F%E2%83%A3/@me",
], ids=["emoji then dots", "hash then dots", "me then dots", "not the emoji", "dots first", "elsewhere"])
def test_the_hash_emoji_hides_nothing(conn, kid, path):
    assert _reason(_check(conn, ("PUT", path))) == decision.UNKNOWN_JOIN_ROUTE


def test_reads_and_leaving_pass_however_they_are_spelled(conn, kid):
    for method, (_, target) in itertools.product(("GET", "DELETE"), JOINS):
        for variant in _variants(target):
            found = _check(conn, (method, variant))
            assert found.allowed is True and _rows(found) == [], variant


def test_only_a_plainly_written_invite_page_starts_a_lookup(conn, kid, started_lookups):
    for path in (f"/api/v9/invites/%61{CODE[1:]}", f"/api/v9/invites/{CODE}%3fx=1", f"/api/v9/invites/{CODE}%23",
                 f"/api/v9/x%3f/../invites/{CODE}", f"/api/v9/invites/x/../{CODE}"):
        assert _check(conn, ("GET", path)).allowed is True
    assert started_lookups.codes == []


@pytest.mark.parametrize("path", [f"/api/v9/invites/{CODE}", "/api/v9/science", "", None],
                         ids=["join", "ordinary", "empty", "none"])
def test_a_write_whose_address_isnt_as_squid_wrote_it_is_refused(conn, kid, path):
    for method in ("POST", "PUT"):
        found = authz_helper.decide(conn, KID_IP, "discord.com:443", path, "-", "443", "-", method)
        assert found.allowed is False
        assert _rows(found) == [("/", decision.UNKNOWN_JOIN_ROUTE, None, None)]

    found = authz_helper.decide(conn, KID_IP, "discord.com:443", path, "-", "443", "-", "GET")
    assert found.allowed is True and _rows(found) == []


def test_a_person_discord_is_not_on_for_is_not_refused_an_odd_path(conn, kid):
    found = _check(conn, ("POST", f"/api/v9/x%3f/../invites/{CODE}"), ip=OTHER_IP)
    assert found.allowed is True and _rows(found) == []


# ---- joins from outside, and ids that aren't one (internal #823) ----

APP = "/api/v9/oauth2/authorize?client_id=5&response_type=code&redirect_uri=https%3A%2F%2Fapp.example%2Fback&state=s1"


@pytest.mark.parametrize("scope", [
    "identify%20guilds.join", "guilds.join+identify", "guilds.join", "identify&scope=guilds.join", "guilds%2Ejoin",
    "GUILDS.JOIN", "identify&scope[]=guilds.join", "x%23&scope=guilds.join",
])
def test_an_app_that_could_add_the_child_to_servers_is_refused(conn, kid, scope):
    _approve(conn, kid)
    found = _check(conn, ("POST", f"{APP}&scope={scope}"))
    assert found.allowed is False
    [(path, reason, _, _)] = _rows(found)
    assert (path, reason) == ("/api/v9/oauth2/authorize", decision.APP_CAN_JOIN), "the app's own state isn't logged"


@pytest.mark.parametrize("request_line", [
    ("POST", f"{APP}&scope=identify%20email%20guilds"),
    ("GET", f"{APP}&scope=identify%20guilds.join"),
    ("GET", "/oauth2/authorize?client_id=5&scope=guilds.join"),
])
def test_other_app_sign_ins_and_the_page_itself_pass_unlogged(conn, kid, request_line):
    found = _check(conn, request_line)
    assert found.allowed is True and _rows(found) == []


@pytest.mark.parametrize("server", ["0" * 21, SERVER.zfill(21), f"+{SERVER}", f"-{SERVER}", f"{SERVER}.0", "@me", "x"])
@pytest.mark.parametrize("what", ["members", "requests"])
def test_a_join_of_a_server_whose_id_is_not_one_is_refused(conn, kid, server, what):
    _approve(conn, kid)
    found = _check(conn, ("PUT", f"/api/v9/guilds/{server}/{what}/@me?lurker=true"))
    assert found.allowed is False
    assert _rows(found)[0][:2] == (f"/api/v9/guilds/{server}/{what}/@me", decision.UNKNOWN_JOIN_ROUTE)


@pytest.mark.parametrize("host", ["ptb.discord.com", "canary.discord.com"])
def test_discords_test_versions_are_checked_as_the_site_is(conn, kid, host):
    fields = (KID_IP, f"{host}:443", f"/api/v9/invites/{CODE}", "-", "443", "-", "POST", host)
    found = authz_helper.decide(conn, *(as_squid_writes(field) for field in fields))
    assert found.allowed is False


def test_discords_old_address_is_denied_since_nothing_checks_it():
    entry = integration_registry.get(DISCORD)
    assert "discordapp.com" in entry.site.denied_hosts
    assert "cdn.discordapp.com" not in entry.site.denied_hosts, "Discord's pictures and files"
