"""The Report (spa/steps/18-page-report.md section 3)."""
from __future__ import annotations

from flask import jsonify, request

from services import report as report_service
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/report")
    def report_page():
        conn = context.conn()
        return jsonify(report_service.report_view(conn, report_service.ReportFilters.from_args(conn, request.args)))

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
