"""Alerts on the children's devices API (internal #265, the internal design notes)."""
from __future__ import annotations

from flask import jsonify

import db
from services import devices as devices_service
from services import users as users_service
from services.kids_alerts import AlertSwitches, DeviceAlerts
from services.result import Notice
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/settings/kids-alerts")
    def get_kids_alerts():
        return jsonify(AlertSwitches(context.conn()).view())

    @bp.put("/settings/kids-alerts")
    def put_kids_alerts():
        body = payload.json_body()
        notice = AlertSwitches(context.conn()).update(
            body.flag("enabled"), body.choice("text", AlertSwitches.TEXTS, AlertSwitches.TEXT_TITLE),
            sorted(body.id_set("people")),
        )
        return responses.notice(notice)

    @bp.put("/users/<int:user_id>/kids-alerts")
    def put_user_kids_alerts(user_id: int):
        on = payload.json_body().flag("on")
        conn = context.conn()
        users_service.require_user(conn, user_id)

        with db.transaction(conn):
            AlertSwitches(conn).set_person(user_id, on)

        if on:
            return responses.notice(Notice("kids_alerts.person_on", "Alerts are on for this person."))

        return responses.notice(Notice("kids_alerts.person_off",
                                       "Alerts are off for this person, and their devices' alerts were removed."))

    @bp.delete("/devices/<int:device_id>/alerts/<int:subscription_id>")
    def delete_device_alerts(device_id: int, subscription_id: int):
        conn = context.conn()
        devices_service.device_or_404(conn, device_id)
        return responses.notice(DeviceAlerts(conn, device_id).delete(subscription_id))
