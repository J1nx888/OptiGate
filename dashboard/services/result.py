"""Return and error types shared by every service function."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

NoticeLevel = Literal["success", "warning", "error"]


@dataclass(frozen=True)
class Notice:
    """The outcome message of an action. `text` is the legacy English
    wording (shown verbatim by the old pages' flash); `code` + `params` is
    what the SPA translates. `level` "error" reproduces the handful of
    legacy routes that flash in red even though the action ran (e.g. a bulk
    sync where every source failed)."""

    code: str
    text: str
    params: dict[str, str | int] = field(default_factory=dict)
    level: NoticeLevel = "success"
    # A second sentence with its own code, e.g. "Usually takes effect within
    # about a minute." after an Always Allow change (the internal planning notes §2a).
    followup: "Notice | None" = None

    @property
    def full_text(self) -> str:
        """What the legacy flash shows: the text plus every follow-up's."""
        return self.text + (self.followup.full_text if self.followup else "")

    def to_json(self) -> dict:
        body = {"code": self.code, "text": self.text, "params": dict(self.params), "level": self.level}
        if self.followup:
            body["followup"] = self.followup.to_json()
        return body


def chain(main: Notice, followups: list[Notice]) -> Notice:
    """`main` with each follow-up sentence attached in order (a legacy
    message that appended several to one flash)."""
    tail = None
    for part in reversed(followups):
        tail = Notice(part.code, part.text, part.params, part.level, tail)
    return Notice(main.code, main.text, main.params, main.level, tail)


class ServiceError(Exception):
    """A user-facing failure: bad input, a stale selection, a conflict.
    `status` is the HTTP status the API answers with; `field` names the
    request field at fault, so the SPA can highlight it."""

    def __init__(
        self,
        code: str,
        text: str,
        *,
        params: dict[str, str | int] | None = None,
        status: int = 400,
        field: str | None = None,
    ) -> None:
        super().__init__(text)
        self.code = code
        self.text = text
        self.params = params or {}
        self.status = status
        self.field = field


def not_found(code: str, text: str) -> ServiceError:
    """The "that X no longer exists" family. The legacy routes send these
    back to the list page; the API answers 404."""
    return ServiceError(code, text, status=404)
