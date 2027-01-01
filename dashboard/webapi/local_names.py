"""Local DNS names API (Settings -> Network, docs/dashboard/api.md)."""
from __future__ import annotations

from flask import jsonify

from services import local_names
from webapi import context, payload, responses

_NAME_MAX_LENGTH = 255
_NOTE_MAX_LENGTH = 200


def register(bp) -> None:
    @bp.get("/local-names")
    def local_names_list():
        return jsonify(local_names.LocalNames(context.conn()).view())

    @bp.post("/local-names")
    def local_names_add():
        body = payload.json_body()
        notice = local_names.LocalNames(context.conn()).add(
            body.text("name", required=True, max_len=_NAME_MAX_LENGTH),
            body.text("answer", required=True, max_len=_NAME_MAX_LENGTH), body.text("note", max_len=_NOTE_MAX_LENGTH),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/local-names/<int:name_id>")
    def local_names_delete(name_id: int):
        return responses.notice(local_names.LocalNames(context.conn()).delete(name_id))
