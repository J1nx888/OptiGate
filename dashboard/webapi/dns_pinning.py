"""DNS-pinned connections' blocking API (internal #134 phase 2): the device and
person switches, and the allow-list (Domains -> Advanced)."""
from __future__ import annotations

from flask import jsonify, request

from services.dns_pinning import NOTE_MAX_LENGTH, PinBlocking
from webapi import context, payload, responses

_CIDR_MAX_LENGTH = 50


def register(bp) -> None:
    @bp.put("/devices/<int:device_id>/dns-pinning")
    def put_device_dns_pinning(device_id: int):
        body = payload.json_body()
        return responses.notice(PinBlocking(context.conn()).set_device(device_id, body.flag("enforce", required=True)))

    @bp.put("/users/<int:user_id>/dns-pinning")
    def put_user_dns_pinning(user_id: int):
        body = payload.json_body()
        return responses.notice(PinBlocking(context.conn()).set_user(user_id, body.flag("enforce", required=True)))

    @bp.get("/dns-pinning/expected")
    def get_dns_pinning_expected():
        return jsonify(PinBlocking(context.conn()).expected_view())

    @bp.post("/dns-pinning/expected")
    def post_dns_pinning_expected():
        body = payload.json_body()
        notice = PinBlocking(context.conn()).add_expected(
            body.text("cidr", required=True, max_len=_CIDR_MAX_LENGTH), body.text("note", max_len=NOTE_MAX_LENGTH))
        return responses.notice(notice, status=201)

    @bp.delete("/dns-pinning/expected")
    def delete_dns_pinning_expected():
        # ?cidr=23.246.0.0/18: a network has a "/", so it isn't a path part.
        cidr = (request.args.get("cidr") or "")[:_CIDR_MAX_LENGTH]
        return responses.notice(PinBlocking(context.conn()).remove_expected(cidr))
