"""Integrations > YouTube API (the internal planning notes)."""
from __future__ import annotations

from flask import jsonify

from services import youtube
from services.result import ServiceError
from webapi import context, payload, responses


def _ids(body: payload.Body, name: str) -> list[str]:
    value = body.raw(name)
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 500 or not all(isinstance(v, str) and len(v) <= 64 for v in value):
        raise ServiceError("youtube.approvals.bad_ids", "That isn't a list of approvals.", field=name)
    return value


def _content(body: payload.Body) -> str | None:
    """The optional "content" of a channel approval: videos, both or shorts."""
    if body.raw("content") is None:
        return None

    return body.choice("content", tuple(youtube.CHANNEL_CONTENT))


def register(bp) -> None:
    @bp.get("/integrations/youtube")
    def youtube_view():
        return jsonify(youtube.view(context.conn()))

    @bp.put("/integrations/youtube/categories")
    def youtube_categories():
        body = payload.json_body()
        return responses.notice(youtube.set_categories(context.conn(), body.id_set("unticked")))

    @bp.get("/integrations/youtube/usage")
    def youtube_usage():
        return jsonify(youtube.usage(context.conn()))

    @bp.put("/integrations/youtube/api-key")
    def youtube_set_key():
        body = payload.json_body()
        return responses.notice(youtube.set_api_key(context.conn(), body.text("api_key", required=True, max_len=100)))

    @bp.delete("/integrations/youtube/api-key")
    def youtube_clear_key():
        return responses.notice(youtube.clear_api_key(context.conn()))

    @bp.put("/integrations/youtube/settings")
    def youtube_settings():
        body = payload.json_body()
        values = {name: body.integer(name) for name in youtube.SETTING_FIELDS}
        return responses.notice(youtube.update_settings(context.conn(), values))

    @bp.put("/integrations/youtube/enabled")
    def youtube_set_enabled():
        body = payload.json_body()
        return responses.notice(youtube.set_enabled(context.conn(), body.flag("enabled")))

    @bp.put("/integrations/youtube/people/<int:user_id>")
    def youtube_person(user_id: int):
        body = payload.json_body()
        return responses.notice(youtube.update_person(
            context.conn(), user_id, enabled=body.flag("enabled"),
            include_shorts=body.flag("include_shorts"), search_enabled=body.flag("search_enabled"),
            search_daily_limit=body.integer("search_daily_limit", minimum=0),
        ))

    @bp.post("/integrations/youtube/people/<int:user_id>/search-bonus")
    def youtube_search_bonus(user_id: int):
        body = payload.json_body()
        return responses.notice(youtube.add_search_bonus(context.conn(), user_id, body.integer("extra", minimum=1)))

    @bp.post("/integrations/youtube/channels")
    def youtube_add_channel():
        body = payload.json_body()
        live = None if body.raw("include_live") is None else body.flag("include_live")
        notice = youtube.add_channel(
            context.conn(), body.text("channel", required=True, max_len=300), body.access(), _content(body), live,
        )
        return responses.notice(notice, status=201)

    @bp.put("/integrations/youtube/channels/<channel_id>/access")
    def youtube_channel_access(channel_id: str):
        body = payload.json_body()
        return responses.notice(youtube.set_channel_access(context.conn(), channel_id, body.access()))

    @bp.put("/integrations/youtube/channels/<channel_id>/content")
    def youtube_channel_content(channel_id: str):
        body = payload.json_body()
        return responses.notice(youtube.set_channel_content(
            context.conn(), channel_id, body.choice("content", tuple(youtube.CHANNEL_CONTENT))))

    @bp.put("/integrations/youtube/channels/<channel_id>/live")
    def youtube_channel_live(channel_id: str):
        # Who the live streams are on for (internal #310); nobody = off.
        body = payload.json_body()
        return responses.notice(youtube.set_channel_live(context.conn(), channel_id, body.access()))

    @bp.put("/integrations/youtube/people/<int:user_id>/live/<channel_id>")
    def youtube_person_live(user_id: int, channel_id: str):
        body = payload.json_body()
        return responses.notice(youtube.set_person_live(context.conn(), user_id, channel_id, body.flag("on")))

    @bp.delete("/integrations/youtube/channels/<channel_id>")
    def youtube_remove_channel(channel_id: str):
        return responses.notice(youtube.remove_channel(context.conn(), channel_id))

    @bp.post("/integrations/youtube/videos")
    def youtube_add_video():
        body = payload.json_body()
        notice = youtube.add_video(context.conn(), body.text("video", required=True, max_len=300), body.access())
        return responses.notice(notice, status=201)

    @bp.put("/integrations/youtube/videos/<video_id>/access")
    def youtube_video_access(video_id: str):
        body = payload.json_body()
        return responses.notice(youtube.set_video_access(context.conn(), video_id, body.access()))

    @bp.delete("/integrations/youtube/videos/<video_id>")
    def youtube_remove_video(video_id: str):
        return responses.notice(youtube.remove_video(context.conn(), video_id))

    @bp.post("/integrations/youtube/approvals/remove")
    def youtube_remove_approvals():
        body = payload.json_body()
        return responses.notice(youtube.remove_approvals(
            context.conn(), channel_ids=_ids(body, "channel_ids"), video_ids=_ids(body, "video_ids"),
            everything=body.flag("all"),
        ))

    @bp.post("/integrations/youtube/unwatched/keep")
    def youtube_keep_unwatched():
        body = payload.json_body()
        return responses.notice(youtube.keep_unwatched(
            context.conn(), body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=64),
        ))

    @bp.post("/integrations/youtube/blocked")
    def youtube_block():
        body = payload.json_body()
        notice = youtube.block(context.conn(), body.choice("kind", ("video", "channel")),
                               body.text("target", required=True, max_len=300))
        return responses.notice(notice, status=201)

    @bp.delete("/integrations/youtube/blocked/<kind>/<target_id>")
    def youtube_unblock(kind: str, target_id: str):
        return responses.notice(youtube.unblock(context.conn(), kind, target_id))

    @bp.post("/integrations/youtube/requests/<int:request_id>/decision")
    def youtube_decide(request_id: int):
        body = payload.json_body()
        action = body.choice("action", ("approve_video", "approve_channel", "approve_live", "decline"))
        access = body.access() if body.raw("access") is not None else None
        return responses.notice(youtube.decide_request(
            context.conn(), request_id, action, note=body.text("note", max_len=300), access=access,
            content=_content(body),
        ))

    @bp.post("/integrations/youtube/sync")
    def youtube_sync():
        return responses.notice(youtube.request_sync(context.conn()))
