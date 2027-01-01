"""Admin phones API (internal #247, the internal design notes): the
Admin phones card on Integrations > Away from home. Which of these work
from away from home is in webapi/remote_policy.py: adding a phone, a new
QR code and turning the switch on are at home only; removing phones and
turning the switch off work anywhere."""
from __future__ import annotations

from flask import jsonify

from services.admin_phones import AdminPhones
from services.result import Notice
from webapi import context, payload, responses

# The configuration is in the same response, shown once.
_QR_READY = Notice("admin_phones.qr_ready", "Scan the code on the phone now. It won't be shown again.")


def register(bp) -> None:
    @bp.get("/admin-phones")
    def get_admin_phones():
        return jsonify(AdminPhones(context.conn()).view())

    @bp.post("/admin-phones/on")
    def post_admin_phones_on():
        payload.json_body()
        return responses.notice(AdminPhones(context.conn()).turn_on())

    @bp.post("/admin-phones/off")
    def post_admin_phones_off():
        payload.json_body()
        return responses.notice(AdminPhones(context.conn()).turn_off())

    @bp.post("/admin-phones")
    def post_admin_phone():
        body = payload.json_body()
        return responses.notice(_QR_READY, 201, **AdminPhones(context.conn()).add(body.text("name", max_len=200)))

    @bp.post("/admin-phones/<int:peer_id>/new-qr")
    def post_admin_phone_new_qr(peer_id: int):
        payload.json_body()
        return responses.notice(_QR_READY, **AdminPhones(context.conn()).new_qr(peer_id))

    @bp.delete("/admin-phones/<int:peer_id>")
    def delete_admin_phone(peer_id: int):
        return responses.notice(AdminPhones(context.conn()).remove(peer_id))

    @bp.delete("/admin-phones")
    def delete_admin_phones():
        return responses.notice(AdminPhones(context.conn()).remove_all())
