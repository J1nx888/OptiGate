"""Global Always Allow API: entries and their groups
(the internal planning notes)."""
from __future__ import annotations

from flask import jsonify

from services import allowlist
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/allowlist")
    def list_group_names():
        return jsonify({"group_names": allowlist.group_names(context.conn())})

    @bp.post("/allowlist")
    def create_entry():
        body = payload.json_body()
        notice = allowlist.add_entry(
            context.conn(), pattern=body.text("pattern", max_len=500), is_regex=body.flag("is_regex"),
            note=body.text("note", max_len=500), group_name=body.text("group", max_len=200), access=body.access(),
        )
        return responses.notice(notice, status=201)

    @bp.get("/allowlist/<int:entry_id>")
    def get_entry(entry_id: int):
        return jsonify(allowlist.entry_detail(context.conn(), entry_id))

    @bp.patch("/allowlist/<int:entry_id>")
    def patch_entry(entry_id: int):
        body = payload.json_body()
        notice = allowlist.update_entry(
            context.conn(), entry_id, pattern=body.text("pattern", max_len=500), is_regex=body.flag("is_regex"),
            note=body.text("note", max_len=500),
        )
        return responses.notice(notice)

    @bp.put("/allowlist/<int:entry_id>/access")
    def put_entry_access(entry_id: int):
        return responses.notice(allowlist.update_entry_access(context.conn(), entry_id, payload.json_body().access()))

    @bp.put("/allowlist/<int:entry_id>/group")
    def put_entry_group(entry_id: int):
        group_id = payload.json_body().integer("group_id")
        return responses.notice(allowlist.put_in_group(context.conn(), entry_id, group_id))

    @bp.delete("/allowlist/<int:entry_id>/group")
    def delete_entry_group(entry_id: int):
        return responses.notice(allowlist.take_out_of_group(context.conn(), entry_id))

    @bp.delete("/allowlist/<int:entry_id>")
    def delete_entry(entry_id: int):
        return responses.notice(allowlist.delete_entry(context.conn(), entry_id))

    @bp.get("/allowlist-groups/<int:group_id>")
    def get_group(group_id: int):
        return jsonify(allowlist.group_detail(context.conn(), group_id))

    @bp.patch("/allowlist-groups/<int:group_id>")
    def patch_group(group_id: int):
        name = payload.json_body().text("name", max_len=200)
        return responses.notice(allowlist.rename_group(context.conn(), group_id, name))

    @bp.put("/allowlist-groups/<int:group_id>/access")
    def put_group_access(group_id: int):
        return responses.notice(allowlist.update_group_access(context.conn(), group_id, payload.json_body().access()))

    @bp.delete("/allowlist-groups/<int:group_id>")
    def delete_group(group_id: int):
        return responses.notice(allowlist.delete_group(context.conn(), group_id))
