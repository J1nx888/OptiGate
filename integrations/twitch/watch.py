"""The Watch page's Twitch routes (internal #152 steps B8, B9;
dashboard/watch_page.py loads register() from every integration folder).
The work is in kids.py, broadcast_kids.py, search.py and
player_script.py.

  GET  .../twitch/player.js                      OptiGate's copy of Twitch's embed script
  GET  .../twitch/channels                       the viewer's approved channels
  GET  .../twitch/channels/<channel_id>          one channel's decision (the page's poll)
  GET  .../twitch/channels/<channel_id>/broadcasts  its past broadcasts (internal #332)
  GET  .../twitch/broadcasts/<video_id>          one past broadcast's decision (the page's poll)
  POST .../twitch/broadcasts/<video_id>/wont-play  the player never started it
  GET  .../twitch/search                         what the search box can do now
  POST .../twitch/search                         search for channels
  POST .../twitch/requests                       ask for one stream, a channel search showed, or
                                                 one past broadcast
  POST .../twitch/requests/broadcasts            ask for several past broadcasts as one request
  GET  .../twitch/requests                       the viewer's requests
  POST .../twitch/requests/<id>/cancel|dismiss, .../requests/dismiss-answered
  POST .../twitch/events                         the watch log

The script needs no viewer: it is the same for everyone, like YouTube's
copies, but only while Twitch is switched on for the household: off, it
is fetched from nobody and stored nowhere (internal #463). Everything else is
for a device Twitch is on for (kids.require).
"""
from __future__ import annotations

import integration_registry as registry
import watch_page
from flask import Response, request
from webapi import payload

from og_integrations.twitch import broadcast_admin, broadcast_kids, kids, search
from og_integrations.twitch.player_script import PlayerScript

PATH = "/twitch"


def register(bp) -> None:
    prefix = watch_page.API_PREFIX + PATH

    def conn():
        return watch_page.request_conn()

    def viewer():
        return kids.require(conn(), watch_page.request_viewer())

    @bp.get(prefix + "/player.js")
    def twitch_player_script():
        if not registry.enabled(conn(), kids.KEY):
            return Response("Twitch is off.", 404,
                            {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"})
        body = PlayerScript(conn()).body()
        if body is None:
            return Response("Twitch's player couldn't be fetched.", 503,
                            {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"})
        return Response(body, 200, {"Content-Type": "text/javascript; charset=utf-8", "Cache-Control": "no-cache",
                                    "X-Content-Type-Options": "nosniff"})

    @bp.get(prefix + "/channels")
    def twitch_channels():
        return watch_page.json_response(kids.channels(conn(), viewer()))

    @bp.get(prefix + "/channels/<channel_id>")
    def twitch_channel(channel_id: str):
        return watch_page.json_response(kids.channel(conn(), viewer(), channel_id))

    @bp.get(prefix + "/channels/<channel_id>/broadcasts")
    def twitch_channel_broadcasts(channel_id: str):
        return watch_page.json_response(broadcast_kids.broadcasts(conn(), viewer(), channel_id))

    @bp.get(prefix + "/broadcasts/<video_id>")
    def twitch_broadcast(video_id: str):
        return watch_page.json_response(broadcast_kids.broadcast(conn(), viewer(), video_id))

    @bp.post(prefix + "/broadcasts/<video_id>/wont-play")
    def twitch_broadcast_wont_play(video_id: str):
        payload.json_body()
        broadcast_kids.report_wont_play(conn(), viewer(), video_id)
        return watch_page.json_response({"ok": True})

    @bp.get(prefix + "/requests")
    def twitch_requests():
        return watch_page.json_response({"items": kids.list_requests(conn(), viewer())})

    @bp.get(prefix + "/search")
    def twitch_search_state():
        return watch_page.json_response({"search": search.state(conn(), viewer())})

    @bp.post(prefix + "/search")
    def twitch_search():
        body = payload.json_body()
        q = body.text("q", required=True, max_len=search.MAX_QUERY_LEN)
        return watch_page.json_response(search.search(conn(), viewer(), q, ip=request.remote_addr))

    @bp.post(prefix + "/requests")
    def twitch_ask():
        body = payload.json_body()
        kind = body.choice("kind", ("stream", "channel", "broadcast"))
        if kind == "broadcast":
            notice = broadcast_kids.ask_for_broadcast(conn(), viewer(),
                                                      body.text("video_id", required=True, max_len=20))
        else:
            channel_id = body.text("channel_id", required=True, max_len=20)
            ask = kids.ask_for_stream if kind == "stream" else search.ask_for_channel
            notice = ask(conn(), viewer(), channel_id)
        return watch_page.json_response({"notice": notice.to_json()}, 201)

    @bp.post(prefix + "/requests/broadcasts")
    def twitch_ask_broadcasts():
        body = payload.json_body()
        notice = broadcast_kids.ask_for_broadcasts(conn(), viewer(),
                                                   body.text_list("video_ids", max_items=broadcast_admin.MAX_BATCH))
        return watch_page.json_response({"notice": notice.to_json()}, 201)

    @bp.post(prefix + "/requests/<int:request_id>/cancel")
    def twitch_cancel_request(request_id: int):
        payload.json_body()
        return watch_page.json_response({"notice": kids.cancel_request(conn(), viewer(), request_id).to_json()})

    @bp.post(prefix + "/requests/<int:request_id>/dismiss")
    def twitch_dismiss_request(request_id: int):
        payload.json_body()
        return watch_page.json_response({"notice": kids.dismiss_request(conn(), viewer(), request_id).to_json()})

    @bp.post(prefix + "/requests/dismiss-answered")
    def twitch_dismiss_answered():
        payload.json_body()
        return watch_page.json_response({"notice": kids.dismiss_answered(conn(), viewer()).to_json()})

    @bp.post(prefix + "/events")
    def twitch_event():
        body = payload.json_body()
        raw = body.raw("position")
        position = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        shown = body.raw("shown")
        kids.record_event(
            conn(), viewer(), body.text("channel_id", required=True, max_len=20),
            body.choice("event", kids.EVENTS), position, shown if isinstance(shown, str) else None,
            ip=request.remote_addr, video_id=body.text("video_id", max_len=20) or None,
        )
        return watch_page.json_response({"ok": True})
