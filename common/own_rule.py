#!/usr/bin/env python3
"""A parent's own rule for a site an integration is using (internal #823).

`domains` holds one row per site. While an integration uses a site the
parent already had a rule for, that rule waits in the row's `own_rule`:
common/site_row.py puts it there and gives it back, and
common/site_grants.py applies it to everyone the integration isn't
switched on for. The site's assignments (user_domains, group_domains,
device_domains) stay where they are, and are the parent's.

Stdlib only: copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

MODES = ("splice", "bump", "trusted")


@dataclass(frozen=True)
class OwnRule:
    mode: str
    is_global: bool
    note: str | None = None
    # The site's page rules, which only a bump-mode rule uses.
    paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"unknown mode: {self.mode!r}")
        if not isinstance(self.is_global, bool):
            raise ValueError(f"not a yes or no: {self.is_global!r}")
        if not isinstance(self.note, (str, type(None))):
            raise ValueError("a note that isn't text")
        if not all(isinstance(path, str) for path in self.paths):
            raise ValueError("a page rule that isn't text")

    @classmethod
    def from_json(cls, text: str) -> OwnRule:
        """Raises ValueError for anything to_json() didn't write."""
        fields = json.loads(text)
        try:
            return cls(**{**fields, "paths": tuple(fields["paths"])})
        except (TypeError, KeyError) as exc:
            raise ValueError(f"not a rule: {exc!r}") from exc

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @property
    def opens_for_everyone(self) -> bool:
        """A trusted site is never denied."""
        return self.is_global or self.mode == "trusted"
