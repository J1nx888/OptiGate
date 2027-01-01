"""Connect Discord on the Kids Dashboard (internal #140 step B6; design
"Servers already joined (O3)"). Routes under dashboard/kids_page.py's
blueprint, whose guards and connection they use; the work is in
accounts.py.

  GET /kids/api/v1/discord/account    whether this device's person can
                                      connect, and the account they did
  GET /kids/api/v1/discord/connect    sends the browser to Discord's
                                      consent screen
  GET /kids/api/v1/discord/connected  where Discord sends it back (the
                                      application's redirect address)

Both redirects end on the Kids Dashboard with `?discord=` and one word,
never the code or the state. Nothing of either is logged.
"""
from __future__ import annotations

import logging

import integration_registry as registry
import kids_page
from flask import jsonify, redirect, request
from services.timefmt import iso_utc

from og_integrations.discord.accounts import API_PREFIX, CALLBACK_PATH, CONNECT_PATH, AccountRefused, Accounts, \
    ConnectStates
from og_integrations.discord.admin import KEY
from og_integrations.discord.lookup import LookupFailed, UtcTime

log = logging.getLogger("discord.kids")

KIDS_PAGE = "/kids"
# How a connect ended, for the Kids Dashboard's wording.
CONNECTED = "connected"
DECLINED = "declined"
FAILED = "failed"
UNAVAILABLE = "unavailable"
BUSY = "busy"
_MAX_PARAM = 512


def _back(outcome: str):
    return kids_page.harden(redirect(f"{KIDS_PAGE}?discord={outcome}", code=302))


def _person_can_connect(conn, accounts: Accounts, user_id: int | None) -> bool:
    return user_id is not None and registry.enabled_for_user(conn, KEY, user_id) and accounts.app.ready


def register(bp) -> None:
    @bp.get(API_PREFIX + "/account")
    def discord_kids_account():
        conn = kids_page.request_conn()
        user_id = kids_page.request_device().user_id
        accounts = Accounts(conn)
        account = accounts.get(user_id) if user_id is not None else None
        return kids_page.harden(jsonify({
            "available": _person_can_connect(conn, accounts, user_id),
            "account": None if account is None else {
                "name": account["discord_name"],
                "connected_at": iso_utc(account["connected_at"]),
                "checked_at": iso_utc(account["checked_at"]),
                "reconnect_needed": bool(account["reconnect_needed"]),
            },
        }))

    @bp.get(CONNECT_PATH)
    def discord_kids_connect():
        conn = kids_page.request_conn()
        device = kids_page.request_device()
        accounts = Accounts(conn)
        if not _person_can_connect(conn, accounts, device.user_id):
            return _back(UNAVAILABLE)

        state = ConnectStates(conn).start(device.user_id, device.row["id"], UtcTime.now())
        if state is None:
            return _back(BUSY)
        return kids_page.harden(redirect(accounts.app.authorize_url(state), code=302))

    @bp.get(CALLBACK_PATH)
    def discord_kids_connected():
        conn = kids_page.request_conn()
        device = kids_page.request_device()
        state = request.args.get("state", "")[:_MAX_PARAM]
        code = request.args.get("code", "")[:_MAX_PARAM]
        now = UtcTime.now()

        user_id = ConnectStates(conn).finish(state, device.row["id"], now) if state else None
        if user_id is None or user_id != device.user_id:
            return _back(FAILED)
        if request.args.get("error") or not code:
            return _back(DECLINED)

        accounts = Accounts(conn)
        if not _person_can_connect(conn, accounts, user_id):
            return _back(UNAVAILABLE)
        try:
            accounts.connect(user_id, code, now)
        except (AccountRefused, LookupFailed) as exc:
            log.info("Discord connect failed (%s)", type(exc).__name__)
            return _back(FAILED)
        return _back(CONNECTED)
