"""common/service_catalog.py: the blocked-services catalog's checks, how a service's rules become category
entries and answers, the stored catalog and its download. Every catalog here is made up."""
from __future__ import annotations

import json
import logging

import pytest

import db
import service_catalog as sc
from category_fetch import CategoryFetchError
from service_catalog import CatalogError, CatalogService, ServiceCatalog, ServiceCatalogDownload, ServiceCatalogStore, ServiceRule

NOW = "2026-11-21T12:00:00Z"


def _service(service_id="chat", name="Chat", group="social_network", rules=("||chat.example^",)) -> dict:
    return {"id": service_id, "name": name, "group": group, "rules": list(rules), "icon_svg": "<svg/>"}


def _catalog_text(*services: dict) -> str:
    return json.dumps({"groups": [{"id": "social_network"}], "blocked_services": list(services or (_service(),))})


# ---- the download's checks ----

@pytest.mark.parametrize("text", [
    pytest.param("not json", id="not-json"),
    pytest.param("[]", id="not-an-object"),
    pytest.param(json.dumps({"groups": []}), id="no-services"),
    pytest.param(json.dumps({"blocked_services": []}), id="empty-services"),
    pytest.param(json.dumps({"blocked_services": ["chat"]}), id="service-not-an-object"),
    pytest.param(_catalog_text(_service(service_id="Chat!")), id="bad-id"),
    pytest.param(_catalog_text(_service(group="")), id="bad-group"),
    pytest.param(_catalog_text(_service(name="   ")), id="blank-name"),
    pytest.param(_catalog_text(_service(name="x" * (sc.NAME_MAX_LENGTH + 1))), id="long-name"),
    pytest.param(_catalog_text(_service(name="Chat\nApp")), id="unprintable-name"),
    pytest.param(_catalog_text({**_service(), "rules": "||chat.example^"}), id="rules-not-a-list"),
    pytest.param(_catalog_text(_service(rules=[""])), id="empty-rule"),
    pytest.param(_catalog_text(_service(rules=["x" * (sc.MAX_RULE_LENGTH + 1)])), id="long-rule"),
    pytest.param(_catalog_text(_service(rules=["||a.example^"] * (sc.MAX_RULES_PER_SERVICE + 1))), id="too-many-rules"),
    pytest.param(_catalog_text(_service(rules=[7])), id="rule-not-text"),
    pytest.param(_catalog_text(_service(), _service(name="Other")), id="duplicate-id"),
])
def test_parse_refuses_a_catalog_that_fails_a_check(text):
    with pytest.raises(CatalogError):
        ServiceCatalog.parse(text)


def test_parse_refuses_too_many_services_and_too_long_a_text(monkeypatch):
    monkeypatch.setattr(sc, "MAX_SERVICES", 2)
    with pytest.raises(CatalogError):
        ServiceCatalog.parse(_catalog_text(_service("a"), _service("b"), _service("c")))

    monkeypatch.setattr(sc, "MAX_CATALOG_CHARS", 10)
    with pytest.raises(CatalogError):
        ServiceCatalog.parse(_catalog_text())


def test_parse_reads_services_in_id_order_trimmed_and_ignores_other_keys():
    catalog = ServiceCatalog.parse(_catalog_text(
        _service("video", " Video ", "streaming", ["||video.example^"]), _service(),
    ))

    assert [(s.id, s.name, s.group, s.rules) for s in catalog.services] == [
        ("chat", "Chat", "social_network", ("||chat.example^",)),
        ("video", "Video", "streaming", ("||video.example^",)),
    ]


# ---- how a rule becomes an entry ----

@pytest.mark.parametrize("rule, pattern, answer", [
    pytest.param("||chat.example^", r"chat\.example", "block", id="anchored-name"),
    pytest.param("||chat.example", r"chat\.example", "block", id="no-separator"),
    pytest.param("|chat.example^", r"chat\.example", "block", id="start-anchor"),
    pytest.param("chat.example^", r"chat\.example", "block", id="no-anchor"),
    pytest.param("||CHAT.example^", r"chat\.example", "block", id="upper-case"),
    pytest.param("||a*b.example^", r"a.*b\.example", "block", id="wildcard"),
    pytest.param("|a*b.example^", r"a.*b\.example", "block", id="wildcard-start-anchor"),
    pytest.param("*cdn.example^", r".*cdn\.example", "block", id="leading-wildcard"),
    pytest.param("||chat.example^$important", r"chat\.example", "block", id="important"),
    pytest.param("||relay.example^$dnsrewrite=NXDOMAIN", r"relay\.example", "nxdomain", id="nxdomain"),
    pytest.param("||relay.example^$dnsrewrite=NXDOMAIN;;", r"relay\.example", "nxdomain", id="nxdomain-full"),
    pytest.param("||relay.example^$dnsrewrite=NOERROR;;", r"relay\.example", "nodata", id="empty-answer"),
    pytest.param("||relay.example^$dnsrewrite", r"relay\.example", "nodata", id="empty-rewrite"),
    pytest.param("||relay.example^$empty", r"relay\.example", "nodata", id="empty-option"),
    pytest.param("||relay.example^$dnsrewrite=REFUSED", r"relay\.example", "block", id="refused"),
    pytest.param("||relay.example^$dnsrewrite=SERVFAIL", r"relay\.example", "block", id="servfail"),
    pytest.param("||relay.example^$dnsrewrite=0.0.0.0", r"relay\.example", "block", id="null-ipv4"),
    pytest.param("||relay.example^$dnsrewrite=::", r"relay\.example", "block", id="null-ipv6"),
])
def test_a_rule_that_blocks_a_name_becomes_an_entry(rule, pattern, answer):
    assert ServiceRule.of(rule) == ServiceRule(rule, pattern, None, answer)


@pytest.mark.parametrize("rule, reason", [
    pytest.param("@@||chat.example^", "exception", id="exception"),
    pytest.param(r"/^chat[0-9]+\.example$/", "regex", id="regex"),
    pytest.param("||192.168.1.200^", "address", id="address"),
    pytest.param("||chat.example^$dnstype=~CNAME", "dnstype", id="dnstype"),
    pytest.param("||chat.example^$denyallow=talk.example", "denyallow", id="denyallow"),
    pytest.param("||chat.example^$dnsrewrite=192.168.1.200", "custom_answer", id="custom-answer"),
    pytest.param("||chat.example^$dnsrewrite=NOERROR;CNAME;other.example", "custom_answer", id="cname-answer"),
    pytest.param("||chat.example^$client=192.168.1.200", "client", id="client"),
    pytest.param("||chat.example^$ctag=device_pc", "client", id="ctag"),
    pytest.param("||chat.example^$third-party", "modifier", id="modifier"),
    pytest.param("||chat.example/path^", "unsupported", id="url-path"),
    pytest.param("||chat.^", "unsupported", id="prefix"),
])
def test_a_rule_that_cant_be_an_entry_gives_its_reason(rule, reason):
    mapped = ServiceRule.of(rule)

    assert (mapped.pattern, mapped.reason) == (None, reason)
    assert reason in sc.SKIP_REASONS


def test_entries_are_listed_once_each_in_first_seen_order_and_skips_kept_apart():
    service = CatalogService("chat", "Chat", "social_network", (
        "||b.example^", "||a.example^", "|b.example^", "@@||c.example^", "||a.example",
    ))

    assert service.entries() == [r"b\.example", r"a\.example"]
    assert [(rule.text, rule.reason) for rule in service.skipped()] == [("@@||c.example^", "exception")]


@pytest.mark.parametrize("rules, answer", [
    pytest.param(("||a.example^$dnsrewrite=NXDOMAIN", "||b.example^$dnsrewrite=NXDOMAIN"), "nxdomain", id="all-nxdomain"),
    pytest.param(("||a.example^$empty", "||b.example^$dnsrewrite=NOERROR;;"), "nodata", id="all-empty"),
    pytest.param(("||a.example^$dnsrewrite=NXDOMAIN", "||b.example^"), "block", id="mixed"),
    pytest.param(("||a.example^$dnsrewrite=NXDOMAIN", "||b.example^$empty"), "block", id="two-refusals"),
    pytest.param(("||a.example^$dnsrewrite=REFUSED", "||b.example^$dnsrewrite=SERVFAIL"), "block", id="refused-servfail"),
    pytest.param(("||a.example^$dnsrewrite=0.0.0.0",), "block", id="null-address"),
    pytest.param(("@@||a.example^",), "block", id="no-entries"),
    pytest.param(("||a.example^$dnsrewrite=NXDOMAIN", "||b.example^$dnstype=AAAA"), "nxdomain", id="skips-dont-count"),
])
def test_answer_is_the_refusal_every_entry_asks_for_else_block(rules, answer):
    assert CatalogService("relay", "Relay", "privacy", rules).answer() == answer
    assert answer in sc.CATEGORY_ANSWERS


# ---- the store ----

def test_replace_stores_the_whole_catalog_and_clears_the_error(conn):
    store = ServiceCatalogStore(conn)
    store.record_error("an older failure")
    ServiceCatalogStore(conn).replace(ServiceCatalog.parse(_catalog_text(_service("a"), _service("b"))), NOW)

    store.replace(ServiceCatalog.parse(_catalog_text(_service("chat", rules=["||chat.example^", "@@||x.example^"]))), NOW)

    assert store.services() == [CatalogService("chat", "Chat", "social_network", ("||chat.example^", "@@||x.example^"))]
    assert store.service("chat") == store.services()[0]
    assert store.service("a") is None
    assert (store.updated_at(), store.error()) == (NOW, None)


def test_record_error_keeps_the_catalog_and_bounds_the_text(conn):
    store = ServiceCatalogStore(conn)
    store.replace(ServiceCatalog.parse(_catalog_text()), NOW)

    store.record_error("x" * (sc.ERROR_MAX_LENGTH + 50))

    assert [s.id for s in store.services()] == ["chat"]
    assert store.updated_at() == NOW
    assert store.error() == "x" * sc.ERROR_MAX_LENGTH


# ---- the download ----

def test_a_good_download_is_stored(conn):
    fetched = []

    def fetch(url):
        fetched.append(url)
        return _catalog_text(_service(), _service("video", "Video", "streaming"))

    assert ServiceCatalogDownload(conn, fetch).run_once() is True
    assert fetched == [sc.SOURCE_URL]
    assert [s.id for s in ServiceCatalogStore(conn).services()] == ["chat", "video"]
    assert ServiceCatalogStore(conn).error() is None
    assert db.get_setting(conn, sc.UPDATED_AT_SETTING) is not None


@pytest.mark.parametrize("fetch, error", [
    pytest.param(lambda url: (_ for _ in ()).throw(CategoryFetchError("HTTP 503")), "HTTP 503", id="fetch-error"),
    pytest.param(lambda url: "not json", "the catalog isn't JSON", id="bad-catalog"),
    pytest.param(lambda url: "[" * 200_000, "the catalog isn't JSON", id="nested-too-deep"),
    pytest.param(lambda url: _catalog_text(_service(), _service("bad id")), "service 1 has no valid id", id="one-bad-service"),
])
def test_a_failed_download_keeps_the_stored_catalog_and_records_the_error(conn, fetch, error):
    store = ServiceCatalogStore(conn)
    store.replace(ServiceCatalog.parse(_catalog_text()), NOW)

    assert ServiceCatalogDownload(conn, fetch).run_once() is False
    assert [s.id for s in store.services()] == ["chat"]
    assert store.updated_at() == NOW
    assert error in store.error()


def test_the_same_failure_is_logged_once(conn, caplog):
    def fetch(url):
        raise CategoryFetchError("HTTP 503")

    with caplog.at_level(logging.WARNING, logger="service_catalog"):
        ServiceCatalogDownload(conn, fetch).run_once()
        ServiceCatalogDownload(conn, fetch).run_once()

    assert [record.getMessage() for record in caplog.records] == ["service catalog not updated: HTTP 503"]
