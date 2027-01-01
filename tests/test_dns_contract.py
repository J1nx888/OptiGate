"""tests/dns_contract/ still describes the code. After an intended change, run
`python tests/dns_contract/build_fixture.py --write` and review the diff."""
from __future__ import annotations

import json

import dns_sets
from hashed_set_reader import HashedSetReader
from filter_lists import FilterListFiles, RuleLine

from dns_contract import build_fixture as contract


def _checked_in(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _decision(client, name, qtype):
    for line in _checked_in(contract.DECISIONS_PATH):
        if (line["client"], line["name"], line["qtype"]) == (client, name, qtype):
            return {key: value for key, value in line.items() if key not in ("client", "name", "qtype")}
    raise AssertionError(f"no case {client} {name} {qtype}")


def test_the_checked_in_fixture_is_what_build_fixture_writes_today(tmp_path):
    policy = contract.build_policy(dns_sets.CategorySetExporter(str(tmp_path)))
    contract.write_filter_list_files(str(tmp_path))

    assert policy == _checked_in(contract.POLICY_PATH)
    written = {path.name: path.read_bytes() for path in (tmp_path / "sets").iterdir()}
    assert written == {path.name: path.read_bytes() for path in contract.SETS_PATH.iterdir()}
    assert contract.build_decisions(policy) == _checked_in(contract.DECISIONS_PATH)


def test_the_checked_in_decisions_follow_the_reference_decision_order_over_the_checked_in_policy():
    policy = _checked_in(contract.POLICY_PATH)
    assert contract.build_decisions(policy) == _checked_in(contract.DECISIONS_PATH)


def test_the_contract_policy_exercises_every_action_match_kind_and_scope():
    rules = _checked_in(contract.POLICY_PATH)["rules"]

    assert {rule["action"] for rule in rules} == {"deny", "nxdomain", "strip_https", "bypass"}
    assert {next(iter(rule["match"])) for rule in rules} == {"suffix", "exact", "regex"}
    assert any(rule["clients"] is None for rule in rules)
    assert any(rule["action"] == "bypass" and rule["qtypes"] == ["A", "AAAA"] for rule in rules)
    kinds = {line["kind"] for line in _checked_in(contract.DECISIONS_PATH)}
    assert kinds == {"allow", "bypass", "block", "local", "nodata", "nxdomain", "safesearch", "rewrite", "refused"}


def test_the_reference_decisions_keep_the_answers_the_household_had_before_the_switch():
    assert _decision("192.168.1.10", "crunchyroll.com", "A") == {"kind": "block", "block_page": True, "reason": "dns_hard_deny"}
    assert _decision("192.168.1.20", "crunchyroll.com", "A") == {"kind": "allow"}
    assert _decision("192.168.1.20", "www.crunchyroll.com", "HTTPS") == {"kind": "nodata"}
    assert _decision("192.168.1.10", "evilcrunchyroll.com", "A") == {"kind": "allow"}
    assert _decision("192.168.1.40", "example.com", "A") == {"kind": "block", "block_page": True, "reason": "dns_hard_deny"}
    assert _decision("192.168.1.30", "ads.example.net", "A") == {"kind": "bypass"}
    assert _decision("192.168.1.30", "dns.google", "A") == {"kind": "block", "block_page": False, "reason": None}
    assert _decision("192.168.1.20", "www.youtube.com", "A") == {"kind": "block", "block_page": True, "reason": None}
    assert _decision("192.168.1.20", "www.youtube-nocookie.com", "A") == {"kind": "bypass"}
    assert _decision("192.168.1.20", "www.youtube-nocookie.com", "HTTPS") == {"kind": "nodata"}
    assert _decision("192.168.1.10", "www.youtube-nocookie.com", "A") == {"kind": "block", "block_page": True, "reason": None}
    assert _decision("192.168.1.99", "crunchyroll.com", "A") == {"kind": "allow"}


def test_the_new_server_answers_the_canary_nxdomain_and_never_filters_the_box():
    assert _decision("192.168.1.30", "use-application-dns.net", "A") == {"kind": "nxdomain"}
    assert _decision("0.0.0.0", "use-application-dns.net", "A") == {"kind": "bypass"}
    assert _decision("127.0.0.1", "dns.google", "A") == {"kind": "bypass"}


def test_reference_decide_fails_closed_without_a_policy_except_for_the_box():
    assert contract.reference_decide(None, "192.168.1.10", "example.com", "A") == {"kind": "servfail"}
    assert contract.reference_decide(None, "::1", "example.com", "A") == {"kind": "bypass"}


def test_a_quarantined_device_gets_the_box_for_every_name_and_no_way_out():
    """internal #174: the DNS door the firewall leaves open must not lead anywhere; even Always Allow
    and OptiGate's own name answer the box, and nothing reaches the Report."""
    for name in ("example.org", "ads.example.net", "optigate.home"):
        assert _decision("192.168.1.50", name, "A") == {"kind": "block", "block_page": True, "reason": None}


def test_the_contract_categories_are_a_small_list_with_a_regex_and_an_exception_a_big_list_and_a_service():
    assert _checked_in(contract.POLICY_PATH)["categories"] == [
        {"id": 1, "name": "Social", "version": 5000000001,
         "regex": [r"(?i)(?:^|\.)(?:[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com)$"],
         "clients": ["192.168.1.10", "192.168.1.20"], "block_page": True, "yields_to_bypass": False,
         "except": [{"key": "app-measurement.com", "clients": ["192.168.1.10", "192.168.1.20"]}], "answer": "block"},
        {"id": 2, "name": "Big", "version": 5000000002, "regex": [], "clients": None,
         "block_page": False, "yields_to_bypass": True, "except": [], "answer": "block"},
        {"id": 3, "name": "Relay", "version": 5000000003, "regex": [], "clients": None,
         "block_page": False, "yields_to_bypass": False, "except": [], "answer": "nxdomain"},
    ]


def test_every_contract_category_carries_its_answer():
    assert all(category["answer"] in ("block", "nxdomain", "nodata")
               for category in _checked_in(contract.POLICY_PATH)["categories"])


def test_each_category_set_is_checked_in_with_the_version_the_policy_names():
    categories = _checked_in(contract.POLICY_PATH)["categories"]

    for category, entries in zip(categories, (3, 5002, 3), strict=True):
        reader = HashedSetReader(str(contract.SETS_PATH / f"category-{category['id']}.hset"))
        assert (reader.version, len(reader)) == (category["version"], entries)


def test_a_small_category_blocks_its_people_with_the_page_and_only_its_own_exceptions_spare_them():
    block = {"kind": "block", "block_page": True, "reason": "dns_category_deny", "category": 1}

    assert _decision("192.168.1.10", "tiktok.com", "A") == block
    assert _decision("192.168.1.20", "www.tiktok.com", "A") == block
    assert _decision("192.168.1.10", "edge-mqtt.facebook.com", "A") == block
    assert _decision("192.168.1.10", "ads.example.net", "A") == block
    assert _decision("192.168.1.10", "app-measurement.com", "A") == {"kind": "bypass"}
    assert _decision("192.168.1.30", "tiktok.com", "A") == {"kind": "allow"}
    assert _decision("192.168.1.30", "app-measurement.com", "A") == {"kind": "allow"}
    assert _decision("192.168.1.10", "www.facebook.com", "A") == {"kind": "allow"}


def test_a_service_whose_entries_all_ask_for_nxdomain_answers_so_unless_a_blocking_category_also_matches():
    answer = {"kind": "nxdomain", "reason": "dns_category_deny", "category": 3}

    assert _decision("192.168.1.30", "mask.relay.example", "A") == answer
    assert _decision("192.168.1.30", "www.mask.relay.example", "HTTPS") == answer
    assert _decision("192.168.1.99", "mask.relay.example", "A") == answer
    assert _decision("192.168.1.30", "relay.tiktok.com", "A") == answer
    assert _decision("192.168.1.30", "relay.bigsite.example", "A") == answer
    assert _decision("192.168.1.10", "relay.tiktok.com", "A") == {
        "kind": "block", "block_page": True, "reason": "dns_category_deny", "category": 1}


def test_a_big_category_blocks_everyone_without_the_page_and_yields_to_a_bypass():
    block = {"kind": "block", "block_page": False, "reason": "dns_category_deny", "category": 2}

    assert _decision("192.168.1.30", "www.bigsite.example", "A") == block
    assert _decision("192.168.1.30", "ok.bigsite.example", "A") == block
    assert _decision("192.168.1.40", "bulk05000.test", "A") == block
    assert _decision("192.168.1.99", "bulk00000.test", "A") == block
    assert _decision("192.168.1.10", "ok.bigsite.example", "A") == {"kind": "bypass"}
    assert _decision("192.168.1.10", "bulk5000.test", "A") == {"kind": "allow"}


def test_the_household_filter_lists_are_checked_in_with_the_versions_the_policy_names():
    lists = _checked_in(contract.POLICY_PATH)["filter_lists"]
    files = FilterListFiles(str(contract.HERE))

    assert lists == [
        {"id": 1, "name": "Household ads", "version": 6000000002, "own": True},
        {"id": 2, "name": "Shared list", "version": 6000000003, "own": False},
    ]
    assert (files.version(1), files.version(2)) == (6000000002, 6000000003)
    assert (len(HashedSetReader(files.set_path(1))), len(HashedSetReader(files.set_path(2)))) == (6, 1)
    assert files.rules(1)[:3] == [
        RuleLine(False, False, "R", r"(?i)^promo[0-9]+\.example$"),
        RuleLine(False, False, "I", "203.0.113.7"),
        RuleLine(False, False, "S", "homework.example", (("client", "person:1"),)),
    ]
    assert RuleLine(False, False, "I", "2001:db8::7") in files.rules(2)


def test_filter_lists_block_after_every_other_step_with_adblock_precedence():
    block = {"kind": "block", "block_page": False, "reason": "dns_native_filter_deny", "list": 1}

    for client, name, qtype in (
        ("192.168.1.30", "ads.example", "A"), ("192.168.1.30", "www.ads.example", "AAAA"),
        ("192.168.1.30", "tracker.example", "A"), ("192.168.1.30", "promo7.example", "A"),
        ("192.168.1.30", "exact.example", "A"), ("192.168.1.30", "cdn.ads.example", "A"),
        ("192.168.1.99", "ads.example", "A"),
    ):
        assert _decision(client, name, qtype) == block, name
    for name in ("ok.ads.example", "promo.example", "www.exact.example"):
        assert _decision("192.168.1.30", name, "A") == {"kind": "allow"}, name
    assert _decision("192.168.1.10", "cdn.ads.example", "A") == {"kind": "bypass"}


def test_safesearch_follows_the_person_and_comes_after_the_bypass():
    alias = {"kind": "safesearch", "cname": "forcesafesearch.google.com"}

    assert _decision("192.168.1.10", "www.google.com", "A") == alias
    assert _decision("192.168.1.10", "www.google.com", "HTTPS") == alias
    assert _decision("192.168.1.20", "www.bing.com", "AAAA") == {"kind": "safesearch", "cname": "strict.bing.com"}
    assert _decision("192.168.1.30", "www.google.com", "A") == {"kind": "allow"}
    assert _decision("192.168.1.10", "images.google.com", "A") == {"kind": "allow"}
    assert _decision("192.168.1.20", "www.youtube-nocookie.com", "A") == {"kind": "bypass"}


def test_local_names_answer_after_denies_and_before_the_bypass_path():
    local_names = _checked_in(contract.POLICY_PATH)["local_names"]
    assert local_names[0] == {"name": "optigate.home", "a": "192.168.1.200"}
    assert {"a", "cname"} == {key for entry in local_names for key in entry if key != "name"}

    assert _decision("192.168.1.30", "printer.home", "A") == {"kind": "local", "a": "192.168.1.50"}
    assert _decision("192.168.1.30", "printer.home", "AAAA") == {"kind": "local", "a": "192.168.1.50"}
    assert _decision("192.168.1.30", "x.lab.home", "A") == {"kind": "local", "cname": "nas.home"}
    assert _decision("192.168.1.30", "a.b.lab.home", "A") == {"kind": "local", "cname": "nas.home"}
    assert _decision("192.168.1.30", "lab.home", "A") == {"kind": "allow"}
    assert _decision("192.168.1.10", "optigate.home", "A") == {"kind": "local", "a": "192.168.1.200"}
    assert _decision("192.168.1.10", "files.example.com", "A") == {"kind": "local", "a": "192.168.1.70"}
    assert _decision("192.168.1.30", "files.example.com", "A") == {
        "kind": "block", "block_page": True, "reason": "dns_hard_deny"}
    assert _decision("192.168.1.99", "printer.home", "A") == {"kind": "local", "a": "192.168.1.50"}
    assert _decision("127.0.0.1", "printer.home", "A") == {"kind": "bypass"}


def test_custom_answers_come_before_the_block_precedence_and_follow_the_scope():
    rewrite = {"kind": "rewrite", "reason": "dns_filter_rewrite", "list": 1}

    assert _decision("192.168.1.30", "nas.example", "A") == {**rewrite, "records": ["A 192.168.1.60"]}
    assert _decision("192.168.1.30", "nas.example", "AAAA") == {**rewrite, "records": []}
    assert _decision("192.168.1.30", "gone.example", "A") == {"kind": "nxdomain", "reason": "dns_native_filter_deny", "list": 1}
    assert _decision("192.168.1.30", "photos.example", "A") == {"kind": "allow"}       # turned off by list 2
    assert _decision("192.168.1.30", "redirect.example", "A") == {"kind": "allow"}     # list 2, out of scope
    assert _decision("192.168.1.30", "refuse.example", "A") == {"kind": "refused", "reason": "dns_native_filter_deny", "list": 2}
    assert _decision("192.168.1.30", "mistake.example", "A") == {"kind": "allow"}      # cancelled by list 2


def test_the_scope_all_lets_a_fetched_list_answer():
    policy = {**_checked_in(contract.POLICY_PATH), "rewrite_scope": "all"}

    assert contract.reference_decide(policy, "192.168.1.30", "redirect.example", "A") == {
        "kind": "rewrite", "reason": "dns_filter_rewrite", "list": 2, "records": ["A 203.0.113.50"]}
    assert contract.reference_decide(policy, "192.168.1.30", "photos.example", "A") == {"kind": "allow"}
