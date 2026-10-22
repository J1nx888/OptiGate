"""Categories API (spa/steps/15-page-categories.md)."""
from __future__ import annotations

from flask import Response, jsonify, request

from services import categories, pagination
from webapi import context, payload, responses
from webapi.errors import ApiError

# A pasted list of domains can be long (tens of thousands of lines); still
# bounded well under the global request cap.
MAX_PASTE_CHARS = 1_000_000


def register(bp) -> None:
    @bp.get("/categories")
    def list_categories():
        return jsonify(categories.list_view(context.conn()))

    @bp.get("/categories/lookup")
    def lookup_category_domain():
        domain = (request.args.get("domain") or "").strip()
        if not domain:
            raise ApiError(400, "validation.required", "domain is required.", params={"field": "domain"},
                           field="domain")
        if len(domain) > 253:
            raise ApiError(400, "validation.too_long", "domain is too long (253 characters max).",
                           params={"field": "domain"}, field="domain")
        return jsonify({"domain": domain, "results": categories.lookup(context.conn(), domain)})

    @bp.post("/categories")
    def create_category():
        body = payload.json_body()
        notice = categories.add_category(
            context.conn(), body.text("name", max_len=200), body.text("subscription_url", max_len=2000),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/categories/<int:category_id>")
    def delete_category(category_id: int):
        conn = context.conn()
        categories.category_or_404(conn, category_id)
        return responses.notice(categories.delete_category(conn, category_id))

    @bp.post("/categories/bulk-delete")
    def bulk_delete_categories():
        return responses.notice(categories.bulk_delete(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/categories/bulk-access")
    def bulk_access_categories():
        body = payload.json_body()
        return responses.notice(categories.bulk_access(context.conn(), body.id_set("ids"), body.access()))

    @bp.post("/categories/bulk-sync")
    def bulk_sync_categories():
        return responses.notice(categories.bulk_sync(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/categories/sync-all")
    def sync_all_categories():
        payload.json_body()
        return responses.notice(categories.sync_all(context.conn()))

    @bp.get("/categories/export.csv")
    def export_categories():
        return Response(
            categories.export_csv(context.conn()), mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=categories.csv"},
        )

    @bp.get("/categories/<int:category_id>")
    def get_category(category_id: int):
        return jsonify(categories.detail(context.conn(), category_id))

    @bp.get("/categories/<int:category_id>/domains")
    def list_category_domains(category_id: int):
        conn = context.conn()
        page, per_page = pagination.parse_pagination(
            request.args, default_per_page=pagination.DEFAULT_LIST_PAGE_SIZE,
            options=pagination.LIST_PAGE_SIZE_OPTIONS,
        )
        q = (request.args.get("q") or "").strip()[:200]
        rows, info = categories.domains_page(conn, category_id, q, page, per_page)
        return responses.paginated(rows, info)

    @bp.put("/categories/<int:category_id>/access")
    def put_category_access(category_id: int):
        body = payload.json_body()
        conn = context.conn()
        categories.category_or_404(conn, category_id)
        return responses.notice(categories.update_access(conn, category_id, body.access()))

    @bp.post("/categories/<int:category_id>/schedules")
    def add_category_to_schedule(category_id: int):
        body = payload.json_body()
        return responses.notice(categories.add_to_schedule(context.conn(), category_id, body.integer("schedule_id")))

    @bp.delete("/categories/<int:category_id>/schedules/<int:schedule_id>")
    def remove_category_from_schedule(category_id: int, schedule_id: int):
        return responses.notice(categories.remove_from_schedule(context.conn(), category_id, schedule_id))

    @bp.post("/categories/<int:category_id>/domains")
    def add_category_domain(category_id: int):
        body = payload.json_body()
        # 500 at the JSON layer, so the service's own 200-character rule
        # answers with the legacy message.
        notice = categories.add_domain(context.conn(), category_id, body.text("pattern", max_len=500),
                                       body.flag("is_regex"))
        return responses.notice(notice, status=201)

    @bp.post("/categories/<int:category_id>/domains/bulk")
    def bulk_add_category_domains(category_id: int):
        body = payload.json_body()
        text = body.text("patterns", strip=False, max_len=MAX_PASTE_CHARS)
        return responses.notice(categories.bulk_add_domains(context.conn(), category_id, text), status=201)

    @bp.delete("/category-domains/<int:category_domain_id>")
    def delete_category_domain(category_domain_id: int):
        notice, _category_id = categories.delete_domain(context.conn(), category_domain_id)
        return responses.notice(notice)

    @bp.post("/categories/<int:category_id>/sync")
    def sync_category(category_id: int):
        payload.json_body()
        return responses.notice(categories.sync_now(context.conn(), category_id))

    @bp.put("/categories/<int:category_id>/subscription")
    def put_category_subscription(category_id: int):
        body = payload.json_body()
        return responses.notice(categories.update_subscription(
            context.conn(), category_id, body.text("subscription_url", max_len=2000)))
