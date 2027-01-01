"""Domains API (the internal planning notes)."""
from __future__ import annotations

from flask import Response, jsonify, request

from services import domains, filters, pagination
from services.sites import SitesList
from webapi import context, payload, responses

MODE_CHOICES = ("splice", "bump", "trusted")
# ?only=rules: without the Always Allow entries.
ONLY_RULES = "rules"


def register(bp) -> None:
    @bp.get("/domains")
    def list_domains():
        conn = context.conn()
        target = filters.resolve_target_filter(conn, request.args)
        page, per_page = pagination.parse_pagination(
            request.args, default_per_page=pagination.DEFAULT_LIST_PAGE_SIZE,
            options=pagination.LIST_PAGE_SIZE_OPTIONS,
        )
        sites = SitesList(conn, target, (request.args.get("q") or "").strip())
        result = sites.view(page, per_page, rules_only=request.args.get("only") == ONLY_RULES)
        return responses.paginated(
            result["items"], result["page"],
            filter=target.to_json() if target else None, any_exist=result["any_exist"],
            any_rules=result["any_rules"],
        )

    @bp.post("/domains")
    def create_domain():
        body = payload.json_body()
        # 500 at the JSON layer, so the service's own 200-character rule
        # answers with the legacy message.
        notice = domains.add_domain(
            context.conn(),
            pattern=body.text("pattern", max_len=500), is_regex=body.flag("is_regex"),
            mode=body.choice("mode", MODE_CHOICES, default="splice"),
            note=body.text("note", max_len=500), access=body.access(),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/domains/<int:domain_id>")
    def delete_domain(domain_id: int):
        return responses.notice(domains.delete_domain(context.conn(), domain_id))

    @bp.post("/domains/bulk-delete")
    def bulk_delete():
        return responses.notice(domains.bulk_delete(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/domains/bulk-access")
    def bulk_access():
        body = payload.json_body()
        return responses.notice(domains.bulk_update_access(context.conn(), body.id_set("ids"), body.access()))

    @bp.get("/domains/export.csv")
    def export_domains():
        return Response(
            domains.export_csv(context.conn()), mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=domains.csv"},
        )

    @bp.post("/domains/approve-page")
    def approve_page():
        body = payload.json_body()
        notice = domains.approve_page(
            context.conn(), body.integer("user_id"), body.text("url", required=True, max_len=2000),
            new_rule=body.flag("new_rule"),
        )
        return responses.notice(notice, status=201)

    @bp.get("/domains/<int:domain_id>")
    def get_domain(domain_id: int):
        return jsonify(domains.domain_detail(context.conn(), domain_id))

    @bp.patch("/domains/<int:domain_id>")
    def patch_domain(domain_id: int):
        body = payload.json_body()
        conn = context.conn()
        domains.domain_detail(conn, domain_id)  # 404 for an unknown id
        notice = domains.update_domain(conn, domain_id, body.text("mode", max_len=20), body.text("note", max_len=500))
        return responses.notice(notice)

    @bp.put("/domains/<int:domain_id>/access")
    def put_access(domain_id: int):
        body = payload.json_body()
        conn = context.conn()
        domains.domain_detail(conn, domain_id)
        return responses.notice(domains.update_access(conn, domain_id, body.access()))

    @bp.post("/domains/<int:domain_id>/paths")
    def add_path(domain_id: int):
        body = payload.json_body()
        return responses.notice(domains.add_path(context.conn(), domain_id, body.text("path", max_len=2000)),
                                status=201)

    @bp.delete("/domain-paths/<int:path_id>")
    def delete_path(path_id: int):
        notice, _domain_id = domains.delete_path(context.conn(), path_id)
        return responses.notice(notice)
