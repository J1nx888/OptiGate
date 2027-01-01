"""lookup.py, step B2 of internal #140: the invite lookup, its cache and cap,
the guild preview and the background resolver. Discord's answers are
shaped like captures D8 and V3, with made-up ids and names."""
from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError

import pytest

import db
import stored_secrets
from og_integrations.discord import config
from og_integrations.discord.lookup import (
    BackgroundResolver, DiscordApi, GuildPreview, InviteCode, InviteLookup, LookupCap, LookupFailed, Outcome,
    UtcTime, _Answer,
)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
SERVER = "1000000000000000001"
CODE = InviteCode("abcdefgh")
BOT_TOKEN = "bot-token-xyz"


def _invite_answer(*, expires_at="2026-12-26T19:00:00+00:00", nsfw_level=0, invite_type=0):
    """An invite lookup's answer (capture D8), inviter included: it must
    never be kept."""
    return json.dumps({
        "type": invite_type, "code": CODE.value, "expires_at": expires_at,
        "guild": {"id": SERVER, "name": "Example Server", "icon": "a1b2", "nsfw": False, "nsfw_level": nsfw_level},
        "inviter": {"id": "2000000000000000002", "username": "someone-who-invites"},
        "approximate_member_count": 12,
    }).encode()


def _preview_answer():
    """A guild preview's answer (check V3): no nsfw_level."""
    return json.dumps({"id": SERVER, "name": "Example Server", "icon": "c3d4",
                       "approximate_member_count": 1200, "features": ["DISCOVERABLE", "PREVIEW_ENABLED"]}).encode()


class FakeApi:
    """Discord's API: the answers given in order, and what was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list[tuple[str, dict]] = []

    def get(self, path, headers=None):
        self.asked.append((path, dict(headers or {})))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self, moment=NOW):
        self.moment = moment

    def __call__(self):
        return self.moment


def _lookup(conn, api, clock=None):
    return InviteLookup(conn, api, now=clock or Clock())


# ---- invite codes ----

@pytest.mark.parametrize("value", ["", "a", "abc/def", "abc?x=1", "../x", "a b", "x" * 65])
def test_only_letters_digits_and_dashes_are_a_code(value):
    assert InviteCode.parse(value) is None


def test_a_code_is_shown_only_by_its_first_characters():
    assert CODE.masked() == "ab…"


# ---- the invite lookup ----

def test_an_invite_names_its_server_and_is_kept_until_it_expires(conn):
    api = FakeApi(_Answer(200, _invite_answer(expires_at="2026-11-27T18:00:00+00:00")))
    found = _lookup(conn, api).resolve(CODE)
    assert (found.outcome, found.server_id) == (Outcome.SERVER, SERVER)
    assert api.asked == [("/invites/abcdefgh?with_expiration=true", {})]

    server = conn.execute("SELECT * FROM dc_servers").fetchone()
    assert (server["server_id"], server["name"], server["icon"], server["age_restricted"]) == (
        SERVER, "Example Server", "a1b2", 0)
    invite = conn.execute("SELECT * FROM dc_invites").fetchone()
    assert (invite["server_id"], invite["keep_until"]) == (SERVER, "2026-11-27T18:00:00Z")


def test_the_inviter_is_never_kept(conn):
    _lookup(conn, FakeApi(_Answer(200, _invite_answer()))).resolve(CODE)
    dump = "\n".join(str(tuple(row)) for table in ("dc_servers", "dc_invites")
                     for row in conn.execute(f"SELECT * FROM {table}"))
    assert "someone-who-invites" not in dump and "2000000000000000002" not in dump


def test_an_invite_is_kept_at_most_a_day(conn):
    _lookup(conn, FakeApi(_Answer(200, _invite_answer(expires_at=None)))).resolve(CODE)
    keep_until = conn.execute("SELECT keep_until FROM dc_invites").fetchone()[0]
    assert keep_until == UtcTime.stamp(NOW + config.INVITE_KEEP)


def test_a_kept_answer_is_used_without_asking_discord_again(conn):
    api = FakeApi(_Answer(200, _invite_answer()))
    clock = Clock()
    _lookup(conn, api, clock).resolve(CODE)
    clock.moment = NOW + timedelta(hours=23)
    assert _lookup(conn, api, clock).resolve(CODE).server_id == SERVER
    assert len(api.asked) == 1


def test_an_unknown_code_is_remembered_for_ten_minutes(conn):
    api = FakeApi(_Answer(404, b'{"message": "Unknown Invite", "code": 10006}'), _Answer(200, _invite_answer()))
    clock = Clock()
    assert _lookup(conn, api, clock).resolve(CODE).outcome is Outcome.UNKNOWN
    clock.moment = NOW + config.UNKNOWN_KEEP - timedelta(seconds=1)
    assert _lookup(conn, api, clock).resolve(CODE).outcome is Outcome.UNKNOWN
    clock.moment = NOW + config.UNKNOWN_KEEP
    assert _lookup(conn, api, clock).resolve(CODE).outcome is Outcome.SERVER
    assert len(api.asked) == 2


def test_an_invite_that_is_not_for_a_server_names_none(conn):
    found = _lookup(conn, FakeApi(_Answer(200, _invite_answer(invite_type=1)))).resolve(CODE)
    assert found.outcome is Outcome.UNKNOWN
    assert conn.execute("SELECT COUNT(*) FROM dc_servers").fetchone()[0] == 0


@pytest.mark.parametrize("level, marked", [(0, 0), (1, 1), (2, 0), (3, 1)])
def test_discords_age_restricted_mark_is_kept(conn, level, marked):
    _lookup(conn, FakeApi(_Answer(200, _invite_answer(nsfw_level=level)))).resolve(CODE)
    assert conn.execute("SELECT age_restricted FROM dc_servers").fetchone()[0] == marked


@pytest.mark.parametrize("answer", [
    LookupFailed("could not reach Discord (TimeoutError)"),
    _Answer(429, b"{}"),
    _Answer(500, b"oops"),
    _Answer(200, b"not json"),
    _Answer(200, json.dumps({"type": 0, "guild": {"id": "not-an-id", "name": "x"}}).encode()),
    _Answer(200, json.dumps({"type": 0}).encode()),
], ids=["unreachable or slow", "limited", "server error", "malformed", "odd server id", "no server"])
def test_a_failed_lookup_is_never_kept(conn, answer):
    api = FakeApi(answer, _Answer(200, _invite_answer()))
    assert _lookup(conn, api).resolve(CODE).outcome is Outcome.FAILED
    assert conn.execute("SELECT COUNT(*) FROM dc_invites").fetchone()[0] == 0
    assert _lookup(conn, api).resolve(CODE).outcome is Outcome.SERVER


def test_the_box_caps_its_own_lookups(conn):
    clock = Clock()
    api = FakeApi(*[_Answer(404, b"{}") for _ in range(config.LOOKUP_CAP + 1)])
    for n in range(config.LOOKUP_CAP):
        assert _lookup(conn, api, clock).resolve(InviteCode(f"code{n}")).outcome is Outcome.UNKNOWN
    capped = _lookup(conn, api, clock).resolve(InviteCode("onemore"))
    assert capped.outcome is Outcome.FAILED and "cap" in capped.detail
    assert len(api.asked) == config.LOOKUP_CAP

    clock.moment = NOW + config.LOOKUP_CAP_WINDOW + timedelta(seconds=1)
    assert _lookup(conn, api, clock).resolve(InviteCode("onemore")).outcome is Outcome.UNKNOWN


def test_the_cap_counts_only_its_window(conn):
    cap = LookupCap(conn, limit=2, window=timedelta(minutes=10))
    assert cap.take(NOW) and cap.take(NOW + timedelta(minutes=5))
    assert not cap.take(NOW + timedelta(minutes=9))
    assert cap.take(NOW + timedelta(minutes=10, seconds=1))


# ---- the guild preview ----

def test_the_preview_names_a_server_with_the_bot_token(conn):
    stored_secrets.set_secret(conn, config.BOT_TOKEN_SETTING, BOT_TOKEN)
    api = FakeApi(_Answer(200, _preview_answer()))
    server = GuildPreview(conn, api, now=Clock()).name(SERVER)
    assert (server.server_id, server.name, server.age_restricted) == (SERVER, "Example Server", None)
    assert api.asked == [(f"/guilds/{SERVER}/preview", {"Authorization": f"Bot {BOT_TOKEN}"})]
    assert conn.execute("SELECT name FROM dc_servers").fetchone()[0] == "Example Server"


def test_a_preview_keeps_an_age_mark_an_invite_gave(conn):
    stored_secrets.set_secret(conn, config.BOT_TOKEN_SETTING, BOT_TOKEN)
    _lookup(conn, FakeApi(_Answer(200, _invite_answer(nsfw_level=3)))).resolve(CODE)
    GuildPreview(conn, FakeApi(_Answer(200, _preview_answer())), now=Clock()).name(SERVER)
    assert tuple(conn.execute("SELECT icon, age_restricted FROM dc_servers").fetchone()) == ("c3d4", 1)


def test_no_token_means_no_preview_and_nothing_asked(conn):
    api = FakeApi()
    assert GuildPreview(conn, api, now=Clock()).name(SERVER) is None
    assert api.asked == []


@pytest.mark.parametrize("answer", [
    _Answer(404, b'{"message": "Unknown Guild", "code": 10004}'),
    _Answer(401, b"{}"),
    LookupFailed("could not reach Discord (URLError)"),
], ids=["no preview", "token refused", "unreachable"])
def test_a_server_with_no_preview_is_shown_by_its_id(conn, answer):
    stored_secrets.set_secret(conn, config.BOT_TOKEN_SETTING, BOT_TOKEN)
    assert GuildPreview(conn, FakeApi(answer), now=Clock()).name(SERVER) is None
    assert conn.execute("SELECT COUNT(*) FROM dc_servers").fetchone()[0] == 0


def test_an_id_that_is_not_one_is_never_sent(conn):
    stored_secrets.set_secret(conn, config.BOT_TOKEN_SETTING, BOT_TOKEN)
    api = FakeApi()
    assert GuildPreview(conn, api, now=Clock()).name("../users/@me") is None
    assert api.asked == []


# ---- the background resolver ----

def test_the_resolver_runs_one_lookup_per_code_at_a_time_and_says_nothing_of_the_code(conn, capsys):
    pending = []
    resolved = []

    class Lookup:
        def __init__(self, _conn):
            pass

        def resolve(self, code):
            resolved.append(code.value)
            raise RuntimeError(f"boom {code.value}")

    resolver = BackgroundResolver(connect=lambda: db.get_conn(), lookup=Lookup, start=pending.append)
    resolver.start(CODE)
    resolver.start(CODE)
    assert len(pending) == 1

    pending.pop()()
    assert resolved == [CODE.value]
    err = capsys.readouterr().err
    assert "ab…" in err and CODE.value not in err

    resolver.start(CODE)
    assert len(pending) == 1


def test_an_error_whose_body_cannot_be_read_keeps_its_status():
    class Reset(io.BytesIO):
        def read(self, *_args):
            raise ConnectionResetError("reset")

    def refuse(request, timeout=None):
        raise HTTPError(request.full_url, 404, "Not Found", {}, Reset())

    api = DiscordApi()
    api._opener.open = refuse

    assert api.get("/invites/abc").status == 404


def test_the_api_ignores_environment_proxies_and_redirects(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://192.168.1.200:3128")
    handlers = DiscordApi()._opener.handlers
    assert any(type(handler).__name__ == "_NoRedirect" for handler in handlers)
    # urllib's ProxyHandler adds an `https_open` of its own for each proxy it uses.
    assert not any("https_open" in vars(handler) for handler in handlers)
