"""Messages from a parent to the children's phones (internal #532,
the internal design notes): to one phone, to all of a person's phones,
or to every phone the OptiGate app manages, and each one's log. All remote
OK: a parent sends "Time to come home" from wherever they are."""
from __future__ import annotations

from flask import jsonify

from services import devices as devices_service
from services import users as users_service
from services.phone_messages import MAX_SENDER, MAX_TEXT, MessageText, PhoneMessages
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/devices/<int:device_id>/managed/messages")
    def get_device_managed_messages(device_id: int):
        conn = _device(device_id)
        return jsonify({"messages": PhoneMessages(conn).log_for_device(device_id)})

    @bp.post("/devices/<int:device_id>/managed/messages")
    def post_device_managed_message(device_id: int):
        conn = _device(device_id)
        return responses.notice(PhoneMessages(conn).to_device(device_id, _message()), 201)

    @bp.get("/users/<int:user_id>/messages")
    def get_user_messages(user_id: int):
        messages = PhoneMessages(_person(user_id))
        return jsonify({"messages": messages.log_for_person(user_id), "phones": messages.person_reaches(user_id)})

    @bp.post("/users/<int:user_id>/messages")
    def post_user_message(user_id: int):
        conn = _person(user_id)
        return responses.notice(PhoneMessages(conn).to_person(user_id, _message()), 201)

    @bp.get("/managed/messages")
    def get_managed_messages():
        messages = PhoneMessages(context.conn())
        return jsonify({"messages": messages.log_for_everyone(), "phones": messages.everyone_reaches()})

    @bp.post("/managed/messages")
    def post_managed_message():
        return responses.notice(PhoneMessages(context.conn()).to_everyone(_message()), 201)


def _message() -> MessageText:
    body = payload.json_body()
    # A little room over the limits for spaces MessageText strips; it checks the real lengths.
    return MessageText(
        body.text("text", required=True, strip=False, max_len=MAX_TEXT * 2),
        body.text("sender", required=True, max_len=MAX_SENDER * 2),
    )


def _device(device_id: int):
    conn = context.conn()
    devices_service.device_or_404(conn, device_id)
    return conn


def _person(user_id: int):
    conn = context.conn()
    users_service.require_user(conn, user_id)
    return conn
