"""Rules > "Can they open it?" (internal #771): whether a person can open a site
on each of their devices now, why, and which rule decides it.

The answer is kid_home.SiteCheck's, the one the Kids Dashboard gives for
the same device; this names the rule behind it and says how "Allow for"
would change it. It only reads: a check is no visit, and leaves nothing on
the Report or in any count."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import integration_registry
import matching
import policy_snapshot
import site_policy
from site_grants import SiteGrants
from services import dns_list_check, health, patterns, pauses
from services.dns_explain import ExplainClient
from services.dns_list_check import FilterLists, FilterListsUnavailable, ListBlock
from services.kid_home import STATUS_SIGNING_IN, KidDevice, SiteAddress, SiteCheck, SiteDecision
from services.result import not_found


class NoLists:
    """In place of FilterLists where the DNS App can't be asked: the
    device has no address now, or the App just failed to answer."""

    consulted = False

    def block(self, _host: str) -> ListBlock | None:
        raise FilterListsUnavailable()


@dataclass(frozen=True)
class Rule:
    """The rule behind an answer, for the page's "Open the rule"."""

    kind: str
    id: int | None = None
    # An integration's own page, under /app/.
    path: str | None = None

    SCHEDULE = "schedule"
    CATEGORY = "category"
    SITE = "site"
    PERSON = "person"
    DEVICE = "device"
    HOUSEHOLD = "household"
    FILTERS = "filters"
    INTEGRATION = "integration"

    def to_json(self) -> dict:
        return {"kind": self.kind, "id": self.id, "path": self.path}


class AllowOffer:
    """What "Allow for" would change for one person and site. The page
    does it with the endpoints the Sites list uses, keeping everyone the
    rule already reaches."""

    # Added to the site's own rule, to its Always Allow entry, or to a new one.
    TO_SITE = "site"
    TO_ENTRY = "entry"
    NEW_ENTRY = "new"
    # The entry is in a group, which decides who gets all its sites: opened, not changed.
    IN_GROUP = "group"

    _BY_ALWAYS_ALLOW = frozenset({
        site_policy.KIND_CATEGORY, site_policy.KIND_SCHEDULE, dns_list_check.KIND_SAFETY_FILTER,
    })

    def __init__(self, conn, host: str) -> None:
        self._conn = conn
        self._host = host
        self._policy = policy_snapshot.SHARED.get(conn)

    def for_decision(self, device: KidDevice, decision: SiteDecision) -> dict | None:
        """None where no grant would open the site."""
        if decision.kind == site_policy.KIND_DOMAIN:
            return self._on_its_own_rule(device, self._policy.find_domain(self._host))

        # An integration's decision is made on its own page.
        if decision.kind in self._BY_ALWAYS_ALLOW and decision.integration is None:
            return self._past_a_list(device, decision)

        return None

    def _past_a_list(self, device: KidDevice, decision: SiteDecision) -> dict | None:
        """Past a category, or a filter list."""
        entry = self._category_entry(decision.category_id)

        if entry is None:
            pattern = patterns.pattern_for_host(self._host)
            return None if self._policy.domain_for_pattern(pattern) else self._by_always_allow(device, pattern)

        own = self._policy.domain_for_pattern(entry)

        # The people a site's own rule names are the ones its category entry
        # spares, whatever Always Allow says (internal #45). An integration's row
        # is no such rule (internal #823).
        if own is not None and SiteGrants(self._conn, self._policy).is_the_parents(own):
            return self._on_its_own_rule(device, own)

        return self._by_always_allow(device, entry, decision.category)

    def _category_entry(self, category_id: int | None) -> str | None:
        """The entry an allow has to be for: the DNS policy spares a device
        only where both are the same (internal #44). Over the threshold a category
        gives way to an allow for the host itself, so only an entry for
        exactly that counts."""
        if category_id is None:
            return None

        found = next((
            match["pattern"] for match in matching.find_categories_for_hostname(self._conn, self._host)
            if match["category"]["id"] == category_id and not match["overridden"]
        ), None)

        if found is None or not _is_a_big_category(self._conn, category_id):
            return found

        host = matching.normalize_domain_pattern(patterns.pattern_for_host(self._host))

        return found if matching.normalize_domain_pattern(found) == host else None

    def _on_its_own_rule(self, device: KidDevice, domain) -> dict | None:
        if _integration_of(domain) is not None or self._policy.domain_reason(device.row, domain) is not None:
            return None

        return self._offer(self.TO_SITE, domain["id"], self._display(domain["pattern"]))

    def _by_always_allow(self, device: KidDevice, pattern: str, category: str = "") -> dict | None:
        entry = self._policy.allowlist_for_pattern(pattern)
        shown = self._display(pattern)

        if entry is None:
            # A regular expression is no name to make a new entry of.
            if patterns.pattern_json(pattern)["is_regex"]:
                return None

            return self._offer(self.NEW_ENTRY, None, shown, category)

        if self._policy.allowlist_reason(device.row, entry) is not None:
            return None

        if entry["allowlist_group_id"] is not None:
            return self._offer(self.IN_GROUP, entry["allowlist_group_id"], shown, category)

        return self._offer(self.TO_ENTRY, entry["id"], shown, category)

    @staticmethod
    def _display(pattern: str) -> str:
        return patterns.pattern_json(pattern)["pattern_display"]

    @staticmethod
    def _offer(how: str, item_id: int | None, site: str, category: str = "") -> dict:
        return {"how": how, "id": item_id, "site": site, "category": category}


class PersonSiteCheck:
    """One person's devices, asked about one site."""

    # Why an answer isn't certain.
    UNSURE_NO_ADDRESS = "no_address"
    UNSURE_NO_ANSWER = "no_answer"
    UNSURE_SIGNING_IN = "signing_in"

    def __init__(self, conn, user_id: int | None, now: datetime | None = None) -> None:
        self._conn = conn
        self._person = conn.execute("SELECT id, display_name FROM users WHERE id = ?", (user_id,)).fetchone()

        if self._person is None:
            raise not_found("users.not_found", "That child no longer exists.")

        self._now = now or datetime.now(timezone.utc)
        self._app_failed = False

    def view(self, text: str) -> dict:
        host = SiteAddress(text).host
        offer = AllowOffer(self._conn, host)
        answers: list[dict] = []

        for row in self._conn.execute(
            "SELECT * FROM devices WHERE user_id = ? ORDER BY label COLLATE NOCASE, id", (self._person["id"],)
        ).fetchall():
            device = KidDevice(self._conn, row)
            decision, unsure = self._ask(device, host)
            answer = self._answer(device, host, decision, unsure)
            self._add(answers, device, {**answer, "allow": offer.for_decision(device, decision)})

        return {
            "host": host,
            "person": {"id": self._person["id"], "name": self._person["display_name"]},
            # Nothing is blocked while the controller is down, whatever the rules say.
            "enforced": health.interception_controller_is_up(self._conn),
            "answers": answers,
        }

    @staticmethod
    def _add(answers: list[dict], device: KidDevice, answer: dict) -> None:
        """Devices with the same answer share it."""
        for known in answers:
            if {**known, "devices": []} == {**answer, "devices": []}:
                known["devices"].append(device.name)
                return

        answers.append({**answer, "devices": [device.name]})

    def _ask(self, device: KidDevice, host: str) -> tuple[SiteDecision, str | None]:
        lists, unsure = self._lists_for(device)
        decision = SiteCheck(self._conn, device, self._now, lists).decide(host)

        if decision.category_id is not None and _is_a_big_category(self._conn, decision.category_id):
            decision = self._as_the_app_decides(lists, host, decision)

        if decision.verdict == SiteCheck.UNKNOWN:
            self._app_failed = unsure != self.UNSURE_NO_ADDRESS
            return decision, unsure or self.UNSURE_NO_ANSWER

        if device.status == STATUS_SIGNING_IN and decision.cause_json() is None:
            return decision, self.UNSURE_SIGNING_IN

        return decision, None

    def _lists_for(self, device: KidDevice) -> tuple[FilterLists | NoLists, str | None]:
        # One failure is enough: a parent is waiting on the answer.
        if self._app_failed:
            return NoLists(), self.UNSURE_NO_ANSWER

        address = ExplainClient.address_of(self._conn, device.row["id"])

        if address is None:
            return NoLists(), self.UNSURE_NO_ADDRESS

        return FilterLists(self._conn, address), None

    @staticmethod
    def _as_the_app_decides(lists: FilterLists | NoLists, host: str, decision: SiteDecision) -> SiteDecision:
        try:
            blocked = lists.block(host) is not None
        except FilterListsUnavailable:
            return SiteDecision(SiteCheck.UNKNOWN)

        return decision if blocked else SiteDecision(SiteCheck.ALLOWED)

    def _answer(self, device: KidDevice, host: str, decision: SiteDecision, unsure: str | None) -> dict:
        rule = self._rule(device, host, decision)

        return {
            "devices": [],
            "verdict": decision.verdict,
            "unsure": unsure,
            "cause": decision.cause_json(),
            "until": decision.until,
            "inside": self._inside(device, host) if decision.verdict == SiteCheck.ALLOWED else None,
            "service": decision.integration.name if decision.integration is not None else None,
            "rule": rule.to_json() if rule is not None else None,
        }

    def _inside(self, device: KidDevice, host: str) -> dict | None:
        """What is decided page by page on a site that opens: only the
        pages on its own list, or what an integration lets through."""
        domain = policy_snapshot.SHARED.get(self._conn).find_domain(host)

        if domain is None or domain["mode"] != "bump":
            return None

        integration = _integration_of(domain)

        if integration is not None:
            on = integration_registry.enabled_for_user(self._conn, integration.key, device.user_id)
            return {"pages": None, "service": integration.name} if on else None

        pages = self._conn.execute(
            "SELECT COUNT(*) FROM domain_paths WHERE domain_id = ?", (domain["id"],)
        ).fetchone()[0]

        return {"pages": pages, "service": None}

    def _rule(self, device: KidDevice, host: str, decision: SiteDecision) -> Rule | None:
        if decision.integration is not None:
            return Rule(Rule.INTEGRATION, path=decision.integration.admin_path)
        if decision.kind == SiteCheck.CAUSE_PAUSED:
            return self._pause(device)
        if decision.kind == SiteCheck.CAUSE_NEEDS_CERTIFICATE:
            return Rule(Rule.DEVICE, device.row["id"])
        if decision.schedule_id is not None:
            return Rule(Rule.SCHEDULE, decision.schedule_id)
        if decision.category_id is not None:
            return Rule(Rule.CATEGORY, decision.category_id)
        if decision.kind == dns_list_check.KIND_SAFETY_FILTER:
            return Rule(Rule.FILTERS)

        domain = policy_snapshot.SHARED.get(self._conn).find_domain(host)

        return Rule(Rule.SITE, domain["id"]) if domain is not None else None

    def _pause(self, device: KidDevice) -> Rule:
        """What to open to resume it: the widest pause that holds the device."""
        by = device.pause.by
        if by == pauses.HOUSE:
            return Rule(Rule.HOUSEHOLD)
        if by == pauses.PERSON:
            return Rule(Rule.PERSON, device.user_id)
        return Rule(Rule.DEVICE, device.row["id"])


def _is_a_big_category(conn, category_id: int) -> bool:
    """Whether a category is over the threshold. The DNS App applies those
    as a filter list, which any matching Always Allow entry lifts, so the
    App is the one to ask."""
    size = conn.execute(
        f"SELECT {matching.CATEGORY_DOMAIN_COUNT_SQL} FROM categories c WHERE c.id = ?", (category_id,)
    ).fetchone()[0]

    return size > matching.MAX_SCOPED_CATEGORY_DOMAINS


def _integration_of(domain) -> integration_registry.Integration | None:
    """The integration that decides what opens on a site, or None."""
    if domain["kind"] == integration_registry.CRUNCHYROLL:
        return integration_registry.get(integration_registry.CRUNCHYROLL)

    return SiteGrants.integration(domain)
