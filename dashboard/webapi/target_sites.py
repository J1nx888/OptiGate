"""The sites a person or a group can open, on their own pages, and taking them
off one."""
from __future__ import annotations

from flask import request

from services import pagination
from services.target_sites import NAMED, WHO, TargetSites
from webapi import context, responses
from webapi.errors import ApiError


def _page(kind: str, target_id: int):
    page, per_page = pagination.parse_pagination(
        request.args, default_per_page=pagination.DEFAULT_LIST_PAGE_SIZE,
        options=pagination.LIST_PAGE_SIZE_OPTIONS,
    )
    who = request.args.get("who", NAMED)
    if who not in WHO:
        raise ApiError(400, "validation.invalid", f"who must be one of: {', '.join(WHO)}.", field="who")
    rows, info = TargetSites(context.conn(), kind, target_id).page(page, per_page, who)
    return responses.paginated(rows, info)


def _remove(kind: str, target_id: int, domain_id: int):
    return responses.notice(TargetSites(context.conn(), kind, target_id).remove(domain_id))


def register(bp) -> None:
    @bp.get("/users/<int:user_id>/domains")
    def get_user_domains(user_id: int):
        return _page("user", user_id)

    @bp.delete("/users/<int:user_id>/domains/<int:domain_id>")
    def remove_user_domain(user_id: int, domain_id: int):
        return _remove("user", user_id, domain_id)

    @bp.get("/groups/<int:group_id>/domains")
    def get_group_domains(group_id: int):
        return _page("group", group_id)

    @bp.delete("/groups/<int:group_id>/domains/<int:domain_id>")
    def remove_group_domain(group_id: int, domain_id: int):
        return _remove("group", group_id, domain_id)
