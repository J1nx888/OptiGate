"""The Activity page (the internal planning notes section 3, internal #771)."""
from __future__ import annotations

from flask import jsonify, request

import plain_number
from services import activity, dns_activity, technitium
from services import report as report_service
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/report")
    def report_page():
        conn = context.conn()
        return jsonify(activity.activity_view(conn, report_service.ReportFilters.from_args(conn, request.args)))

    @bp.get("/report/times")
    def report_times():
        # Each time one of the page's rows stands for, under the same filters.
        conn = context.conn()
        f = report_service.ReportFilters.from_args(conn, request.args)
        return jsonify(activity.SiteGroups(conn, f).times(plain_number.parse(request.args.get("log_id"))))

    @bp.get("/report/dns-activity")
    def report_dns_activity():
        # The page's own filters; this part refreshes on its own (internal #500).
        conn = context.conn()
        f = report_service.ReportFilters.from_args(conn, request.args)
        return jsonify(dns_activity.report_view(conn, f, technitium.TechnitiumEndpoint().client()))

    @bp.post("/report/dns-cache/clear")
    def report_dns_cache_clear():
        payload.json_body()
        return responses.notice(dns_activity.clear_cache(technitium.TechnitiumEndpoint().client()))

    @bp.post("/report/approve")
    def report_approve():
        body = payload.json_body()
        outcome = report_service.approve(
            context.conn(), body.integer("log_id"), body.text("scope", max_len=20, default="user"),
            body.text("widen_to", max_len=253),
        )
        if isinstance(outcome, report_service.ReviewPath):
            return jsonify({"outcome": "review_path", "domain_id": outcome.domain_id,
                            "prefill_path": outcome.prefill_path})
        if isinstance(outcome, report_service.ConfirmWiden):
            return jsonify({"outcome": "confirm_widen", "host": outcome.host, "parent": outcome.parent,
                            "categories": outcome.categories, "label": outcome.label,
                            "label_kind": outcome.label_kind})
        if isinstance(outcome, report_service.InAllowlistGroup):
            return jsonify({"outcome": "in_allowlist_group", "group_id": outcome.group_id,
                            "notice": outcome.notice.to_json()})
        return jsonify({"outcome": "approved", "notice": outcome.notice.to_json()})

    @bp.post("/report/dismiss")
    def report_dismiss():
        body = payload.json_body()
        return responses.notice(report_service.dismiss_request(context.conn(), body.integer("log_id")))
