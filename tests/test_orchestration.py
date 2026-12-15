"""Offline tests: orchestration (process_account, main, load_config) and the IBKR Flex fetch."""
import logging
from copy import deepcopy
from collections import defaultdict
import xml.etree.ElementTree as ET
import time

import pytest

import requests
from _sync_helpers import (
    ACC,
    CFG,
    ISIN_KO,
    ISIN_PEP,
    World,
    destination,
    div_xml,
    flex_datetime,
    positions,
    read,
    report,
    structured_input_xml,
    trade_xml,
)
from ghostfolio_ibkr_sync import activity_review, app, config, ghostfolio, ibkr, notify, sync

original_import = ghostfolio.ghost_import_activities

# --- process_account: failure isolation ------------------------------------------

def test_flex_fetch_failure_returns_failed_and_does_nothing_else(monkeypatch):
    w = World(monkeypatch, RuntimeError("IBKR down"))
    assert w.run() == ({}, False)
    assert w.imported == [] and w.cash_calls == []


@pytest.mark.parametrize(("account_info", "reason", "observed"), [
    ("", "missing", None),
    ('<AccountInformation currency="USD"/>', "missing", None),
    ('<AccountInformation accountId="  " currency="USD"/>', "missing", None),
    ('<AccountInformation accountId="WRONG" currency="USD"/>', "mismatched", "WRONG"),
    ('<AccountInformation accountId="U1" currency="USD"/>'
     '<AccountInformation accountId="WRONG" currency="USD"/>', "mixed", "WRONG"),
])
def test_source_account_unsafe_evidence_stops_before_target_lookup_and_writes(
        monkeypatch, caplog, account_info, reason, observed):
    xml = report(trade_xml("T1")).replace(
        '<AccountInformation accountId="U1" currency="USD"/>', account_info)
    w = World(monkeypatch, xml)
    lookups = []
    monkeypatch.setattr(app, "ghost_find_account_id",
                        lambda *args: lookups.append(args) or ACC)

    assert w.run() == ({}, False)
    assert lookups == [] and w.imported == [] and w.cash_calls == []
    assert f"source account evidence is {reason}" in caplog.text
    if observed is not None:
        assert observed not in caplog.text


def test_source_account_duplicate_matching_evidence_allows_existing_paths(monkeypatch):
    xml = report(trade_xml("T1")).replace(
        '<AccountInformation accountId="U1" currency="USD"/>',
        '<AccountInformation accountId="U1" currency="USD"/>' * 2)
    w = World(monkeypatch, xml)

    assert w.run()[1] is True
    assert [activity["comment"] for activity in w.activities] == ["IBKR#v2#U1:TRADE:T1"]
    assert w.cash_calls == [(ACC, 100.5)]


def test_oversized_flex_reply_prevents_import_and_cash_update(monkeypatch):
    fetch = ibkr.fetch_flex_report
    w = World(monkeypatch, report(trade_xml("T1")))
    monkeypatch.setattr(app, "fetch_flex_report", fetch)
    response = requests.Response()
    response._content = b"x" * (ibkr.IBKR_MAX_XML_BYTES + 1)
    monkeypatch.setattr(ibkr, "_ibkr_get", lambda *a, **k: response)
    assert w.run() == ({}, False)
    assert w.imported == [] and w.cash_calls == []


@pytest.mark.parametrize("find", [requests.ConnectionError("net"), None])
def test_ghostfolio_account_lookup_failure_or_missing_account_fails_the_account(monkeypatch, find):
    w = World(monkeypatch, report(trade_xml("T1")), find=find)
    assert w.run() == ({}, False)
    assert w.imported == [] and w.cash_calls == []


def test_missing_cash_transactions_section_fails_the_run_but_still_imports_trades(monkeypatch):
    w = World(monkeypatch, report(trade_xml("T1"), cash_section=False))
    _, ok = w.run()
    assert ok is False
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:T1"]


def test_import_failure_fails_the_account_keeps_state_untouched_but_still_updates_cash(monkeypatch):
    w = World(monkeypatch, report(trade_xml("T1")), import_ok=False)
    _, ok = w.run()
    assert ok is False
    assert w.ids == set() and w.pos["qty"][(ACC, "KO")] == 0.0     # nothing recorded as imported
    assert w.cash_calls == [(ACC, 100.5)]                          # cash step is independent


@pytest.mark.parametrize("cash_ok", [False, RuntimeError("PUT failed")])
def test_cash_update_failure_fails_the_account(monkeypatch, cash_ok):
    w = World(monkeypatch, report(trade_xml("T1")), cash_ok=cash_ok)
    assert w.run()[1] is False


def test_report_without_cash_row_is_a_warning_not_a_failure(monkeypatch, caplog):
    w = World(monkeypatch, report(trade_xml("T1"), cash=None))
    assert w.run()[1] is True
    assert w.cash_calls == []
    assert any("No BASE_SUMMARY" in r.message for r in caplog.records)


# --- process_account: what gets imported and remembered ----------------------------

def test_successful_run_imports_and_records_trades_and_dividends(monkeypatch):
    xml = report(trade_xml("T1") + trade_xml("T2", "SELL", 4, "PEP", ISIN_PEP, "20260802;100000"),
                 div_xml())
    w = World(monkeypatch, xml)
    unmapped, ok = w.run(pos=positions({(ACC, "PEP"): 10}))
    assert ok is True
    assert sorted(a["comment"] for a in w.activities) == ["IBKR#v2#U1:DIVIDEND:A1", "IBKR#v2#U1:TRADE:T1", "IBKR#v2#U1:TRADE:T2"]
    assert len(w.imported) == 2                                     # buys/dividends before sells
    assert w.ids == set()
    assert w.comments == set()
    assert ("U1", "IBKR#v2#U1:DIVIDEND:A1") in w.pos["versioned_identities"]
    assert w.pos["qty"][(ACC, "KO")] == pytest.approx(10.0)
    assert w.pos["qty"][(ACC, "PEP")] == pytest.approx(6.0)         # 10 - 4
    assert w.pos["dividend_dates"][(ACC, "KO")] == []          # imported connector row stays out of the index
    assert set(unmapped) == {ISIN_KO, ISIN_PEP}                     # no mapping given
    assert w.cash_calls == [(ACC, 100.5)]


def test_v2_identity_writer_second_source_account_imports_same_trade_id(monkeypatch):
    w = World(monkeypatch, report(trade_xml("T1"), div_xml()))
    w.run()
    first = len(w.activities)
    w.imported.clear()
    monkeypatch.setattr(app, "fetch_flex_report",
                        lambda *args: report(trade_xml("T1"), div_xml(), source_account="U2"))
    app.process_account(CFG, "U2", "q2", "IBKR", {}, w.ids, w.comments, w.pos)
    assert first == 2
    assert [a["comment"] for a in w.activities] == [
        "IBKR#v2#U2:TRADE:T1", "IBKR#v2#U2:DIVIDEND:A1"]


def test_versioned_identity_reader_trade_dedup_is_applied_by_source_account(monkeypatch):
    indexed = positions(versioned_identities={
        ("U1", "IBKR#v2#U1:TRADE:T1"),
    })
    matching = World(monkeypatch, report(trade_xml("T1"), source_account="U1"))
    assert matching.run(pos=indexed, source_account="U1")[1] is True
    assert matching.activities == []

    other = World(monkeypatch, report(trade_xml("T1"), source_account="U2"))
    assert other.run(pos=indexed, source_account="U2")[1] is True
    assert [activity["comment"] for activity in other.activities] == ["IBKR#v2#U2:TRADE:T1"]


def test_v2_identity_writer_missing_id_blocks_entire_account(monkeypatch, caplog):
    w = World(monkeypatch, report(trade_xml("T1") + trade_xml("")))
    assert w.run() == ({}, False)
    assert w.activities == [] and w.cash_calls == []
    assert "account failed before any financial write" in caplog.text


def test_already_imported_trade_is_not_reimported(monkeypatch, caplog):
    caplog.set_level("INFO")
    w = World(monkeypatch, report(trade_xml("T1")))
    w.run(ids={"T1"})
    assert w.activities == []
    assert any("duplicates skipped: 1" in r.message for r in caplog.records)


def test_fx_and_option_trades_never_reach_the_import_nor_the_holdings_gate(monkeypatch):
    # a CASH sell of the same symbol would push KO to -40 and get the real buy rejected
    # if it were not dropped before the gate
    xml = report(trade_xml("C1", "SELL", 50, assetCategory="CASH") + trade_xml("O1", assetCategory="OPT")
                 + trade_xml("T1"))
    w = World(monkeypatch, xml)
    w.run()
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:T1"]


@pytest.mark.parametrize("invalid", [{"tradePrice": "invalid"}, {"dateTime": "garbage"},
                                    {"quantity": "invalid"}, {"tradePrice": "nan"},
                                    {"quantity": "inf"}, {"ibCommission": "-inf"}])
def test_invalid_buy_cannot_authorize_unbacked_sell(monkeypatch, invalid):
    w = World(monkeypatch, report(trade_xml("B1", **invalid) + trade_xml("S1", "SELL")))
    _, ok = w.run()
    assert ok is False
    assert w.activities == []
    assert w.ids == set()
    assert w.pos["qty"][(ACC, "KO")] == 0
    assert w.cash_calls == [(ACC, 100.5)]


def test_invalid_trade_does_not_prevent_unrelated_valid_security_import(monkeypatch):
    w = World(monkeypatch, report(trade_xml("B1", tradePrice="invalid") + trade_xml("S1", "SELL")
                                 + trade_xml("P1", symbol="PEP", isin=ISIN_PEP)))
    assert w.run()[1] is False
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:P1"]
    assert w.pos["qty"][(ACC, "KO")] == 0
    assert w.pos["qty"][(ACC, "PEP")] == 10


def test_unknown_trade_side_run_rejects_row_and_imports_valid_rows(monkeypatch, caplog):
    xml = report(trade_xml("B1") + trade_xml("U1", "SELL (Ca.)", 4)
                 + trade_xml("P1", symbol="PEP", isin=ISIN_PEP))
    w = World(monkeypatch, xml)
    _, ok = w.run()
    assert ok is False
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:B1", "IBKR#v2#U1:TRADE:P1"]
    assert w.ids == set()
    # the rejected row never reaches the holdings gate: 10 bought, nothing subtracted
    assert w.pos["qty"][(ACC, "KO")] == 10
    assert any(r.levelname == "ERROR" and "Unknown buySell" in r.message and "U1" in r.message
               for r in caplog.records)


def test_valid_balanced_batch_still_imports_without_existing_holdings(monkeypatch):
    w = World(monkeypatch, report(trade_xml("B1") + trade_xml("S1", "SELL")))
    assert w.run()[1] is True
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:B1", "IBKR#v2#U1:TRADE:S1"]
    assert w.pos["qty"][(ACC, "KO")] == 0


def test_gate_uses_sell_quantity_as_it_will_be_imported(monkeypatch):
    # Converter uses BUY/SELL and abs(quantity); gate must use that same sign.
    w = World(monkeypatch, report(trade_xml("S1", "SELL", quantity="10")))
    w.run()
    assert w.activities == []
    assert w.pos["qty"][(ACC, "KO")] == 0


def test_manual_buy_remains_deduplicated_after_preconversion(monkeypatch):
    pos = positions({(ACC, "KO"): 10})
    pos["manual_buys"][(ACC, "KO")].append(["2026-08-01", 10])
    w = World(monkeypatch, report(trade_xml("B1")))
    assert w.run(pos=pos)[1] is True
    assert w.activities == []
    assert w.pos["qty"][(ACC, "KO")] == 10


# --- process_account: dividend deduplication ---------------------------------------

@pytest.mark.parametrize("comment", [f"dividend#{ISIN_KO}#2026-07-15", "dividend#KO#2026-07-15"])
def test_dividend_already_present_by_comment_new_or_old_format_is_skipped(monkeypatch, comment):
    w = World(monkeypatch, report(divs=div_xml()))
    w.run(comments={(ACC, comment)})                           # same account -> deduped
    assert w.activities == []


def test_dividend_same_isin_and_date_on_a_different_account_is_not_deduped(monkeypatch):
    """The dedup key is (accountId, comment): a second Ghostfolio account holding
    the same ISIN paid on the same day must still import its own dividend."""
    w = World(monkeypatch, report(divs=div_xml()))             # dividend 2026-07-15 on account ACC
    w.run(comments={("other-gf-account", f"dividend#{ISIN_KO}#2026-07-15")})
    assert [a["type"] for a in w.activities] == ["DIVIDEND"]    # not skipped: different account


@pytest.mark.parametrize("existing,skipped", [("2026-07-17", True), ("2026-07-18", True), ("2026-07-12", True),
                                              ("2026-07-19", False), ("2026-07-11", False)])
def test_dividend_match_window_is_exactly_three_days(monkeypatch, existing, skipped):
    pos = positions()
    pos["dividend_dates"][(ACC, "KO")].append((existing, None, None, None))
    w = World(monkeypatch, report(divs=div_xml()))              # dividend dated 2026-07-15
    w.run(pos=pos)
    assert (w.activities == []) is skipped


def test_new_dividend_is_imported(monkeypatch):
    w = World(monkeypatch, report(divs=div_xml()))
    w.run()
    assert [a["type"] for a in w.activities] == ["DIVIDEND"]


def test_dividend_of_a_partly_sold_long_held_position_is_imported(monkeypatch):
    # regression for the removed window-only filter: only a SELL in the window, still held in Ghostfolio
    xml = report(trade_xml("S1", "SELL", 50), div_xml())
    w = World(monkeypatch, xml)
    w.run(pos=positions({(ACC, "KO"): 100}))
    assert sorted(a["type"] for a in w.activities) == ["DIVIDEND", "SELL"]


# --- main ---------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    for k, v in {"IBKR_TOKEN": "tok", "IBKR_ACCOUNT_IDS": "U1,U2", "IBKR_QUERY_IDS": "q1,q2",
                 "GHOST_TOKEN": "g", "GHOST_HOST": "http://ghost:3333/", "MAPPING_FILE": ""}.items():
        monkeypatch.setenv(k, v)
    for k in ("GHOST_ACCOUNT_NAMES", "DRY_RUN", "GHOST_PLATFORM_ID",
              "GHOST_ACCESS_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DRY_RUN", "false")
    return monkeypatch


def stub_main(monkeypatch, results, existing=None):
    calls = []
    monkeypatch.setattr(app, "fetch_flex_report",
                        lambda token, query: report(source_account={"q1":"U1","q2":"U2"}[query]))
    monkeypatch.setattr(app, "ghost_find_account_id", lambda cfg, name: name)

    def fake_process(config, ibkr_id, qid, name, mapping, ids, comments, pos):
        calls.append((ibkr_id, qid, name))
        return results[ibkr_id]
    monkeypatch.setattr(app, "process_account", fake_process)
    monkeypatch.setattr(app, "ghost_get_existing_orders",
                        lambda cfg: existing or (set(), set(), positions()))
    return calls


def test_main_all_accounts_clean_exits_zero_and_uses_ids_as_names_without_account_names(env, caplog):
    calls = stub_main(env, {"U1": ({}, True), "U2": ({}, True)})
    assert app.main() == 0
    assert calls == [("U1", "q1", "U1"), ("U2", "q2", "U2")]
    assert any("No GHOST_ACCOUNT_NAMES" in r.message for r in caplog.records)


@pytest.mark.parametrize("dry_run", [False, True])
def test_versioned_dividend_report_counts_destination_rows(env, caplog, dry_run):
    env.setenv("DRY_RUN", "1" if dry_run else "false")
    rows = [
        destination(),
        destination(id="v2-dividend", comment="IBKR#v2#U1:DIVIDEND:A2"),
        destination(id="v2-trade", type="BUY", comment="IBKR#v2#U1:TRADE:T1"),
    ]
    stub_main(env, {"U1": ({}, True), "U2": ({}, True)}, existing=read(env, rows, dry=dry_run))
    caplog.set_level(logging.INFO)
    assert app.main() == 0
    assert "Found 0 existing trade activities, 2 existing dividend activities and 2 versioned identities" in caplog.text


def test_main_failed_account_exits_one_but_still_processes_the_others(env, caplog):
    calls = stub_main(env, {"U1": ({}, False), "U2": ({}, True)})
    assert app.main() == 1
    assert [c[0] for c in calls] == ["U1", "U2"]
    assert any("1 of 2 account(s): U1" in r.message for r in caplog.records)


def test_source_account_swapped_queries_fail_before_target_lookup_and_continue(env):
    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (set(), set(), positions()))
    reports = {
        "q1": report(trade_xml("T1"), source_account="U2"),
        "q2": report(trade_xml("T2"), source_account="U1"),
    }
    fetched = []
    env.setattr(app, "fetch_flex_report",
                lambda token, query_id: fetched.append(query_id) or reports[query_id])
    env.setattr(app, "ghost_find_account_id",
                lambda *args: pytest.fail("target lookup after source-account rejection"))
    env.setattr(app, "ghost_import_activities",
                lambda *args: pytest.fail("financial import after source-account rejection"))
    env.setattr(app, "ghost_update_cash_balance",
                lambda *args: pytest.fail("cash update after source-account rejection"))

    assert app.main() == 1
    assert fetched == ["q1", "q2"]


def test_source_account_mismatch_notification_omits_observed_account(env, caplog):
    env.setenv("IBKR_ACCOUNT_IDS", "U1")
    env.setenv("IBKR_QUERY_IDS", "q1")
    env.setenv("GHOST_ACCOUNT_NAMES", "A")
    env.setenv("APPRISE_URLS", '["json://notify.invalid/hook"]')
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (set(), set(), positions()))
    env.setattr(app, "fetch_flex_report",
                lambda *args: report(trade_xml("T1"), source_account="OBSERVED-PRIVATE"))
    env.setattr(app, "ghost_find_account_id",
                lambda *args: pytest.fail("target lookup after source-account rejection"))
    notifications = []
    env.setattr(app, "send_notification",
                lambda settings, title, body: notifications.append((title, body)) or "sent")

    assert app.main() == 1
    assert len(notifications) == 1
    assert "OBSERVED-PRIVATE" not in caplog.text
    assert "OBSERVED-PRIVATE" not in notifications[0][1]


def test_main_unmapped_isin_is_reported_but_is_not_a_failure(env, caplog):
    stub_main(env, {"U1": ({"JP1": {"symbol": "1234.T", "description": "ACME"}}, True), "U2": ({}, True)})
    assert app.main() == 0
    assert any("Unmapped ISIN JP1 (ACME)" in r.message for r in caplog.records)


def test_main_unexpected_exception_in_one_account_does_not_stop_the_others(env, caplog):
    # real process_account: the conversion blows up for the first account only
    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    fetched, imported, cash = [], [], []
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (set(), set(), positions()))
    env.setattr(app, "fetch_flex_report", lambda token, qid, *a, **k:
                fetched.append(qid) or report(
                    trade_xml("T1"), source_account="U1" if qid == "q1" else "U2"))
    env.setattr(app, "ghost_find_account_id", lambda cfg, name: f"gf-{name}")
    env.setattr(app, "ghost_import_activities", lambda cfg, acts: imported.append(list(acts)) or (list(acts), True))
    env.setattr(app, "ghost_update_cash_balance", lambda cfg, acc, bal, cur: cash.append(acc) or True)
    real = sync.convert_trade_to_activity
    calls = []
    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise KeyError("unforeseen field")
        return real(*a, **k)
    env.setattr(app, "convert_trade_to_activity", flaky)
    assert app.main() == 1                                            # the run is still flagged
    assert fetched == ["q1", "q2"]                                  # second account reached
    assert len(imported) == 1 and cash == ["gf-B"]                  # and fully synced
    rec = [r for r in caplog.records if "Unexpected error while processing IBKR account U1" in r.message]
    assert len(rec) == 1 and rec[0].exc_info and rec[0].exc_info[0] is KeyError   # traceback kept
    assert any("1 of 2 account(s): U1" in r.message for r in caplog.records)


@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit])
def test_main_does_not_swallow_keyboard_interrupt_or_system_exit(env, exc):
    def interrupted(*a, **k):
        raise exc
    stub_main(env, {})
    env.setattr(app, "process_account", interrupted)
    with pytest.raises(exc):
        app.main()


@pytest.mark.parametrize("exc", [RuntimeError("count mismatch"), requests.ConnectionError("down")])
def test_main_untrusted_or_unreadable_existing_activities_stops_before_any_account(env, exc):
    calls = stub_main(env, {})
    def boom(cfg):
        raise exc
    env.setattr(app, "ghost_get_existing_orders", boom)
    assert app.main() == 1
    assert calls == []


def test_versioned_identity_reader_invalid_identity_stops_before_financial_writes(
        env, caplog):
    invalid_identity = "IBKR#v2#PRIVATE-ACCOUNT:TRADE:PRIVATE-ID:extra"
    row = {"type": "BUY", "quantity": 1, "comment": invalid_identity,
           "accountId": "destination", "date": "2026-08-01T00:00:00.000Z",
           "assetProfile": {"symbol": "KO", "isin": ISIN_KO, "dataSource": "YAHOO"}}

    class ExistingActivities:
        status_code = 200
        content = b""

        @staticmethod
        def json():
            return {"activities": [row], "count": 1}

        @staticmethod
        def raise_for_status():
            return None

    env.setattr(requests, "get", lambda *args, **kwargs: ExistingActivities())
    for verb in ("post", "put", "patch", "delete"):
        env.setattr(requests, verb,
                    lambda *args, **kwargs: pytest.fail("financial HTTP write"))
    env.setattr(app, "process_account",
                lambda *args, **kwargs: pytest.fail("account processing"))
    env.setenv("APPRISE_URLS", '["json://notify.invalid/hook"]')
    sent = []
    env.setattr(app, "send_notification",
                lambda settings, title, body: sent.append((title, body)) or "sent")

    assert app.main() == 1
    assert len(sent) == 1
    assert "ghost_startup: invalid_identity" in sent[0][1]
    assert invalid_identity not in sent[0][1]
    assert "PRIVATE-ACCOUNT" not in caplog.text


@pytest.mark.parametrize("mode", ["partial", "conflict"])
def test_versioned_identity_reader_partial_dividend_coverage_is_account_local(
        env, caplog, mode):
    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    a1 = ("U1", f"IBKR#v2#U1:DIVIDEND:{'A1' if mode == 'partial' else 'OLD'}")
    env.setattr(app, "ghost_get_existing_orders",
                lambda cfg: (set(), set(), positions(versioned_identities={a1})))

    u1_dividends = (
        div_xml(amount="15").replace('accountId="broker-account"', 'accountId="U1"')
        + div_xml(amount="10").replace('accountId="broker-account"', 'accountId="U1"')
        .replace('actionID="A1"', 'actionID="A2"')
    )
    u2_dividend = (div_xml(isin=ISIN_PEP, symbol="PEP")
                   .replace('accountId="broker-account"', 'accountId="U2"')
                   .replace('actionID="A1"', 'actionID="B1"'))
    reports = {
        "q1": report(trade_xml("T1") + trade_xml("SAFE-SELL", side="SELL", qty=1), u1_dividends),
        "q2": report(trade_xml("T2", symbol="PEP", isin=ISIN_PEP), u2_dividend,
                     source_account="U2"),
    }
    env.setattr(app, "fetch_flex_report", lambda token, query_id: reports[query_id])
    env.setattr(app, "ghost_find_account_id", lambda cfg, name: f"gf-{name}")
    imported = []
    env.setattr(app, "ghost_import_activities",
                lambda cfg, rows: imported.append(list(rows)) or (list(rows), True))
    cash = []
    env.setattr(app, "ghost_update_cash_balance",
                lambda cfg, account, balance, currency: cash.append(account) or True)

    assert app.main() == 1
    by_account = defaultdict(list)
    for activity in [activity for batch in imported for activity in batch]:
        by_account[activity["accountId"]].append(activity["type"])
    assert by_account == {"gf-A": ["BUY", "SELL"], "gf-B": ["BUY", "DIVIDEND"]}
    assert cash == ["gf-A", "gf-B"]
    assert ("partial versioned action coverage" if mode == "partial" else "action-context conflict") in caplog.text
    assert "1 of 2 account(s): U1" in caplog.text


def test_v2_generation_dedup_partial_acceptance_repeated_window_refuses_missing_actions(monkeypatch, caplog):
    xml = report(trade_xml("SAFE"),
                 div_xml(amount="15") + div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"'))
    world = World(monkeypatch, xml)
    accepted = []

    def partial_import(cfg, rows):
        kept = [a for a in rows if a["comment"] != "IBKR#v2#U1:DIVIDEND:A2"]
        accepted.extend(kept)
        return kept, False

    monkeypatch.setattr(app, "ghost_import_activities", partial_import)
    assert world.run()[1] is False
    assert [a["type"] for a in accepted] == ["BUY", "DIVIDEND"]
    assert ("U1", "IBKR#v2#U1:DIVIDEND:A1") in world.pos["versioned_identities"]
    assert ("U1", "IBKR#v2#U1:DIVIDEND:A2") not in world.pos["versioned_identities"]
    monkeypatch.setattr(app, "ghost_import_activities", lambda *args: pytest.fail("automatic filling"))
    for _ in range(2):
        assert world.run(pos=world.pos)[1] is False
    assert len(world.cash_calls) == 3
    assert caplog.text.count("automatic reruns will refuse") == 2
    assert "explicit reviewed recovery required" in caplog.text


def test_v2_action_conflict_accepted_context_protects_overlapping_queries(monkeypatch):
    world = World(monkeypatch, report(divs=div_xml()))
    assert world.run()[1] is True
    key = ("U1", "IBKR#v2#U1:DIVIDEND:A1")
    assert world.pos["versioned_dividend_context"][key][0].day == "2026-07-15"
    assert world.pos["versioned_dividend_context"][key][0].isin == ISIN_KO
    world.imported.clear()
    replacement = report(divs=div_xml().replace('actionID="A1"', 'actionID="REPLACED"'))
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: replacement)
    assert world.run(pos=world.pos)[1] is False
    assert world.activities == []
    # A new payment on the adjacent day remains eligible; v2 never uses proximity.
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: replacement.replace("20260715", "20260716"))
    assert world.run(pos=world.pos)[1] is True
    assert [a["comment"] for a in world.activities] == ["IBKR#v2#U1:DIVIDEND:REPLACED"]


def test_v2_action_conflict_additional_same_day_action_requires_manual_review(monkeypatch):
    world = World(monkeypatch, report(divs=div_xml()))
    assert world.run()[1] is True
    world.imported.clear()
    # A short report contains a distinct, legitimate event, but cannot prove
    # whether OLD was replaced. The conservative guard must refuse this too.
    extra = report(divs=div_xml(amount="5").replace('actionID="A1"', 'actionID="EXTRA"'))
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: extra)
    assert world.run(pos=world.pos)[1] is False
    assert world.activities == []


def bonus_dividend_xml(ordinary_gross, ordinary_rate, bonus_gross, bonus_rate, withholding):
    root = ET.fromstring(report(divs=div_xml(ordinary_gross) +
                               div_xml(bonus_gross).replace('actionID="A1"', 'actionID="BONUS"')))
    cash, evidence = root.find(".//CashTransactions"), root.find(".//ChangeInDividendAccruals")
    cash[0].set("description", f"KO({ISIN_KO}) CASH DIVIDEND USD {ordinary_rate} PER SHARE (Ordinary Dividend)")
    cash[1].set("description", f"KO({ISIN_KO}) CASH DIVIDEND USD {bonus_rate} PER SHARE (Bonus Dividend)")
    ET.SubElement(cash, "CashTransaction", dict(cash[1].attrib, type="Withholding Tax",
                                                amount=withholding, exDate=""))
    evidence.remove(evidence[1])
    return root


def test_bonus_dividend_review_reports_missing_evidence_without_claiming_import_failure(caplog):
    root = bonus_dividend_xml("1500", "15", "300", "3", "-46")
    xml = ET.tostring(root, encoding="unicode")

    with caplog.at_level(logging.INFO):
        assert activity_review.source_events(xml, "U1", ACC, {}) == {}

    assert "not eligible for historical review" in caplog.text
    assert "not imported" not in caplog.text


@pytest.mark.parametrize("ordinary_gross,ordinary_rate,bonus_gross,bonus_rate,withholding",
                         [("1500", "15", "300", "3", "-46"), ("3001", "30", "1000", "10", "-153")])
def test_bonus_dividend_quantity_import_and_repeat(monkeypatch, ordinary_gross, ordinary_rate,
                                                  bonus_gross, bonus_rate, withholding):
    root = bonus_dividend_xml(ordinary_gross, ordinary_rate, bonus_gross, bonus_rate, withholding)
    if ordinary_gross == "3001":
        cash = root.find(".//CashTransactions")
        cash[0].set("dividendType", "Ordinary Dividend")
        cash[1].set("dividendType", "Bonus Dividend")
    world = World(monkeypatch, ET.tostring(root, encoding="unicode"))

    assert world.run()[1] is True
    by_id = {a["comment"]: a for a in world.activities}
    assert set(by_id) == {"IBKR#v2#U1:DIVIDEND:A1", "IBKR#v2#U1:DIVIDEND:BONUS"}
    ordinary = by_id["IBKR#v2#U1:DIVIDEND:A1"]
    bonus = by_id["IBKR#v2#U1:DIVIDEND:BONUS"]
    assert (ordinary["quantity"], ordinary["unitPrice"], ordinary["fee"]) == (
        100, float(ordinary_gross) / 100, 0)
    assert (bonus["quantity"], bonus["unitPrice"], bonus["fee"]) == (100, float(bonus_rate), -float(withholding))
    assert world.run(pos=world.pos)[1] is True
    assert len(world.activities) == 2


@pytest.mark.parametrize("failure", ["wrong_rate", "wrong_currency", "different_ex_date", "wrong_bonus_type",
                                     "wrong_ordinary_type",
                                     "ambiguous_ordinary", "incomplete_bonus_accrual",
                                     "conflicting_bonus_accrual", "missing_ordinary_accrual"])
def test_bonus_dividend_quantity_rejects_unproven_bonus(monkeypatch, caplog, failure):
    root = bonus_dividend_xml("1500", "15", "300", "3", "-46")
    cash, evidence = root.find(".//CashTransactions"), root.find(".//ChangeInDividendAccruals")
    if failure == "wrong_rate":
        cash[1].set("description", cash[1].get("description").replace("3 PER", "3.01 PER"))
    elif failure == "wrong_currency":
        cash[1].set("description", cash[1].get("description").replace("USD", "EUR"))
    elif failure == "different_ex_date":
        cash[1].set("exDate", "20260702")
    elif failure == "wrong_bonus_type":
        cash[1].set("dividendType", "Ordinary Dividend")
    elif failure == "wrong_ordinary_type":
        cash[0].set("dividendType", "Bonus Dividend")
    elif failure == "ambiguous_ordinary":
        ET.SubElement(cash, "CashTransaction", dict(
            cash[0].attrib, actionID="OTHER", description="KO cash distribution (Ordinary Dividend)"))
        ET.SubElement(evidence, "ChangeInDividendAccrual", dict(evidence[0].attrib, actionID="OTHER"))
    elif failure == "incomplete_bonus_accrual":
        ET.SubElement(evidence, "ChangeInDividendAccrual", dict(evidence[0].attrib, actionID="BONUS", quantity=""))
    elif failure == "conflicting_bonus_accrual":
        ET.SubElement(evidence, "ChangeInDividendAccrual", dict(evidence[0].attrib, actionID="BONUS", conid="other"))
    else:
        evidence.remove(evidence[0])

    world = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    world.run()
    assert world.activities == []
    assert world.cash_calls == [(ACC, 100.5)]
    assert "structured quantity" in caplog.text


def test_bonus_dividend_quantity_prefers_its_own_accrual(monkeypatch):
    root = bonus_dividend_xml("1500", "15", "300", "3", "-46")
    evidence = root.find(".//ChangeInDividendAccruals")
    ET.SubElement(evidence, "ChangeInDividendAccrual", dict(evidence[0].attrib, actionID="BONUS", quantity="50"))
    world = World(monkeypatch, ET.tostring(root, encoding="unicode"))

    assert world.run()[1] is True
    bonus = next(a for a in world.activities if a["comment"].endswith(":BONUS"))
    assert (bonus["quantity"], bonus["unitPrice"], bonus["fee"]) == (50, 6, 46)


def test_v2_partition_isolation_invalid_actions_fail_account(monkeypatch, caplog):
    rows = (div_xml(amount="30")
            + div_xml(amount="-5").replace('actionID="A1"', 'actionID="A2"'))
    w = World(monkeypatch, report(trade_xml("SAFE-T"), rows))
    a1 = ("U1", "IBKR#v2#U1:DIVIDEND:A1")
    assert w.run(pos=positions(versioned_identities={a1}))[1] is False
    assert [activity["type"] for activity in w.activities] == ["BUY"]
    assert w.cash_calls == [(ACC, 100.5)]
    assert "contradictory negative-net cash action" in caplog.text


def test_main_invalid_mapping_stops_the_run(env, tmp_path):
    env.setenv("MAPPING_FILE", str(tmp_path / "missing.yaml"))
    calls = stub_main(env, {})
    assert app.main() == 1
    assert calls == []


def test_main_configuration_error_returns_one_without_system_exit(env):
    env.delenv("IBKR_TOKEN")
    assert app.main() == 1


# --- load_config --------------------------------------------------------------

def test_load_config_defaults_and_normalisation(env):
    env.setenv("IBKR_ACCOUNT_IDS", " U1 , U2 ")
    cfg = config.load_config()
    assert cfg["account_ids"] == ["U1", "U2"] and cfg["query_ids"] == ["q1", "q2"]
    assert cfg["ghost_host"] == "http://ghost:3333"                  # trailing slash stripped
    assert (cfg["account_names"], cfg["dry_run"]) == ([], False)


def test_load_config_missing_variables_are_all_named(env):
    env.delenv("IBKR_TOKEN"); env.delenv("GHOST_HOST")
    with pytest.raises(RuntimeError, match="IBKR_TOKEN.*GHOST_HOST"):
        config.load_config()


@pytest.mark.parametrize("var,value", [("IBKR_QUERY_IDS", "q1"), ("GHOST_ACCOUNT_NAMES", "only-one")])
def test_load_config_count_mismatch_is_rejected(env, var, value):
    env.setenv(var, value)
    with pytest.raises(RuntimeError, match="same number|must match"):
        config.load_config()


def test_cash_target_duplicate_names_are_refused(env):
    env.setenv("IBKR_ACCOUNT_IDS", "U1,U2")
    env.setenv("GHOST_ACCOUNT_NAMES", "Shared, Shared ")
    with pytest.raises(RuntimeError, match="Duplicate.*'Shared'"):
        config.load_config()


def test_cash_target_duplicate_ids_without_names_are_refused(env):
    env.setenv("IBKR_ACCOUNT_IDS", "U1, U1")
    env.setenv("IBKR_QUERY_IDS", "q1,q2")
    env.delenv("GHOST_ACCOUNT_NAMES", raising=False)
    with pytest.raises(RuntimeError, match="Duplicate.*'U1'"):
        config.load_config()


def test_cash_target_duplicate_check_makes_no_http_call(env):
    def boom(*a, **k):
        raise AssertionError("no request expected")
    env.setattr(requests, "get", boom)
    env.setattr(requests, "post", boom)
    env.setenv("IBKR_ACCOUNT_IDS", "U1,U2")
    env.setenv("GHOST_ACCOUNT_NAMES", "A,A")
    with pytest.raises(RuntimeError):
        config.load_config()


def test_cash_target_duplicate_check_accepts_distinct_targets(env):
    env.setenv("IBKR_ACCOUNT_IDS", "U1,U2")
    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    assert config.load_config()["account_names"] == ["A", "B"]
    env.delenv("GHOST_ACCOUNT_NAMES")
    assert config.load_config()["account_names"] == []


@pytest.mark.parametrize("value,expected", [("1", True), ("true", True), ("yes", True), ("on", True),
                                            ("0", False), ("false", False), ("no", False), ("off", False)])
@pytest.mark.parametrize("padded", [False, True])
def test_dry_run_values_accepted(env, caplog, value, expected, padded):
    env.setenv("DRY_RUN", f" \t{value.upper()} \t" if padded else value)
    assert config.load_config()["dry_run"] is expected
    assert config.dry_run_requested() is expected
    assert "DRY_RUN not set" not in caplog.text


@pytest.mark.parametrize("value", ["nope", "2", "tru", "false true", "CANARY-INVALID-DRY-RUN"])
@pytest.mark.parametrize("configured", [False, True])
def test_dry_run_values_invalid_rejected_before_http(env, caplog, value, configured):
    env.setenv("DRY_RUN", value)
    if configured:
        env.setenv("APPRISE_URLS", '["json://notify.invalid/hook"]')
    sent = []

    def no_http(*args, **kwargs):
        pytest.fail("invalid DRY_RUN must reject before IBKR/Ghostfolio HTTP")

    env.setattr(requests.sessions.Session, "request", no_http)
    with pytest.raises(RuntimeError, match="DRY_RUN"):
        config.load_config()
    assert config.dry_run_requested() is True

    def send(settings, title, body):
        assert any("Configuration error:" in r.getMessage() and "DRY_RUN" in r.getMessage()
                   for r in caplog.records)
        sent.append((settings, title, body))
        return "sent"

    env.setattr(app, "send_notification", send)
    caplog.clear()
    assert app.main() == 1
    assert len(sent) == int(configured)
    if configured:
        settings, title, body = sent[0]
        assert settings["urls"] == ["json://notify.invalid/hook"]
        assert title == "ghostfolio-ibkr-sync: run failed"
        assert "config: invalid_configuration" in body
    assert "CANARY-INVALID-DRY-RUN" not in caplog.text


# --- IBKR Flex fetch ----------------------------------------------------------

SEND_OK = ("<FlexStatementResponse><Status>Success</Status><ReferenceCode>REF1</ReferenceCode>"
           "<Url>https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/GetStatement</Url>"
           "</FlexStatementResponse>")
READY = "<FlexQueryResponse><FlexStatements/></FlexQueryResponse>"
WARN = "<FlexStatementResponse><Status>Warn</Status><ErrorCode>1019</ErrorCode></FlexStatementResponse>"


class Txt:
    def __init__(self, text):
        self.text = text
        self.content = text.encode("utf-8")


def script_flex(monkeypatch, *bodies):
    seq, urls, sleeps = list(bodies), [], []
    def get(url, params, timeout):
        urls.append((url, dict(params)))
        return Txt(seq.pop(0))
    monkeypatch.setattr(ibkr, "_ibkr_get", get)
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    return urls, sleeps


def test_flex_fetch_happy_path_sends_token_and_reference_code(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, READY)
    assert ibkr.fetch_flex_report("TOK", "123") == READY
    assert urls[0][1] == {"t": "TOK", "q": "123", "v": "3"}
    assert urls[1][1] == {"q": "REF1", "t": "TOK", "v": "3"}
    assert sleeps == []


def test_flex_fetch_polls_while_statement_is_not_ready(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, WARN, WARN, READY)
    assert ibkr.fetch_flex_report("TOK", "1", retry_delay=7) == READY
    assert len(urls) == 4 and sleeps == [7, 7]


def test_flex_fetch_status_warn_without_error_code_also_means_not_ready(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, "<R><Status>Warn</Status></R>", READY)
    assert ibkr.fetch_flex_report("TOK", "1") == READY and len(sleeps) == 1


def test_flex_fetch_other_error_code_such_as_too_many_requests_fails_immediately(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, "<R><Status>Fail</Status><ErrorCode>1018</ErrorCode>"
                                                     "<ErrorMessage>Too many requests</ErrorMessage></R>")
    with pytest.raises(RuntimeError, match="GetStatement failed: Too many requests"):
        ibkr.fetch_flex_report("TOK", "1")
    assert sleeps == []


def test_flex_fetch_error_code_1019_alone_also_means_not_ready(monkeypatch):
    pending = "<R><Status>Fail</Status><ErrorCode>1019</ErrorCode></R>"
    urls, sleeps = script_flex(monkeypatch, SEND_OK, pending, READY)
    assert ibkr.fetch_flex_report("TOK", "1") == READY and len(sleeps) == 1


def test_flex_fetch_gives_up_after_max_retries(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, WARN, WARN, WARN)
    with pytest.raises(RuntimeError, match="Timed out"):
        ibkr.fetch_flex_report("TOK", "1", max_retries=3)
    assert len(urls) == 4 and len(sleeps) == 3


def test_flex_fetch_default_polling_recovers_after_more_than_ten_pending_responses(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, *[WARN] * 11, READY)
    assert ibkr.fetch_flex_report("TOK", "1") == READY
    assert len(urls) == 13 and sleeps == [5] * 11


def test_flex_transient_polling_default_exhausts_after_sixty_pending_responses(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, SEND_OK, *[WARN] * 60)
    with pytest.raises(RuntimeError, match="Timed out"):
        ibkr.fetch_flex_report("TOK", "1")
    assert len(urls) == 61 and sleeps == [5] * 60 and sum(sleeps) == 300


def test_flex_fetch_send_request_failure_is_reported(monkeypatch):
    script_flex(monkeypatch, "<R><Status>Fail</Status><ErrorMessage>Invalid token</ErrorMessage></R>")
    with pytest.raises(RuntimeError, match="SendRequest failed: Invalid token"):
        ibkr.fetch_flex_report("TOK", "1")


def send_error(code, msg="boom"):
    code_xml = "" if code is None else f"<ErrorCode>{code}</ErrorCode>"
    return f"<R><Status>Fail</Status>{code_xml}<ErrorMessage>{msg}</ErrorMessage></R>"


RETRY_CODES = ["1001", "1004", "1005", "1006", "1007", "1008", "1009", "1018", "1019", "1021"]
IMMEDIATE_CODES = ["1003", "1010", "1011", "1012", "1013", "1014", "1015", "1016", "1017", "1020",
                   None, "9999", "abc"]


def test_flex_transient_send_recovery(monkeypatch):
    urls, sleeps = script_flex(monkeypatch, send_error("1004"), SEND_OK, READY)
    assert ibkr.fetch_flex_report("TOK", "1") == READY
    assert sleeps == [60]
    assert [u[0] for u in urls] == [ibkr.IBKR_SEND_URL, ibkr.IBKR_SEND_URL,
                                    "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/GetStatement"]
    assert urls[2][1] == {"q": "REF1", "t": "TOK", "v": "3"}


def test_flex_transient_send_exhaustion(monkeypatch):
    msg = "Server busy TOK"
    urls, sleeps = script_flex(monkeypatch, *[send_error("1018", msg)] * 5)
    with pytest.raises(RuntimeError) as exc:
        ibkr.fetch_flex_report("TOK", "1")
    assert "SendRequest failed: Server busy ***" in str(exc.value) and "TOK" not in str(exc.value)
    assert len(urls) == 5 and all(u[0] == ibkr.IBKR_SEND_URL for u in urls)
    assert sleeps == [60, 120, 300, 600]


@pytest.mark.parametrize("code", RETRY_CODES)
def test_flex_transient_send_classification_retries(monkeypatch, code):
    urls, sleeps = script_flex(monkeypatch, send_error(code, "Please try again later"), SEND_OK, READY)
    assert ibkr.fetch_flex_report("TOK", "1") == READY
    assert sleeps == [60] and len(urls) == 3


@pytest.mark.parametrize("code", IMMEDIATE_CODES)
def test_flex_transient_send_classification_immediate(monkeypatch, code):
    # the message advises retrying, but only the ErrorCode may decide
    urls, sleeps = script_flex(monkeypatch, send_error(code, "Please try again shortly"))
    with pytest.raises(RuntimeError, match="SendRequest failed: Please try again shortly"):
        ibkr.fetch_flex_report("TOK", "1")
    assert len(urls) == 1 and sleeps == []


def test_flex_fetch_statement_error_status_is_reported(monkeypatch):
    script_flex(monkeypatch, SEND_OK, "<R><Status>Fail</Status><ErrorCode>1003</ErrorCode>"
                                      "<ErrorMessage>Statement unavailable</ErrorMessage></R>")
    with pytest.raises(RuntimeError, match="GetStatement failed: Statement unavailable"):
        ibkr.fetch_flex_report("TOK", "1")


def test_flex_fetch_statement_error_redacts_token(monkeypatch):
    script_flex(monkeypatch, SEND_OK, "<R><Status>Fail</Status><ErrorCode>1003</ErrorCode>"
                                      "<ErrorMessage>Token TOK is invalid</ErrorMessage></R>")
    with pytest.raises(RuntimeError) as exc:
        ibkr.fetch_flex_report("TOK", "1")
    assert "GetStatement failed: Token *** is invalid" in str(exc.value)
    assert "TOK" not in str(exc.value)


def test_flex_fetch_foreign_statement_host_is_rejected_before_the_token_is_sent(monkeypatch):
    evil = SEND_OK.replace("ndcdyn.interactivebrokers.com", "evil.example")
    urls, _ = script_flex(monkeypatch, evil)
    with pytest.raises(RuntimeError, match="Unexpected IBKR statement URL"):
        ibkr.fetch_flex_report("TOK", "1")
    assert len(urls) == 1                                           # step 2 (with the token) never sent


# --- _ibkr_get: retry and redaction --------------------------------------------

class HttpResp:
    def __init__(self, status=200):
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} for url: https://x/?t=SECRET-TOK")


def test_operator_action_inventory_retry_recovers_without_user_action(monkeypatch):
    attempts, sleeps = [], []
    def get(url, params, timeout, **kwargs):
        attempts.append(1)
        if len(attempts) < 3:
            raise requests.ConnectionError("reset")
        return HttpResp()
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    assert isinstance(ibkr._ibkr_get("https://x", {"t": "SECRET-TOK"}, 5), HttpResp)
    assert len(attempts) == 3 and sleeps == [10, 30]


def test_ibkr_get_gives_up_after_the_last_retry_and_never_leaks_the_token(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(
        requests.ConnectionError("GET https://x/?t=SECRET-TOK failed")))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError) as e:
        ibkr._ibkr_get("https://x", {"t": "SECRET-TOK"}, 5)
    assert "SECRET-TOK" not in str(e.value) and "***" in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__   # no chained traceback with the URL


def test_ibkr_get_redacts_url_encoded_forms_of_the_token(monkeypatch):
    token = "a+b/c="
    leaked = f"GET https://x/?t={ibkr.quote_plus(token)} raw {token} and {ibkr.quote(token, safe='')}"
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError(leaked)))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError) as e:
        ibkr._ibkr_get("https://x", {"t": token}, 5)
    msg = str(e.value)
    assert token not in msg and ibkr.quote_plus(token) not in msg and ibkr.quote(token, safe="") not in msg


def test_ibkr_get_http_error_is_not_retried_and_is_redacted(monkeypatch):
    attempts = []
    def get(url, params, timeout, **kwargs):
        attempts.append(1)
        return HttpResp(503)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("HTTP errors are not retried"))
    with pytest.raises(RuntimeError) as e:
        ibkr._ibkr_get("https://x", {"t": "SECRET-TOK"}, 5)
    assert len(attempts) == 1 and "SECRET-TOK" not in str(e.value)


def test_ibkr_get_rejects_redirects_without_following_them(monkeypatch):
    calls = []

    def get(*args, **kwargs):
        calls.append(kwargs)
        return HttpResp(302)

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(RuntimeError, match="IBKR request redirected") as error:
        ibkr._ibkr_get("https://x", {"t": "SECRET-TOK"}, 5)
    assert str(error.value) == "IBKR request redirected"
    assert calls == [{"params": {"t": "SECRET-TOK"}, "timeout": 5, "allow_redirects": False}]


# --- end to end through the real functions ------------------------------------

class ReadOnlyHttp:
    """requests stand-in: only the cash step's account GET is allowed; any other call fails the test."""
    def get(self, url, **k):
        assert url.endswith(f"/api/v1/account/{ACC}")
        return type("R", (), {"status_code": 200, "raise_for_status": lambda self: None,
                              "json": lambda self: {"currency": "USD", "name": "IBKR"}})()

    def __getattr__(self, name):
        def call(*a, **k):
            pytest.fail(f"unexpected HTTP {name} in dry run")
        return call


def test_dry_run_sends_nothing_but_still_updates_the_in_memory_state(monkeypatch):
    # real ghost_import_activities / ghost_update_cash_balance, only the account GET allowed
    monkeypatch.setattr(app, "fetch_flex_report", lambda *a, **k: report(trade_xml("T1"), div_xml()))
    monkeypatch.setattr(app, "ghost_find_account_id", lambda *a: ACC)
    monkeypatch.setattr(ghostfolio, "requests", ReadOnlyHttp())
    ids, comments, pos = set(), set(), positions()
    _, ok = app.process_account({**CFG, "dry_run": True}, "U1", "q1", "IBKR", {}, ids, comments, pos)
    assert ok is True and ids == set() and comments == set()
    assert ("U1", "IBKR#v2#U1:DIVIDEND:A1") in pos["versioned_identities"]


def test_v2_identity_writer_v2_accepted_state_main_keeps_equal_ids_independent_across_accounts(env, monkeypatch):
    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    imported = []
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (set(), set(), positions()))
    env.setattr(app, "fetch_flex_report", lambda token, qid, *a, **k:
                report(trade_xml("T1"), source_account="U1" if qid == "q1" else "U2"))  # same trade for both
    env.setattr(app, "ghost_find_account_id", lambda cfg, name: "same-gf-account")       # both map to one account
    env.setattr(app, "ghost_import_activities", lambda cfg, acts: imported.append(list(acts)) or (list(acts), True))
    env.setattr(app, "ghost_update_cash_balance", lambda *a: True)
    assert app.main() == 0
    assert [batch[0]["comment"] for batch in imported] == [
        "IBKR#v2#U1:TRADE:T1", "IBKR#v2#U2:TRADE:T1"]


def test_malformed_flex_report_fails_only_that_account(monkeypatch):
    script_flex(monkeypatch, SEND_OK, "<not-xml")
    monkeypatch.setattr(app, "ghost_find_account_id", lambda *a: pytest.fail("must not be reached"))
    assert app.process_account(CFG, "U1", "q1", "IBKR", {}, set(), set(), positions()) == ({}, False)


@pytest.mark.parametrize("profile_key", ["assetProfile", "SymbolProfile"])
def test_api_profiles_drive_holdings_manual_alias_and_dividend_reconciliation(monkeypatch, profile_key):
    """Both profile formats preserve account holdings and suppress reconciled imports."""
    from types import SimpleNamespace

    def row(kind, qty, date, symbol="KO", comment=None, account=ACC):
        """Build an account activity using the profile format under test."""
        return {"type": kind, "quantity": qty, "date": date, "comment": comment,
                "accountId": account, profile_key: {"symbol": symbol, "isin": ISIN_KO, "dataSource": "YAHOO"}}

    rows = [row("BUY", 20, "2026-01-01", comment="IBKR#OLD"),
            row("BUY", 10, "2026-08-01"),
            row("SELL", 3, "2026-08-02", symbol="KO.A"),
            row("DIVIDEND", 100, "2026-07-16"),
            row("BUY", 99, "2026-01-01", account="other-account")]
    monkeypatch.setattr(requests, "get", lambda *a, **k: SimpleNamespace(
        status_code=200, raise_for_status=lambda: None,
        json=lambda: {"activities": rows, "count": len(rows)}))
    ids, comments, pos = ghostfolio.ghost_get_existing_orders(CFG)
    assert pos["qty"][(ACC, "KO")] == 30
    assert pos["qty"][("other-account", "KO")] == 99
    xml = report(trade_xml("OLD", date="20260101;100000")
                 + trade_xml("MANUAL-BUY", qty=10)
                 + trade_xml("MANUAL-SELL", "SELL", 3, date="20260802;100000")
                 + trade_xml("VALID-SELL", "SELL", 5, date="20260901;100000"), div_xml())
    w = World(monkeypatch, xml)
    assert w.run(ids=ids, comments=comments, pos=pos)[1] is True
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:VALID-SELL"]


def test_main_invalid_api_profile_stops_before_fetch_or_write(monkeypatch):
    """Abort startup on an invalid profile before account processing or API writes."""
    from types import SimpleNamespace

    monkeypatch.setattr(app, "load_config", lambda: {
        **CFG, "mapping_file": "unused", "account_ids": ["U1"],
        "query_ids": ["q1"], "account_names": ["IBKR"]})
    monkeypatch.setattr(app, "load_mapping", lambda path: {})
    monkeypatch.setattr(requests, "get", lambda *a, **k: SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: {"activities": [{"type": "BUY", "quantity": 1}], "count": 1}))
    monkeypatch.setattr(app, "process_account", lambda *a, **k: pytest.fail("no account processing"))
    monkeypatch.setattr(requests, "post", lambda *a, **k: pytest.fail("no POST"))
    monkeypatch.setattr(requests, "put", lambda *a, **k: pytest.fail("no PUT"))
    assert app.main() == 1


def test_identical_report_id_is_only_one_candidate_and_cannot_back_double_sell(monkeypatch):
    w = World(monkeypatch, report(trade_xml("B") + trade_xml("B") + trade_xml("S", "SELL", 20)))
    w.run()
    assert w.activities == []
    assert w.pos["qty"][(ACC, "KO")] == 0


def test_conflicting_report_id_is_excluded_instead_of_arbitrarily_chosen(monkeypatch):
    w = World(monkeypatch, report(trade_xml("B") + trade_xml("B", qty=20)))
    assert w.run()[1] is False
    assert w.activities == []


def test_v2_accepted_state_manual_match_remembered_across_sequential_queries(monkeypatch):
    pos = positions({(ACC, "KO"): 10})
    pos["manual_buys"][(ACC, "KO")].append(["2026-08-01", 10])
    w = World(monkeypatch, report(trade_xml("B")))
    w.run(pos=pos)
    w.run(ids=w.ids, pos=pos)
    assert w.activities == []
    assert w.ids == set()
    assert pos["manual_trade_ids"] == {("U1", "B")}
    assert pos["qty"][(ACC, "KO")] == 10


@pytest.mark.parametrize("commission", ["nan", "inf", "n/a"])
def test_invalid_commission_buy_cannot_authorize_sell(monkeypatch, commission):
    w = World(monkeypatch, report(trade_xml("B", ibCommission=commission) + trade_xml("S", "SELL")))
    assert w.run()[1] is False
    assert w.activities == []


def test_v2_accepted_state_server_skipped_buy_cannot_authorize_sell_in_same_batch(monkeypatch):
    from types import SimpleNamespace
    w = World(monkeypatch, report(trade_xml("B") + trade_xml("S", "SELL", 15)))
    monkeypatch.setattr(app, "ghost_import_activities", original_import)
    sent = []
    monkeypatch.setattr(requests, "post", lambda *a, **kw:
                        sent.append(kw["json"]["activities"]) or
                        SimpleNamespace(status_code=201, json=lambda: {"activities": []}))
    assert w.run(pos=positions({(ACC, "KO"): 10}))[1] is False
    assert [[a["comment"] for a in batch] for batch in sent] == [["IBKR#v2#U1:TRADE:B"]]
    assert w.ids == set()
    assert w.pos["qty"][(ACC, "KO")] == 10
    assert w.pos["versioned_identities"] == set()


def test_short_acceptance_does_not_inflate_later_account_holdings(monkeypatch):
    from types import SimpleNamespace
    reports = iter([report(trade_xml("B")), report(trade_xml("S", "SELL", 20))])
    w = World(monkeypatch, report())
    monkeypatch.setattr(app, "fetch_flex_report", lambda *a: next(reports))
    monkeypatch.setattr(app, "ghost_import_activities", original_import)
    sent = []
    monkeypatch.setattr(requests, "post", lambda *a, **kw:
                        sent.append(kw["json"]["activities"]) or
                        SimpleNamespace(status_code=201, json=lambda: {"activities": []}))
    w.run(pos=positions({(ACC, "KO"): 10}))
    w.run(ids=w.ids, pos=w.pos)
    assert len(sent) == 1
    assert w.pos["qty"][(ACC, "KO")] == 10


@pytest.mark.parametrize("nullable", [False, True])
def test_effective_currency_acceptance_short_import_keeps_proven_buys_and_continues_safely(
        env, caplog, nullable):
    from types import SimpleNamespace

    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    env.setenv("TZ", "Europe/Zurich")
    env.setenv("APPRISE_URLS", '["json://notify.invalid/hook"]')
    env.setattr(app, "load_mapping", lambda path: {})
    shared_positions = positions()
    env.setattr(app, "ghost_get_existing_orders",
                lambda cfg: (set(), set(), shared_positions))
    reports = {
        "q1": report(trade_xml("B1") + trade_xml("B2")
                     + trade_xml("S1", "SELL", 15)),
        "q2": report(trade_xml("LATER", symbol="PEP", isin=ISIN_PEP),
                     source_account="U2"),
    }
    env.setattr(app, "fetch_flex_report", lambda token, query_id: reports[query_id])
    env.setattr(app, "ghost_find_account_id", lambda cfg, name: f"gf-{name}")

    batches = []

    def post(*args, **kwargs):
        activities = kwargs["json"]["activities"]
        batches.append(activities)
        accepted = activities[:1] if len(batches) == 1 else activities
        rows = [
            {**activity, "id": f"created-{activity['comment']}",
             "currency": None if nullable else activity["currency"],
             "assetProfile": {"symbol": activity["symbol"], "currency": activity["currency"],
                              "dataSource": activity["dataSource"]}}
            for activity in accepted
        ]
        return SimpleNamespace(status_code=201, text="", json=lambda: {"activities": rows})

    env.setattr(requests, "post", post)
    cash = []
    env.setattr(app, "ghost_update_cash_balance",
                lambda cfg, account, balance, currency: cash.append(account) or True)
    notifications = []
    env.setattr(app, "send_notification",
                lambda settings, title, body: notifications.append((title, body)) or "sent")

    assert app.main() == 1
    assert [[activity["comment"] for activity in batch] for batch in batches] == [
        ["IBKR#v2#U1:TRADE:B1", "IBKR#v2#U1:TRADE:B2"], ["IBKR#v2#U2:TRADE:LATER"],
    ]
    assert shared_positions["qty"][("gf-A", "KO")] == 10
    assert shared_positions["qty"][("gf-B", "PEP")] == 10
    assert shared_positions["versioned_identities"] == {
        ("U1", "IBKR#v2#U1:TRADE:B1"), ("U2", "IBKR#v2#U2:TRADE:LATER"),
    }
    assert cash == ["gf-A", "gf-B"]
    assert "IBKR#v2#U1:TRADE:B2" in caplog.text
    assert "inspect Ghostfolio before rerun" in caplog.text
    assert len(notifications) == 1
    assert "account: account_failed (account #1)" in notifications[0][1]
    for identifier in ("IBKR#v2#U1:TRADE:B2", "U1", "gf-A", "KO"):
        assert identifier not in notifications[0][1]


def test_uncertain_import_blocks_further_writes_only_to_same_target(monkeypatch):
    from types import SimpleNamespace
    w = World(monkeypatch, report(trade_xml("B") + trade_xml("S", "SELL")))
    monkeypatch.setattr(app, "ghost_import_activities", original_import)
    calls = []
    monkeypatch.setattr(requests, "post", lambda *a, **kw:
                        calls.append(kw["json"]["activities"]) or
                        SimpleNamespace(status_code=201, json=lambda: {}))
    cfg = {**CFG}
    assert app.process_account(cfg, "U1", "q1", "IBKR", {}, set(), set(), positions())[1] is False
    cash_count = len(w.cash_calls)
    monkeypatch.setattr(app, "fetch_flex_report",
                        lambda *args: report(trade_xml("B") + trade_xml("S", "SELL"),
                                             source_account="U2"))
    assert app.process_account(cfg, "U2", "q2", "IBKR", {}, set(), set(), positions())[1] is False
    assert len(calls) == 1 and len(w.cash_calls) == cash_count


@pytest.mark.parametrize("change", ["source", "date", "missing-id"])
def test_wrong_accepted_identity_cannot_back_sale(monkeypatch, change):
    from types import SimpleNamespace
    w = World(monkeypatch, report(trade_xml("B") + trade_xml("S", "SELL")))
    monkeypatch.setattr(app, "ghost_import_activities", original_import)
    calls = []
    def post(*args, **kwargs):
        candidates = kwargs["json"]["activities"]
        calls.append(candidates)
        row = {**candidates[0], "id": "new-row", "assetProfile": {"symbol": "KO", "dataSource": "YAHOO"}}
        if change == "source":
            row["assetProfile"]["dataSource"] = "MANUAL"
        elif change == "date":
            row["date"] = "2026-09-01T00:00:00Z"
        else:
            del row["id"]
        return SimpleNamespace(status_code=201, json=lambda: {"activities": [row]})
    monkeypatch.setattr(requests, "post", post)
    cfg = {**CFG}
    assert app.process_account(cfg, "U1", "q1", "IBKR", {}, set(), set(), positions())[1] is False
    assert len(calls) == 1 and all(a["type"] == "BUY" for a in calls[0])


@pytest.mark.parametrize("inactive", ["draft", "excluded", "other-source"])
def test_inactive_existing_buy_cannot_authorize_active_sell(monkeypatch, inactive):
    from types import SimpleNamespace
    row = {"type": "BUY", "quantity": 10, "comment": "IBKR#OLD", "accountId": ACC,
           "date": "2026-08-01T00:00:00Z", "assetProfile": {"symbol": "KO", "dataSource": "YAHOO"}}
    if inactive == "other-source":
        row["assetProfile"]["dataSource"] = "MANUAL"
    else:
        row["tags"] = [{"id": "0c077abd-eca2-4cbb-818c-6cefbf2d169a" if inactive == "draft"
                        else "f2e868af-8333-459f-b161-cbc6544c24bd"}]
    monkeypatch.setattr(requests, "get", lambda *a, **k: SimpleNamespace(
        status_code=200, raise_for_status=lambda: None,
        json=lambda: {"activities": [row], "count": 1}))
    ids, comments, pos = ghostfolio.ghost_get_existing_orders(CFG)
    w = World(monkeypatch, report(trade_xml("S", "SELL")))
    w.run(ids=ids, comments=comments, pos=pos)
    assert w.activities == [] and w.ids == {"OLD"}


def test_canonical_accepted_buy_cannot_back_sale_under_original_ticker(monkeypatch):
    from types import SimpleNamespace
    w = World(monkeypatch, report(trade_xml("B") + trade_xml("S", "SELL")))
    monkeypatch.setattr(app, "ghost_import_activities", original_import)
    calls = []
    def post(*args, **kwargs):
        rows = kwargs["json"]["activities"]
        calls.append(rows)
        row = {**rows[0], "id": "created", "assetProfile": {"symbol": "KO.CANONICAL", "dataSource": "YAHOO"}}
        return SimpleNamespace(status_code=201, json=lambda: {"activities": [row]})
    monkeypatch.setattr(requests, "post", post)
    assert w.run()[1] is False
    assert len(calls) == 1
    assert w.pos["qty"][(ACC, "KO")] == 0
    assert w.pos["qty"][(ACC, "KO.CANONICAL")] == 10



def test_future_buy_cannot_back_current_sell(monkeypatch):
    w = World(monkeypatch, report(trade_xml("B", date="20990801;100000") + trade_xml("S", "SELL")))
    assert w.run()[1] is False
    assert w.activities == []


def test_future_dividend_is_not_created_as_draft(monkeypatch):
    w = World(monkeypatch, report(divs=div_xml(date="20990801")))
    assert w.run()[1] is False
    assert w.activities == []


# --- structured input: schema scope, dedup order and retries ------------------

@pytest.mark.parametrize("mode,reason", [
    ("missing", "missing relevant accrual attributes"),
])
def test_dividend_structured_input_schema_blocks_account_only(monkeypatch, caplog, mode, reason):
    w = World(monkeypatch, structured_input_xml(mode, "quantity"))
    assert w.run()[1] is True
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:INPUT-T"]
    assert w.comments == set() and dict(w.pos["dividend_dates"]) == {}
    assert w.cash_calls == [(ACC, 100.5)]
    assert reason in caplog.text and "account dividends not imported" in caplog.text


@pytest.mark.parametrize("field", ["accountId", "conid", "currency", "actionID", "exDate",
                                   "quantity", "code", "date", "payDate", "reportDate"])
def test_dividend_structured_input_all_relevant_attributes_required(monkeypatch, field):
    w = World(monkeypatch, structured_input_xml("missing", field))
    assert w.run()[1] is True
    assert [a["type"] for a in w.activities] == ["BUY"]


@pytest.mark.parametrize("mode,field,reason", [
    ("blank", "quantity", "incompatible structured quantity"),
    ("blank", "actionID", "missing accrual association keys"),
    ("conflict", "quantity", "contradictory structured quantities"),
    ("short", "quantity", "missing or contradictory payment reversal evidence"),
])
def test_dividend_structured_input_local_rejection(monkeypatch, caplog, mode, field, reason):
    w = World(monkeypatch, structured_input_xml(mode, field))
    assert w.run()[1] is True
    assert [a["type"] for a in w.activities] == ["BUY", "DIVIDEND"]
    assert w.comments == set()
    assert ("U1", "IBKR#v2#U1:DIVIDEND:A2") in w.pos["versioned_identities"]
    assert w.cash_calls == [(ACC, 100.5)] and reason in caplog.text


@pytest.mark.parametrize("field", ["accountId", "conid", "currency", "actionID", "exDate"])
def test_dividend_structured_input_nonempty_mismatch_excludes_unrelated(monkeypatch, field):
    w = World(monkeypatch, structured_input_xml("unrelated", field))
    assert w.run()[1] is True
    assert [a["type"] for a in w.activities] == ["BUY", "DIVIDEND", "DIVIDEND"]


@pytest.mark.parametrize("mode", ["missing", "conflict", "blank"])
@pytest.mark.parametrize("dedup", ["comment", "legacy", "proximity"])
def test_dividend_structured_input_dedup_before_evidence(monkeypatch, caplog, mode, dedup):
    root = ET.fromstring(structured_input_xml(mode))
    # Keep only the invalid KO payment, so no new candidate requires schema.
    root.find(".//CashTransactions").remove(root.findall(".//CashTransaction")[1])
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    pos = positions()
    comments = set()
    if dedup == "proximity":
        pos["dividend_dates"][(ACC, "KO")].append(("2026-07-17", None, None, None))
    else:
        key = ISIN_KO if dedup == "comment" else "KO"
        comments.add((ACC, f"dividend#{key}#2026-07-15"))
    monkeypatch.setattr("ghostfolio_ibkr_sync.sync.dividend_structured_quantity", lambda div: pytest.fail("dedup must run first"))
    assert w.run(comments=comments, pos=pos)[1] is True
    assert [a["type"] for a in w.activities] == ["BUY"]
    assert "Incompatible dividend input" not in caplog.text


def test_dividend_structured_input_empty_evidence_and_retry(monkeypatch, caplog):
    w = World(monkeypatch, structured_input_xml("empty"))
    assert w.run()[1] is True
    assert w.comments == set() and "missing structured quantity evidence" in caplog.text
    ids, comments, pos = w.ids, w.comments, w.pos
    monkeypatch.setattr(app, "fetch_flex_report", w._fetch(structured_input_xml()))
    w.imported.clear()
    assert w.run(ids=ids, comments=comments, pos=pos)[1] is True
    assert [a["type"] for a in w.activities] == ["DIVIDEND", "DIVIDEND"]
    assert w.comments == set()
    assert len(w.pos["versioned_identities"]) == 3


@pytest.mark.parametrize("section", [True, False])
def test_dividend_structured_input_no_payments_is_valid(monkeypatch, section):
    root = ET.fromstring(report(trade_xml("EMPTY-T")))
    if not section:
        root.find(".//FlexStatement").remove(root.find(".//ChangeInDividendAccruals"))
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    assert w.run()[1] is True
    assert [a["type"] for a in w.activities] == ["BUY"]


def test_dividend_structured_input_withholding_needs_no_accrual_keys(monkeypatch):
    root = ET.fromstring(report(divs=div_xml()))
    ET.SubElement(root.find(".//CashTransactions"), "CashTransaction", {
        "type": "Withholding Tax", "amount": "-5", "dateTime": "20260715;120000 EST",
        "isin": ISIN_KO, "symbol": "KO", "currency": "USD",
        "accountId": "U1", "conid": "1", "actionID": "A1"})
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    assert w.run()[1] is True
    assert w.activities[0]["fee"] == 5


@pytest.mark.parametrize("price,category", [(0.25, "coherent_single"), (0.26, "differences")])
def test_historical_diagnostic_coherent_dry_run_before_dedup_zero_writes(monkeypatch, caplog, price, category):
    import logging

    ids, comments, pos = read(monkeypatch, [destination(unitPrice=price)])
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: report(divs=div_xml()))
    monkeypatch.setattr(app, "ghost_find_account_id", lambda *args: ACC)
    for verb in ("post", "put", "patch", "delete"):
        monkeypatch.setattr(requests, verb, lambda *args, **kwargs: pytest.fail("financial HTTP write"))
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(app, "ghost_update_cash_balance", lambda *a: True)  # cash guard has its own tests
    assert app.process_account({**CFG, "dry_run": True}, "U1", "q1", "IBKR", {}, ids, comments, pos) == ({}, True)
    assert category in caplog.text
    assert "Historical dividends" in caplog.text
    assert "duplicates skipped: 1" in caplog.text
    assert comments == {(ACC, f"dividend#{ISIN_KO}#2026-07-15")}
    assert ids == set()
    if category == "differences":
        assert "Difference (Ghostfolio minus IBKR)" in caplog.text and "dividend-1" in caplog.text


def test_coherent_dividend_import_summary_links_dry_run_report_counts(monkeypatch, caplog):

    ids, comments, pos = read(monkeypatch, [destination(unitPrice=0.2501)])
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: report(divs=div_xml()))
    monkeypatch.setattr(app, "ghost_find_account_id", lambda *args: ACC)
    monkeypatch.setattr(app, "ghost_update_cash_balance", lambda *args: True)
    caplog.set_level(logging.INFO)
    assert app.process_account({**CFG, "dry_run": True}, "U1", "q1", "IBKR", {},
                             ids, comments, pos) == ({}, True)
    assert "Dividend report: 1 to check, 0 informational, 0 noise" in caplog.text
    assert ("New dividend activities: 0, duplicates skipped: 1; dividend report: "
            "1 to check, 0 informational, 0 noise") in caplog.text


def test_coherent_dividend_import_summary_live_line_stays_unchanged(monkeypatch, caplog):
    w = World(monkeypatch, report(divs=div_xml()))
    caplog.set_level(logging.INFO)
    assert w.run()[1] is True
    lines = [record.getMessage() for record in caplog.records
             if record.getMessage().startswith("New dividend activities:")]
    assert lines == ["New dividend activities: 1, duplicates skipped: 0"]


def test_historical_diagnostic_coherent_live_pipeline_unchanged(monkeypatch):
    monkeypatch.setattr(app, "historical_dividend_comparison", lambda *args: pytest.fail("live diagnostic"))
    w = World(monkeypatch, report(divs=div_xml()))
    assert w.run()[1] is True
    assert w.activities[0]["quantity"] == 100.0
    assert w.activities[0]["unitPrice"] == 0.25
    assert w.cash_calls == [(ACC, 100.5)]


def test_historical_diagnostic_report_window_and_unmatched_coverage(monkeypatch, caplog):
    import logging
    rows = [destination(), destination(id="older", comment="legacy dividend",
                                      date="2025-07-15T00:00:00Z")]
    ids, comments, pos = read(monkeypatch, rows)
    xml = report(divs=div_xml()).replace('fromDate="20200101" toDate="20261231"',
        'fromDate="20260701" toDate="20260731"')
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: xml)
    monkeypatch.setattr(app, "ghost_find_account_id", lambda *args: ACC)
    for verb in ("post", "put", "patch", "delete"):
        monkeypatch.setattr(requests, verb, lambda *args, **kwargs: pytest.fail("financial HTTP write"))
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(app, "ghost_update_cash_balance", lambda *a: True)  # cash guard has its own tests
    assert app.process_account({**CFG, "dry_run": True}, "U1", "q1", "IBKR", {}, ids, comments, pos) == ({}, True)
    assert "outside report window" in caplog.text and "older" in caplog.text
    assert "source_groups=1 unmatched_destination=1" in caplog.text


@pytest.mark.parametrize("mode", ["schema", "quantity"])
@pytest.mark.parametrize("existing", [True, False])
def test_historical_diagnostic_coherent_import_warnings_only_for_candidates(monkeypatch, caplog, mode, existing):
    import logging

    ids, comments, pos = read(monkeypatch, [destination()] if existing else [])
    root = ET.fromstring(report(divs=div_xml()))
    accrual = root.find(".//ChangeInDividendAccrual")
    if mode == "schema":
        # Same attribute on a second accrual row: the field exists, one row lacks it.
        ET.SubElement(root.find(".//ChangeInDividendAccruals"), "ChangeInDividendAccrual",
                      {**accrual.attrib, "conid": "other"})
        del accrual.attrib["quantity"]
    else:
        accrual.set("quantity", "bad")
    monkeypatch.setattr(app, "fetch_flex_report", lambda *args: ET.tostring(root, encoding="unicode"))
    monkeypatch.setattr(app, "ghost_find_account_id", lambda *args: ACC)
    for verb in ("post", "put", "patch", "delete"):
        monkeypatch.setattr(requests, verb, lambda *args, **kwargs: pytest.fail("financial HTTP write"))
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(app, "ghost_update_cash_balance", lambda *a: True)  # cash guard has its own tests
    assert app.process_account({**CFG, "dry_run": True}, "U1", "q1", "IBKR", {ISIN_KO: "KO"}, ids, comments, pos) == ({}, True)
    warnings = [record for record in caplog.records if record.levelno >= logging.WARNING
                and record.name != "ghostfolio_ibkr_sync.diagnostics"]
    assert len(warnings) == (0 if existing else 1)
    assert "Historical dividends" in caplog.text
    if existing:
        assert "uncertain" in caplog.text and "not imported" not in caplog.text
    else:
        assert "not imported" in caplog.text


# --- Flex provenance: mandatory "YYYYMMDD;HHmmss TimeZone" on cash rows ------------

def _cash_row(type_, date_time, **extra):
    attrs = {"type": type_, "levelOfDetail": "DETAIL", "amount": "25" if type_ != "Withholding Tax" else "-5",
             "isin": ISIN_KO, "symbol": "KO", "currency": "USD", "description": "X"}
    if date_time is not None:
        attrs["dateTime"] = date_time
    attrs.update(extra)
    return "<CashTransaction " + " ".join(f'{k}="{v}"' for k, v in attrs.items()) + "/>"


@pytest.mark.parametrize("type_", ["Dividends", "Payment In Lieu Of Dividends", "Withholding Tax"])
@pytest.mark.parametrize("bad", [None, "", "20260715", "20260715;120000", "20260715;120000 ", "20260715;120000 E S T",
                                 "20260715;120000 EST5EDT1", "20261301;120000 EST", "20260715;256100 EST", "20260715 120000 EST"])
def test_historical_diagnostic_preflight_bad_suffix_fails_account_before_any_write(monkeypatch, type_, bad):
    xml = report(trades=trade_xml("T1"), divs=_cash_row(type_, bad))
    w = World(monkeypatch, xml)
    assert w.run() == ({}, False)
    assert w.imported == [] and w.cash_calls == []
    assert CFG.get("dry_run") is not True


@pytest.mark.parametrize("type_", ["Dividends", "Payment In Lieu Of Dividends", "Withholding Tax"])
def test_historical_diagnostic_preflight_valid_suffix_is_accepted(type_):
    xml = report(divs=_cash_row(type_, "20260715;120000 EDT"))
    assert ibkr.flex_provenance_failures(xml) == {}


def test_historical_diagnostic_preflight_other_cash_types_and_summary_rows_are_exempt():
    xml = report(divs=_cash_row("Deposits/Withdrawals", "20260715")
                 + _cash_row("Dividends", "20260715", levelOfDetail="SUMMARY"))
    assert ibkr.flex_provenance_failures(xml) == {}


def test_historical_diagnostic_preflight_failure_counts_per_type():
    xml = report(divs=_cash_row("Dividends", "20260715") + _cash_row("Dividends", None)
                 + _cash_row("Withholding Tax", "20260715;120000 EST")
                 + _cash_row("Payment In Lieu Of Dividends", "x"))
    assert ibkr.flex_provenance_failures(xml) == {"Dividends": 2, "Payment In Lieu Of Dividends": 1}


def test_historical_diagnostic_preflight_bad_suffix_does_not_enable_dry_run_and_other_accounts_run(monkeypatch):
    bad = World(monkeypatch, report(trades=trade_xml("T1"), divs=_cash_row("Dividends", "20260715")))
    assert bad.run() == ({}, False)
    good = World(monkeypatch, report(trades=trade_xml("T1"), divs=div_xml()))
    good_result = good.run()
    assert good_result[1] is True and good.imported and good.cash_calls


# --- dividend field prerequisites: whole-report absence fails the account -------

def _prerequisite_xml(mutate=None, divs=None):
    root = ET.fromstring(report(trade_xml("PRE-T"), div_xml() if divs is None else divs))
    if mutate:
        mutate(root)
    return ET.tostring(root, encoding="unicode")


def _drop(tag, field):
    def mutate(root):
        for el in root.iter(tag):
            el.attrib.pop(field, None)
    return mutate


@pytest.mark.parametrize("dry_run", [False, True])
def test_dividend_field_prerequisites_missing_cash_field_fails_account(monkeypatch, caplog, dry_run):
    w = World(monkeypatch, _prerequisite_xml(_drop("CashTransaction", "conid")))
    assert app.process_account({**CFG, "dry_run": dry_run}, "U1", "q1", "IBKR", {ISIN_KO: "KO"},
                             set(), set(), positions()) == ({}, False)
    assert w.imported == [] and w.cash_calls == []
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1 and "CashTransaction.conid (ConID (Contract ID))" in errors[0].getMessage()
    assert "actionID" not in errors[0].getMessage()
    assert CFG.get("dry_run") is not True


def test_dividend_field_prerequisites_lists_every_gap_in_one_error(monkeypatch, caplog):
    def mutate(root):
        _drop("CashTransaction", "exDate")(root)
        _drop("ChangeInDividendAccrual", "payDate")(root)
    w = World(monkeypatch, _prerequisite_xml(mutate))
    assert w.run() == ({}, False)
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert "CashTransaction.exDate" in errors[0] and "ChangeInDividendAccrual.payDate" in errors[0]


def test_dividend_field_prerequisites_missing_accrual_section_fails_account(monkeypatch, caplog):
    def mutate(root):
        root.find(".//FlexStatement").remove(root.find(".//ChangeInDividendAccruals"))
    w = World(monkeypatch, _prerequisite_xml(mutate))
    assert w.run() == ({}, False)
    assert w.imported == [] and "ChangeInDividendAccruals section" in caplog.text


def test_dividend_field_prerequisites_complete_empty_and_no_cash_rows_pass(monkeypatch, caplog):
    assert ibkr.dividend_field_prerequisites(_prerequisite_xml()) == []
    # No relevant cash rows: nothing required, even without the accrual section.
    assert ibkr.dividend_field_prerequisites(report(trade_xml("T"))) == []
    only_other = report(divs=_cash_row("Deposits/Withdrawals", "20260715"))
    assert ibkr.dividend_field_prerequisites(only_other) == []
    # Present but empty accrual section, cash keys all present.
    def mutate(root):
        section = root.find(".//ChangeInDividendAccruals")
        for child in list(section):
            section.remove(child)
    assert ibkr.dividend_field_prerequisites(_prerequisite_xml(mutate)) == []
    assert "required dividend fields missing" not in caplog.text


def test_v2_partition_isolation_missing_payment_key_keeps_prerequisite_check_local(monkeypatch, caplog):
    def mutate(root):
        root.findall(".//CashTransaction")[0].set("conid", "")
        root.findall(".//CashTransaction")[1].set("actionID", "A2")
        root.findall(".//ChangeInDividendAccrual")[1].set("actionID", "A2")
    xml = _prerequisite_xml(mutate, divs=div_xml() + div_xml(isin=ISIN_PEP, symbol="PEP"))
    assert ibkr.dividend_field_prerequisites(xml) == []
    w = World(monkeypatch, xml)
    assert w.run()[1] is False
    assert [a["type"] for a in w.activities] == ["BUY", "DIVIDEND"]
    assert w.activities[-1]["symbol"] == "PEP" and w.cash_calls == [(ACC, 100.5)]
    assert "required dividend fields missing" not in caplog.text


@pytest.mark.parametrize("value", [None, "", " \t "])
@pytest.mark.parametrize("invalid_config", [False, True])
def test_dry_run_default_warns_on_every_invocation(env, caplog, value, invalid_config):
    if value is None:
        env.delenv("DRY_RUN", raising=False)
    else:
        env.setenv("DRY_RUN", value)
    if invalid_config:
        env.delenv("IBKR_TOKEN")
    else:
        assert config.load_config()["dry_run"] is True
    # A synthetic empty portfolio and Flex reports exercise the real pipeline.
    reads = []
    def response(body):
        result = requests.Response()
        result.status_code = 200
        result._content = body.encode("utf-8")
        return result

    def get(url, **kwargs):
        if "/api/v1/activities" in url:
            reads.append("activities")
            return response('{"activities": [], "count": 0}')
        if url.endswith("/api/v1/account"):
            reads.append("accounts")
            return response('{"accounts": [{"id": "gf-1", "name": "U1"}, '
                            '{"id": "gf-2", "name": "U2"}]}')
        if url.endswith(("/api/v1/account/gf-1", "/api/v1/account/gf-2")):
            reads.append("cash")
            return response('{"currency": "USD"}')
        if "SendRequest" in url:
            reads.append("flex-request")
            return response(SEND_OK)
        if "GetStatement" in url:
            reads.append("flex-report")
            source_account = "U1" if reads.count("flex-report") % 2 else "U2"
            return response(report(trade_xml("DEFAULT-T"), source_account=source_account))
        pytest.fail("unexpected HTTP read")
    env.setattr(requests, "get", get)
    for verb in ("post", "put", "patch", "delete"):
        env.setattr(requests, verb, lambda *a, **k: pytest.fail("financial HTTP write"))
    for _ in range(2):
        caplog.clear()
        reads.clear()
        assert app.main() == (1 if invalid_config else 0)
        assert reads == ([] if invalid_config else [
            "flex-request", "flex-report", "accounts",
            "flex-request", "flex-report", "accounts", "activities", "cash", "cash"])
        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert warnings.count("DRY_RUN not set: simulation, nothing written") == 1


@pytest.mark.parametrize("override", [{"accountId": ""}, {"accountId": "U2"},
                                      {"accountId": " U1"}, {"tradeID": "a:b"},
                                      {"tradeID": "é"}, {"tradeID": "a" * 2000}])
@pytest.mark.parametrize("existing", [False, True])
def test_v2_identity_writer_preflight_blocks_all_financial_writes(monkeypatch, override, existing):
    xml = report(trade_xml("GOOD") + trade_xml("BAD", **override), div_xml())
    w = World(monkeypatch, xml)
    ids = {override.get("tradeID", "BAD")} if existing else set()
    assert w.run(ids=ids) == ({}, False)
    assert w.activities == [] and w.cash_calls == []
    assert w.pos["qty"] == {} and w.pos["versioned_identities"] == set()


def test_v2_identity_writer_missing_account_attribute_blocks_writes(monkeypatch):
    xml = report(trade_xml("T1")).replace(' accountId="U1" />', ' />')
    assert '<Trade ' in xml and '<Trade tradeID="T1"' in xml
    w = World(monkeypatch, xml)
    assert w.run() == ({}, False)
    assert w.activities == [] and w.cash_calls == []


@pytest.mark.parametrize("account", ["U1:bad", "U1é", "U1 "])
def test_v2_identity_writer_unsafe_verified_account_blocks_cash(monkeypatch, account):
    w = World(monkeypatch, report(source_account=account))
    assert w.run(source_account=account) == ({}, False)
    assert w.activities == [] and w.cash_calls == []


def test_v2_identity_writer_excluded_assets_do_not_block_safe_trades(monkeypatch):
    w = World(monkeypatch, report(trade_xml("GOOD") + trade_xml("", accountId="", assetCategory="OPT")
                                 + trade_xml("bad:id", accountId="U2", assetCategory="CASH")))
    assert w.run()[1] is True
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U1:TRADE:GOOD"]


@pytest.mark.parametrize("length", [1999, 2000, 2001])
def test_v2_comment_limits_long_account_in_orchestration(monkeypatch, length):
    account = "U" * (length - 16)
    w = World(monkeypatch, report(trade_xml("T"), source_account=account))
    result = w.run(source_account=account)
    if length > 2000:
        assert result == ({}, False)
        assert w.activities == [] and w.cash_calls == []
    else:
        assert result[1] is True
        assert w.activities[0]["comment"] == f"IBKR#v2#{account}:TRADE:T"
        assert len(w.activities[0]["comment"]) == length


def test_v2_identity_writer_repeated_source_report_does_not_reimport(monkeypatch):
    w = World(monkeypatch, report(trade_xml("T1")))
    assert w.run()[1] is True
    assert w.ids == set()
    assert w.pos["versioned_identities"] == {("U1", "IBKR#v2#U1:TRADE:T1")}
    assert w.pos["qty"][(ACC, "KO")] == 10
    w.imported.clear()
    assert w.run(ids=w.ids, comments=w.comments, pos=w.pos)[1] is True
    assert w.activities == []
    assert w.pos["qty"][(ACC, "KO")] == 10


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_v2_accepted_state_manual_match_does_not_suppress_another_source(
        monkeypatch, caplog, side):
    pos = positions({(ACC, "KO"): 30})
    pos["manual_buys" if side == "BUY" else "manual_sells"][(ACC, "KO")].append(
        ["2026-08-01", 10])
    ids = set()
    w = World(monkeypatch, report(trade_xml("T1", side)))
    assert w.run(ids=ids, pos=pos)[1] is True
    assert w.run(ids=ids, pos=pos)[1] is True
    assert w.activities == []
    assert pos["manual_trade_ids"] == {("U1", "T1")}
    assert pos["versioned_identities"] == set() and ids == set()
    assert pos["qty"][(ACC, "KO")] == 30
    if side == "BUY":
        assert "set that entry's comment to IBKR#v2#U1:TRADE:T1" in caplog.text
    monkeypatch.setattr(app, "fetch_flex_report", w._fetch(
        report(trade_xml("T1", side), source_account="U2")))
    assert w.run(ids=ids, pos=pos, source_account="U2")[1] is True
    assert [a["comment"] for a in w.activities] == ["IBKR#v2#U2:TRADE:T1"]
    assert pos["qty"][(ACC, "KO")] == (40 if side == "BUY" else 20)
    assert pos["versioned_identities"] == {("U2", "IBKR#v2#U2:TRADE:T1")}
    assert ids == set()


@pytest.mark.parametrize("accepted", [True, False])
def test_v2_accepted_state_dividend_never_backs_a_sale_or_marks_a_trade(
        monkeypatch, accepted):
    from types import SimpleNamespace

    dividend = div_xml().replace('accountId="broker-account"', 'accountId="U1"')
    dividend = dividend.replace('actionID="A1"', 'actionID="T1"')
    w = World(monkeypatch, report(divs=dividend))
    monkeypatch.setattr(app, "ghost_import_activities", original_import)
    sent = []

    def post(*args, **kwargs):
        batch = kwargs["json"]["activities"]
        sent.append(batch)
        rows = [{**a, "id": "created-" + a["comment"],
                 "assetProfile": {"symbol": a["symbol"], "dataSource": a["dataSource"]}}
                for a in batch] if accepted else []
        return SimpleNamespace(status_code=201, text="", json=lambda: {"activities": rows})

    monkeypatch.setattr(requests, "post", post)
    assert w.run()[1] is accepted
    pos, ids, comments = w.pos, w.ids, w.comments
    assert dict(pos["qty"]) == {} and ids == set() and comments == set()
    assert pos["versioned_identities"] == (
        {("U1", "IBKR#v2#U1:DIVIDEND:T1")} if accepted else set())
    assert dict(pos["dividend_dates"]) == {}

    if accepted:
        assert w.run(ids=ids, comments=comments, pos=pos)[1] is True
        assert len(sent) == 1  # accepted v2 dividend suppresses the repeated query

    # A dividend quantity cannot fund a sale, even with the same source ID.
    monkeypatch.setattr(app, "fetch_flex_report", w._fetch(report(trade_xml("S", "SELL"))))
    assert w.run(ids=ids, comments=comments, pos=pos)[1] is True
    assert len(sent) == 1
    # Nor can a dividend suppress a BUY with that source ID.
    monkeypatch.setattr(app, "fetch_flex_report", w._fetch(report(trade_xml("T1"))))
    assert w.run(ids=ids, comments=comments, pos=pos)[1] is accepted
    assert sent[-1][0]["comment"] == "IBKR#v2#U1:TRADE:T1"
    assert ids == set()


@pytest.mark.parametrize("dry_run", [False, True])
def test_v2_accepted_state_repeated_queries_and_simulation_boundary(env, dry_run):
    from copy import deepcopy
    from types import SimpleNamespace

    env.setenv("DRY_RUN", str(dry_run).lower())
    env.setenv("IBKR_ACCOUNT_IDS", "U1,U1,U2")
    env.setenv("IBKR_QUERY_IDS", "q1,q1,q2")
    env.setenv("GHOST_ACCOUNT_NAMES", "A,A-repeat,B")
    env.setattr(app, "load_mapping", lambda path: {})
    ids, comments, pos = set(), set(), positions()
    snapshot = deepcopy((ids, comments, pos))
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (ids, comments, pos))
    env.setattr(app, "ghost_find_account_id", lambda *args: ACC)
    env.setattr(app, "fetch_flex_report", lambda token, qid:
                report(trade_xml("B") + trade_xml("S", "SELL", 4),
                       source_account="U1" if qid == "q1" else "U2"))
    env.setattr(app, "ghost_update_cash_balance", lambda *args: True)
    posted = []

    def post(*args, **kwargs):
        assert not dry_run
        batch = kwargs["json"]["activities"]
        posted.append(batch)
        rows = [{**a, "id": "created-" + a["comment"],
                 "assetProfile": {"symbol": a["symbol"], "dataSource": a["dataSource"]}}
                for a in batch]
        return SimpleNamespace(status_code=201, text="", json=lambda: {"activities": rows})

    env.setattr(requests, "post", post)
    simulated = []
    process = app.process_account

    def track(*args):
        result = process(*args)
        simulated.append(deepcopy(args[-1]))
        return result

    env.setattr(app, "process_account", track)
    assert app.main() == 0
    expected = {(source, f"IBKR#v2#{source}:TRADE:{tid}")
                for source in ("U1", "U2") for tid in ("B", "S")}
    assert simulated[-1]["versioned_identities"] == expected
    assert simulated[-1]["qty"][(ACC, "KO")] == 12
    assert simulated[0] == simulated[1]  # repeated source query changes nothing
    assert ids == set() and comments == set()
    if dry_run:
        assert posted == []
        assert (ids, comments, pos) == snapshot
    else:
        assert pos["versioned_identities"] == expected
        assert [[a["comment"] for a in batch] for batch in posted] == [
            [f"IBKR#v2#{source}:TRADE:{tid}"] for source in ("U1", "U2") for tid in ("B", "S")]



def test_v2_accepted_state_simulated_manual_match_preserves_snapshot(env, caplog):
    from copy import deepcopy

    env.setenv("DRY_RUN", "true")
    env.setenv("IBKR_ACCOUNT_IDS", "U1")
    env.setenv("IBKR_QUERY_IDS", "q1")
    ids, comments, pos = set(), set(), positions({(ACC, "KO"): 10})
    pos["manual_buys"][(ACC, "KO")].append(["2026-08-01", 10])
    snapshot = deepcopy((ids, comments, pos))
    env.setattr(app, "load_mapping", lambda path: {})
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (ids, comments, pos))
    env.setattr(app, "ghost_find_account_id", lambda *args: ACC)
    env.setattr(app, "fetch_flex_report", lambda *args: report(trade_xml("B")))
    env.setattr(app, "ghost_update_cash_balance", lambda *args: True)
    env.setattr(requests, "post", lambda *args, **kwargs: pytest.fail("simulation sent POST"))
    assert app.main() == 0
    assert "IBKR#v2#U1:TRADE:B" in caplog.text
    assert (ids, comments, pos) == snapshot


@pytest.mark.parametrize("mode", ["payment_blank", "payment_missing", "wrong_account", "unsafe", "too_long"])
def test_v2_event_partition_identity_failure_precedes_every_financial_write(monkeypatch, mode):
    root = ET.fromstring(structured_input_xml())
    row = root.find(".//CashTransaction")
    if mode == "payment_blank":
        row.set("actionID", "")
    elif mode == "payment_missing":
        del row.attrib["actionID"]
    elif mode == "wrong_account":
        row.set("accountId", "U2")
    else:
        row.set("actionID", "bad:id" if mode == "unsafe" else "a" * 2000)
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    assert w.run()[1] is False
    assert w.activities == [] and w.cash_calls == []
    assert w.pos["versioned_identities"] == set()


@pytest.mark.parametrize("failure", ["tax", "payment", "negative", "day", "security_key", "tax_security_key", "tax_day"])
def test_v2_partition_isolation_safe_sales_cash_and_later_accounts_continue(env, caplog, failure):
    env.setenv("GHOST_ACCOUNT_NAMES", "A,B")
    root = ET.fromstring(report(trade_xml("BUY") + trade_xml("SELL", "SELL", 4), div_xml()))
    cash_section = root.find(".//CashTransactions")
    if failure == "tax":
        attrs = dict(cash_section[0].attrib, type="Withholding Tax", amount="-3")
        del attrs["actionID"]
    elif failure == "negative":
        attrs = dict(cash_section[0].attrib, actionID="negative", amount="-1")
    elif failure == "day":
        attrs = dict(cash_section[0].attrib, dateTime="20260716;120000 EST")
    elif failure == "security_key":
        attrs = dict(cash_section[0].attrib, isin="")
    elif failure == "tax_security_key":
        attrs = dict(cash_section[0].attrib, type="Withholding Tax", amount="-3", isin="")
    elif failure == "tax_day":
        attrs = dict(cash_section[0].attrib, type="Withholding Tax", amount="-3",
                     dateTime="20260716;120000 EST")
    else:
        attrs = dict(cash_section[0].attrib, conid="conflict")
    ET.SubElement(cash_section, "CashTransaction", attrs)
    reports = {"q1": ET.tostring(root, encoding="unicode"),
               "q2": report(trade_xml("BUY"), div_xml(), source_account="U2")}
    pos = positions({("gf-A", "KO"): 10})
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (set(), set(), pos))
    env.setattr(app, "fetch_flex_report", lambda token, qid: reports[qid])
    env.setattr(app, "ghost_find_account_id", lambda cfg, name: f"gf-{name}")
    imported, cash = [], []
    env.setattr(app, "ghost_import_activities",
                lambda cfg, rows: imported.extend(rows) or (list(rows), True))
    env.setattr(app, "ghost_update_cash_balance",
                lambda cfg, account, balance, currency: cash.append(account) or True)
    # Any accidental real service call fails locally.
    env.setattr(requests, "get", lambda *a, **k: pytest.fail("unexpected HTTP GET"))
    env.setattr(requests, "post", lambda *a, **k: pytest.fail("unexpected HTTP POST"))
    env.setattr(requests, "put", lambda *a, **k: pytest.fail("unexpected HTTP PUT"))
    assert app.main() == 1
    assert [(a["accountId"], a["type"]) for a in imported] == [
        ("gf-A", "BUY"), ("gf-A", "SELL"), ("gf-B", "BUY"), ("gf-B", "DIVIDEND")]
    assert cash == ["gf-A", "gf-B"]
    assert ("U1", "IBKR#v2#U1:DIVIDEND:A1") not in pos["versioned_identities"]
    assert "1 of 2 account(s): U1" in caplog.text


def test_v2_event_partition_prevalidates_all_actions_before_group_dispatch(monkeypatch):
    root = ET.fromstring(report(divs=div_xml() + div_xml().replace('actionID="A1"', 'actionID="A2"')))
    root.findall(".//ChangeInDividendAccrual")[1].set("quantity", "invalid")
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    assert w.run()[1] is True  # Existing quantity rejection keeps its local outcome.
    assert w.activities == [] and w.pos["versioned_identities"] == set()
    assert w.cash_calls == [(ACC, 100.5)]


def test_v2_partition_isolation_tax_only_retains_not_payable_outcome(monkeypatch, caplog):
    root = ET.fromstring(report(trade_xml("SAFE"), div_xml()))
    row = root.find(".//CashTransaction")
    row.set("type", "Withholding Tax")
    row.set("amount", "-3")
    row.set("actionID", "")
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    assert w.run()[1] is True
    assert [a["type"] for a in w.activities] == ["BUY"]
    assert w.cash_calls == [(ACC, 100.5)]
    assert "without a dividend" in caplog.text


def test_v2_event_partition_equal_actions_remain_independent_across_source_accounts(monkeypatch):
    w = World(monkeypatch, report(divs=div_xml()))
    assert w.run()[1] is True
    first = dict(w.activities[0])
    monkeypatch.setattr(app, "fetch_flex_report", w._fetch(report(divs=div_xml(), source_account="U2")))
    assert w.run(ids=w.ids, comments=w.comments, pos=w.pos, source_account="U2")[1] is True
    assert [a["comment"] for a in w.activities] == [
        "IBKR#v2#U1:DIVIDEND:A1", "IBKR#v2#U2:DIVIDEND:A1"]
    assert w.activities[0] == first and w.comments == set()
    assert w.pos["qty"] == {} and len(w.pos["versioned_identities"]) == 2


# Synthetic qualification does not certify vendor lifetime or an image.
@pytest.mark.parametrize("trade_generation", ["absent", "legacy", "v2-own", "v2-other", "BD-v1", "BD-v2", "BD-v3", "DEGIRO"])
@pytest.mark.parametrize("dividend_generation", ["absent", "isin", "raw", "resolved", "complete", "partial"])
@pytest.mark.parametrize("placement", ["same", "moved", "inactive"])
def test_v2_release_compatibility_mixed_history_matrix(
        monkeypatch, trade_generation, dividend_generation, placement):
    destination = ACC if placement != "moved" else "previous-destination"

    def stored(comment, kind):
        return {"comment": comment, "type": kind, "quantity": 100 if kind == "DIVIDEND" else 10,
                "unitPrice": 0.25 if kind == "DIVIDEND" else 60, "fee": 0,
                "accountId": destination, "isDraft": placement == "inactive",
                "date": "2026-07-15T00:00:00Z" if kind == "DIVIDEND" else "2026-08-01T10:00:00Z",
                "assetProfile": {"symbol": "KO.N", "isin": ISIN_KO, "dataSource": "YAHOO"}}

    trade_comments = {"legacy": "IBKR#T1", "v2-own": "IBKR#v2#U1:TRADE:T1",
                      "v2-other": "IBKR#v2#U2:TRADE:T1", "BD-v1": "BD#v1#account#" + "a" * 64,
                      "BD-v2": "BD#v2#account#" + "b" * 64,
                      "BD-v3": "BD#v3#U1:TRADE:T1", "DEGIRO": "DEGIRO#123:TRADE:1"}
    rows = [] if trade_generation == "absent" else [stored(trade_comments[trade_generation], "BUY")]
    if dividend_generation in ("isin", "raw", "resolved"):
        key = {"isin": ISIN_KO, "raw": "KO", "resolved": "KO.N"}[dividend_generation]
        rows.append(stored(f"dividend#{key}#2026-07-15", "DIVIDEND"))
    elif dividend_generation in ("complete", "partial"):
        for action in (["A1", "A2"] if dividend_generation == "complete" else ["A1"]):
            rows.append(stored(f"IBKR#v2#U1:DIVIDEND:{action}", "DIVIDEND"))
    original = deepcopy(rows)
    monkeypatch.setattr(requests, "get", lambda *a, **k: type("Response", (), {
        "status_code": 200, "json": lambda self: {"count": len(rows), "activities": rows},
        "raise_for_status": lambda self: None})())
    monkeypatch.setattr(requests.sessions.Session, "request",
                        lambda *a, **k: pytest.fail("unexpected network"))
    ids, comments, pos = ghostfolio.ghost_get_existing_orders(CFG)
    world = World(monkeypatch, report(trade_xml("T1"), div_xml(amount="15")
                  + div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"')))
    mapping = {ISIN_KO: "KO.N"}
    assert world.run(ids=ids, comments=comments, pos=pos, mapping=mapping)[1] is (
        dividend_generation != "partial")
    manual_match = trade_generation in ("BD-v1", "BD-v2", "BD-v3", "DEGIRO") and placement == "same"
    expected = [] if trade_generation in ("legacy", "v2-own") or manual_match else ["IBKR#v2#U1:TRADE:T1"]
    historical_match = dividend_generation in ("isin", "raw", "resolved") and placement != "moved"
    if dividend_generation not in ("complete", "partial") and not historical_match:
        expected += ["IBKR#v2#U1:DIVIDEND:A1", "IBKR#v2#U1:DIVIDEND:A2"]
    assert sorted(a["comment"] for a in world.activities) == sorted(expected)
    assert rows == original
    world.imported.clear()
    assert world.run(ids=world.ids, comments=world.comments, pos=world.pos, mapping=mapping)[1] is (
        dividend_generation != "partial")
    assert world.activities == []
    assert len(world.cash_calls) == 2


@pytest.mark.parametrize("fault,expected_ok,reason", [
    ("replacement", False, "action-context conflict"),
    ("reuse-multiple-days", False, "source action split across cash groups"),
    ("missing-account", False, "Trade account differs"),
    ("incomplete-window", True, "quantity"),
    ("conflicting-quantity", True, "contradictory payment reversal evidence"),
    ("missing-tax-action", False, "withholding association"),
])
def test_v2_source_qualification_counterexamples(monkeypatch, caplog, fault, expected_ok, reason):
    root = ET.fromstring(report(trade_xml("SAFE"), div_xml()))
    if fault == "reuse-multiple-days":
        root = ET.fromstring(report(trade_xml("SAFE"), div_xml() + div_xml(date="20260716")))
    elif fault == "missing-account":
        root.find(".//Trade").attrib.pop("accountId")
    elif fault == "incomplete-window":
        root.find(".//ChangeInDividendAccruals").clear()
    elif fault == "conflicting-quantity":
        extra = deepcopy(root.find(".//ChangeInDividendAccrual"))
        extra.set("quantity", "101")
        root.find(".//ChangeInDividendAccruals").append(extra)
    elif fault == "missing-tax-action":
        tax = deepcopy(root.find(".//CashTransaction"))
        tax.set("type", "Withholding Tax")
        tax.set("amount", "-1")
        tax.attrib.pop("actionID")
        root.find(".//CashTransactions").append(tax)
    world = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    pos = positions()
    if fault == "replacement":
        pos["versioned_identities"].add(("U1", "IBKR#v2#U1:DIVIDEND:OLD"))
    assert world.run(pos=pos)[1] is expected_ok
    assert all(a["type"] == "BUY" for a in world.activities)
    assert len(world.activities) == (0 if fault == "missing-account" else 1)
    assert len(world.cash_calls) == (0 if fault == "missing-account" else 1)
    assert reason in caplog.text


@pytest.mark.parametrize("changed", [False, True])
def test_v2_source_qualification_repeated_and_conflicting_trade_ids(monkeypatch, changed):
    world = World(monkeypatch, report(trade_xml("T1") + trade_xml("T1", qty=11 if changed else 10)))
    assert world.run()[1] is (not changed)
    assert [a["comment"] for a in world.activities] == ([] if changed else ["IBKR#v2#U1:TRADE:T1"])


@pytest.mark.parametrize("account", ["U1", "U2"])
def test_v2_source_qualification_equal_ids_remain_account_scoped(monkeypatch, account):
    world = World(monkeypatch, report(trade_xml("T1"), div_xml(), source_account=account))
    pos = positions(versioned_identities={("U1", "IBKR#v2#U1:TRADE:T1"),
                                         ("U1", "IBKR#v2#U1:DIVIDEND:A1")})
    assert world.run(pos=pos, source_account=account)[1] is True
    assert sorted(a["comment"] for a in world.activities) == (
        [] if account == "U1" else ["IBKR#v2#U2:DIVIDEND:A1", "IBKR#v2#U2:TRADE:T1"])


@pytest.mark.parametrize("amount", ["25", "30"])
def test_v2_source_qualification_retained_identity_is_not_financial_reconciliation(monkeypatch, amount):
    world = World(monkeypatch, report(divs=div_xml()))
    assert world.run()[1] is True
    world.imported.clear()
    monkeypatch.setattr(app, "fetch_flex_report", lambda *a: report(divs=div_xml(amount=amount)))
    assert world.run(pos=world.pos)[1] is True
    assert world.activities == []  # Exact stored identities remain trusted.
    # This limit cannot certify that an unobserved vendor revision is safe.


@pytest.mark.parametrize("existing", [set(), {"T1"}])
def test_operator_action_inventory_mapping_trade_survives_dedup(existing):
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    out = new_run_outcome()
    for source in ("U1", "U2"):
        xml = report(trade_xml("T1")).replace('accountId="U1"', f'accountId="{source}"')
        for _ in range(2):
            activities, _, _, ok = app.select_account_activities(
                xml, source, ACC, {}, set(existing), set(), positions(), outcome=out)
            assert ok
            assert len(activities) == int(not existing)
    assert len(out["actions"]["mapping_unverified"]) == 2
    resolved = new_run_outcome()
    app.select_account_activities(report(trade_xml("T1")), "U1", ACC, {ISIN_KO: "KO"},
                                  {"T1"}, set(), positions(), outcome=resolved)
    assert resolved["actions"] == {}


def test_operator_action_inventory_trade_invalid_and_normal_exclusions():
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    out = new_run_outcome()
    activities, _, _, ok = app.select_account_activities(
        report(trade_xml("T1").replace('tradePrice="60"', 'tradePrice="bad"')),
        "U1", ACC, {ISIN_KO: "KO"}, set(), set(), positions(), outcome=out)
    assert not ok and not activities
    assert out["actions"]["trade_invalid"] == {"U1:T1"}


@pytest.mark.parametrize("mode", ["missing", "empty", "conflict", "short"])
def test_operator_action_inventory_dividend_selection_unchanged(mode):
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    xml = structured_input_xml(mode)
    out = new_run_outcome()
    args = (xml, "U1", ACC, {ISIN_KO: "KO", ISIN_PEP: "PEP"}, set(), set())
    baseline = app.select_account_activities(*args, positions())
    reported = app.select_account_activities(*args, positions(), outcome=out)
    assert reported == baseline
    assert out["actions"]["dividend_rejected"]


@pytest.mark.parametrize("dry,cash_ok,missing,expected", [(False, True, False, "request reported successful"),
    (True, True, False, "simulated"), (False, False, False, "uncertain/failed"),
    (False, True, True, "not updated")])
def test_operator_action_result_independent_cash(monkeypatch, caplog, dry, cash_ok, missing, expected):
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    caplog.set_level(logging.INFO)
    xml = report(trade_xml("T1"))
    if missing:
        xml = xml.replace('currency="BASE_SUMMARY"', 'currency="USD"')
    w = World(monkeypatch, xml, cash_ok=cash_ok)
    out = new_run_outcome()
    cfg = {**CFG, "dry_run": dry, "_corporate_outcome": out}
    _, ok = app.process_account(cfg, "U1", "q1", "IBKR", {ISIN_KO: "KO"}, set(), set(), positions())
    app.finalize_run(out, int(not ok))
    assert expected in caplog.text
    assert ("simulated proposals=1" if dry else "accepted imports=1") in caplog.text
    assert "independent balance readback" not in caplog.text
    assert len(w.cash_calls) == int(not missing)


def test_operator_action_result_early_failure_has_no_invented_zeros(monkeypatch, caplog):
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    caplog.set_level(logging.INFO)
    out = new_run_outcome()
    app.finalize_run(out, 1)
    assert "Cycle result: failure" in caplog.text
    assert "imports=unavailable" in caplog.text and "cash=unavailable" in caplog.text
    assert "notification=disabled" in caplog.text


@pytest.mark.parametrize("tag,field", [("Trade", "dateTime"), ("CashTransaction", "dateTime"),
    ("CorporateAction", "dateTime"), ("ChangeInDividendAccrual", "dateTime"),
    ("ChangeInDividendAccrual", "date"), ("ChangeInDividendAccrual", "payDate"),
    ("ChangeInDividendAccrual", "reportDate")])
@pytest.mark.parametrize("suffix", ["JST", "UTC", "EST5EDT1", "E S T", "+05:00"])
def test_historical_diagnostic_preflight_unknown_token_blocks_every_write(monkeypatch, tag, field, suffix):
    root = ET.fromstring(report(trades=trade_xml("T1"), divs=div_xml()))
    statement = root.find(".//FlexStatement")
    row = ET.SubElement(statement, tag, **{field: "20260113;231127 " + suffix})
    if tag == "CashTransaction":
        row.set("type", "Other Fees")  # No suffix required, but unknown tokens still fail.
    w = World(monkeypatch, ET.tostring(root, encoding="unicode"))
    def denied(*args, **kwargs):
        raise AssertionError("Unexpected HTTP request, including platform update")
    monkeypatch.setattr(requests.sessions.Session, "request", denied)
    cfg = {**CFG, "ghost_platform_id": "synthetic-platform"}
    assert app.process_account(cfg, "U1", "q1", "IBKR", {}, set(), set(), positions()) == ({}, False)
    assert w.imported == [] and w.cash_calls == []
    assert cfg["dry_run"] is False


@pytest.mark.parametrize("tag", ["Trade", "CashTransaction", "ChangeInDividendAccrual", "CorporateAction"])
@pytest.mark.parametrize("raw", ["20260113;231127 EST", "20260713;231127 EDT", "20260113;231127", "2026-01-13, 23:11:27"])
def test_historical_diagnostic_preflight_supported_tokens_and_legacy_forms(tag, raw):
    xml = f'<FlexQueryResponse><{tag} dateTime="{raw}"/></FlexQueryResponse>'
    assert ibkr.flex_provenance_failures(xml) == {}


@pytest.mark.parametrize("tag", ["Trade", "CashTransaction", "ChangeInDividendAccrual", "CorporateAction"])
def test_historical_diagnostic_preflight_invalid_unqualified_row_keeps_existing_rejection(tag):
    xml = f'<FlexQueryResponse><{tag} dateTime="garbage"/></FlexQueryResponse>'
    assert ibkr.flex_provenance_failures(xml) == {}


@pytest.mark.parametrize("failure, expected", [
    ("send", "RuntimeError: IBKR SendRequest failed: Statement is not available."),
    ("mismatch", "RuntimeError: Source account mismatch"),
    ("parse", "ParseError: unclosed token"),
    ("transport", "ConnectionError: Request failed"),
])
def test_flex_acquisition_failure_reports_redacted_reason(env, caplog, failure, expected):
    from urllib.parse import quote, quote_plus
    token = "SYNTHETIC token/+secret"
    query = "QUERY-PRIVATE-123"
    env.setenv("IBKR_TOKEN", token)
    env.setenv("IBKR_ACCOUNT_IDS", "U1")
    env.setenv("IBKR_QUERY_IDS", query)
    env.setenv("GHOST_ACCOUNT_NAMES", "A")
    env.setenv("APPRISE_URLS", '["json://notify.invalid/hook"]')
    env.setattr(app, "ghost_get_existing_orders", lambda cfg: (set(), set(), positions()))
    env.setattr(app, "ghost_find_account_id", lambda *args: pytest.fail("lookup after failure"))
    env.setattr(app, "ghost_import_activities", lambda *args: pytest.fail("import after failure"))
    env.setattr(app, "ghost_update_cash_balance", lambda *args: pytest.fail("cash after failure"))
    if failure == "send":
        response = requests.Response()
        response._content = (b"<FlexStatementResponse><Status>Fail</Status>"
                             b"<ErrorMessage>Statement is not available.</ErrorMessage>"
                             b"</FlexStatementResponse>")
        env.setattr(ibkr, "_ibkr_get", lambda *args, **kwargs: response)
    elif failure == "transport":
        def fetch(*args):
            raise requests.ConnectionError(
                "Request failed https://broker.invalid/flex?t=" + quote_plus(token)
                + "&q=" + query + "&other=QUERY-CANARY\n"
                + token + " " + quote(token, safe="") + " " + query)
        env.setattr(app, "fetch_flex_report", fetch)
    else:
        xml = "<broken" if failure == "parse" else report(source_account="OBSERVED-PRIVATE")
        env.setattr(app, "fetch_flex_report", lambda *args: xml)
    notifications = []
    env.setattr(app, "send_notification",
                lambda settings, title, body: notifications.append((title, body)) or "sent")
    assert app.main() == 1
    assert len(notifications) == 1
    title, body = notifications[0]
    assert title == "ghostfolio-ibkr-sync: run failed"
    assert "Accounts failed: 1 of 1." in body
    assert "- account: account_failed (account #1)" in body
    assert "Details are in the container log." in body
    assert expected in body
    acquisition_log = next(r.getMessage() for r in caplog.records
                           if "Source report acquisition/validation failed" in r.getMessage())
    assert expected in acquisition_log
    assert len(acquisition_log.splitlines()) == 1
    for secret in (token, quote(token, safe=""), quote_plus(token), query,
                   "?t=", "&q=", "QUERY-CANARY", "OBSERVED-PRIVATE"):
        assert secret not in caplog.text
        assert secret not in body


def test_corporate_hold_result_unavailable_state_cannot_verify_review(monkeypatch, tmp_path):
    import yaml
    from test_corporate_actions import action, offline_runtime, trade_report
    from ghostfolio_ibkr_sync import corporate_actions as ca

    tmp_path.chmod(0o700)
    row = action(type="MERGER", isin="US0000000001", symbol="UNRELATED")
    evidence = tmp_path / "review.yaml"
    evidence.write_text(yaml.safe_dump({
        "version": 1, "events": {}, "reviewed": {"SOURCE": {"EVENT1": {"sha256": ca.event_digest([row])}}},
    }))
    evidence.chmod(0o600)
    code, outcome, _, _, writes, _ = offline_runtime(
        monkeypatch, tmp_path, trade_report(action_rows=[row], cash=True), mode="false", state=False,
        evidence=evidence, mapping={"US0000000001": "UNRELATED"},
    )
    assert code == 1
    assert [f["reason"] for f in outcome["failures"]] == ["account_guard", "trade_hold"]
    assert [verb for verb, _, _ in writes] == ["PUT"]
