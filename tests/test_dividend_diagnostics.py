"""Offline historical dividend comparisons using synthetic broker/API evidence."""
import re
import json
from decimal import Decimal

import pytest

import requests
import logging
from _sync_helpers import (
    ACC,
    CFG,
    ISIN_KO,
    comparison,
    destination,
    div_xml,
    read,
    report,
    structured_input_xml,
)
from ghostfolio_ibkr_sync import diagnostics, ghostfolio, ibkr


def test_historical_diagnostic_coherent_whole_payment(monkeypatch):
    findings = comparison(monkeypatch, [destination()])
    assert len(findings) == 1
    assert findings[0]["category"] == "coherent_single"
    assert findings[0]["activity_ids"] == ["dividend-1"]
    assert findings[0]["source_quantity"] == Decimal(100)
    assert findings[0]["gross_delta"] == findings[0]["fee_delta"] == 0
    assert findings[0]["currency_provenance"] == "activity"


def test_historical_diagnostic_coherent_source_components_consolidated(monkeypatch):
    xml = report(divs=div_xml(amount="15") + div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"'))
    findings = comparison(monkeypatch, [destination()], xml)
    assert findings[0]["category"] == "coherent_single"
    assert findings[0]["quantity"] == Decimal(100)  # never sum component quantities
    assert findings[0]["source_gross"] == Decimal(25)


def test_historical_diagnostic_coherent_no_amount_based_component_partition(monkeypatch):
    xml = report(divs=div_xml(amount="15") + div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"'))
    findings = comparison(monkeypatch, [destination(unitPrice=0.15), destination(id="dividend-2", unitPrice=0.10)], xml)
    assert len(findings) == 1
    assert findings[0]["category"] == "uncertain"
    assert findings[0]["reason"] == "component partition identity not proven"


def test_historical_diagnostic_coherent_retains_json_before_float_decoding(monkeypatch):
    row = destination()
    wire = json.dumps({"activities": [row], "count": 1}).replace('"unitPrice": 0.25', '"unitPrice": 0.250000000000000000001')
    _, _, positions = read(monkeypatch, [row], wire)
    raw = positions["dividend_evidence"][0]
    assert raw["activity"]["unitPrice"] == Decimal("0.250000000000000000001")
    finding = diagnostics.historical_dividend_comparison(ibkr.parse_cash_dividends(report(divs=div_xml())), ACC, {}, positions)[0]
    assert finding["gross_delta"] == Decimal("0.000000000000000000100")
    assert finding["category"] == "differences"


def test_historical_diagnostic_coherent_reader_preserves_tuple_and_indexes(monkeypatch):
    rows = [destination(), destination(id="buy-1", type="BUY", quantity=0.1234567890123456789,
                                      comment="IBKR#buy-1"), destination(id="sell-1", type="SELL", quantity=0.02,
                                                                         comment=None)]
    live = read(monkeypatch, rows, dry=False)
    dry = read(monkeypatch, rows)
    assert len(live) == len(dry) == 3
    assert live[:2] == dry[:2]
    assert all(dry[2][key] == value for key, value in live[2].items())
    assert "dividend_evidence" not in live[2]
    assert isinstance(dry[2]["qty"][(ACC, "KO")], float)
    assert len(dry[2]["dividend_evidence"]) == 1


def test_versioned_identity_reader_retains_dividends_for_report_only(monkeypatch):
    row = destination(comment="IBKR#v2#U1:DIVIDEND:A1\n\nRetained note")
    _, comments, positions = read(monkeypatch, [row])
    assert comments == set()
    assert dict(positions["dividend_dates"]) == {}
    assert "dividend_evidence" not in read(monkeypatch, [row], dry=False)[2]

    source = ibkr.parse_cash_dividends(report(divs=div_xml()))
    findings = diagnostics.historical_dividend_comparison(source, ACC, {}, positions)
    assert len(findings) == 1
    assert findings[0]["activity_ids"] == ["dividend-1"]
    assert findings[0]["category"] == "coherent_single"


@pytest.mark.parametrize("comment,account", [
    ("IBKR#v2#U1:DIVIDEND:OTHER", ACC),
    ("IBKR#v2#U2:DIVIDEND:A1", ACC),
    ("IBKR#v2#U1:DIVIDEND:A1", "other-destination"),
], ids=["other-action", "other-source-account", "other-destination-account"])
def test_versioned_dividend_report_flags_missing_action(monkeypatch, comment, account):
    row = destination(comment=comment, accountId=account)
    findings = comparison(monkeypatch, [row])
    assert findings[0]["activity_ids"] == []
    assert findings[0]["readable"]["label"] == "possibly missing in Ghostfolio"
    assert findings[0]["readable"]["class"] == "to_check"
    assert "proximity" not in findings[0]


def test_versioned_dividend_report_normalizes_pence_gross_and_fee(monkeypatch):
    payment = div_xml(amount="7.37").replace('currency="USD"', 'currency="GBP"')
    tax = payment.replace('type="Dividends"', 'type="Withholding Tax"').replace('amount="7.37"', 'amount="-1.47"')
    row = destination(comment="IBKR#v2#U1:DIVIDEND:A1", currency="GBp", unitPrice=7.37, fee=147)
    findings = comparison(monkeypatch, [row], report(divs=payment + tax))
    assert findings[0]["category"] == "coherent_single"
    assert findings[0]["source_currency"] == "GBP"
    assert findings[0]["gross_delta"] == findings[0]["fee_delta"] == 0


@pytest.mark.parametrize("scenario, expected, to_check", [
    ("equal", "total equal to IBKR, split over 2 rows", 0),
    ("fee-differs", "amount difference", 1),
    ("other-date", "uncertain", 1),
    ("mixed-source-currencies", "uncertain", 1),
    ("partial", "uncertain", 1),
    ("partial-with-equal-money", "uncertain", 1),
    ("repeated-action", "uncertain", 1),
])
def test_versioned_dividend_report_split_totals(monkeypatch, scenario, expected, to_check):
    first = div_xml(amount="1500").replace('currency="USD"', 'currency="JPY"')
    second = first.replace('amount="1500"', 'amount="3000"').replace('actionID="A1"', 'actionID="A2"')
    tax = first.replace('type="Dividends"', 'type="Withholding Tax"').replace('amount="1500"', 'amount="-689"')
    rows = [
        destination(comment="IBKR#v2#U1:DIVIDEND:A1", currency="JPY", unitPrice=15, fee=230),
        destination(id="dividend-2", comment="IBKR#v2#U1:DIVIDEND:A2",
                    currency="JPY", unitPrice=30, fee=459),
    ]
    if scenario == "fee-differs":
        rows[1]["fee"] = 458
    elif scenario == "other-date":
        rows[1]["date"] = "2026-07-16T00:00:00Z"
    elif scenario == "mixed-source-currencies":
        second = second.replace('currency="JPY"', 'currency="USD"')
    elif scenario == "partial":
        # Two destination amounts still sum to source gross and fee, but one action is missing.
        second = (second.replace('amount="3000"', 'amount="2800"')
                  + second.replace('amount="3000"', 'amount="200"').replace('actionID="A2"', 'actionID="A3"'))
    elif scenario == "repeated-action":
        first = first.replace('amount="1500"', 'amount="4500"')
        second = ""
        rows[1]["comment"] = rows[0]["comment"]
    elif scenario == "partial-with-equal-money":
        rows = [destination(comment="IBKR#v2#U1:DIVIDEND:A1", currency="JPY", unitPrice=45, fee=689)]
    findings = comparison(monkeypatch, rows, report(divs=first + second + tax))
    assert len(findings) == 1
    finding = findings[0]
    assert finding["activity_ids"] == [row["id"] for row in rows]
    assert finding["readable"]["label"] == expected
    counts = diagnostics.log_historical_dividend_comparison(findings, ACC)
    assert counts == {"to_check": to_check, "informational": 1 - to_check, "noise": 0}
    if scenario == "equal":
        block = diagnostics.format_historical_dividend_finding(finding, ACC)
        assert "Difference (Ghostfolio minus IBKR): gross +0 JPY, fee +0 JPY" in block
        assert "Action: No action needed." in block
    elif scenario == "partial-with-equal-money":
        block = diagnostics.format_historical_dividend_finding(finding, ACC)
        assert "incomplete versioned dividend action coverage" in block
        assert "Proposed match" not in block


def test_versioned_dividend_report_leaves_unidentified_same_day_row_uncertain(monkeypatch):
    rows = [destination(comment="IBKR#v2#U1:DIVIDEND:A1"),
            destination(id="manual", comment="Imported by hand", unitPrice=0.1)]
    source, unmatched = comparison(monkeypatch, rows)
    assert source["readable"]["class"] == "coherent"
    assert unmatched["readable"]["label"] == "uncertain"
    assert "delete" not in diagnostics.format_historical_dividend_finding(unmatched, ACC)


def test_versioned_dividend_report_clamps_withholding_per_action(monkeypatch):
    first = div_xml(amount="15")
    second = div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"')
    tax = first.replace('type="Dividends"', 'type="Withholding Tax"').replace('amount="15"', 'amount="-3"')
    refund = second.replace('type="Dividends"', 'type="Withholding Tax"').replace('amount="10"', 'amount="2"')
    rows = [destination(comment="IBKR#v2#U1:DIVIDEND:A1", unitPrice=0.15, fee=3),
            destination(id="dividend-2", comment="IBKR#v2#U1:DIVIDEND:A2", unitPrice=0.10)]
    finding, = comparison(monkeypatch, rows, report(divs=first + second + tax + refund))
    assert finding["readable"]["class"] == "information"
    assert finding["source_fee"] == 3 and finding["fee_delta"] == 0
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "IBKR fee after netting all withholding: 1.00 USD" in block


def test_v2_generation_dedup_raw_historical_comment_remains_visible_with_mapping(monkeypatch):
    row = destination(comment="dividend#KO#2026-07-15", date="2026-07-10T00:00:00Z")
    _, comments, pos = read(monkeypatch, [row])
    source = ibkr.parse_cash_dividends(report(divs=div_xml()))
    finding = diagnostics.historical_dividend_comparison(
        source, ACC, {ISIN_KO: "MAPPED"}, pos, existing_dividend_comments=comments)[0]
    assert finding["category"] == "uncertain"
    assert finding["activity_ids"] == [row["id"]]
    assert finding["reason"] == "inactive, unsupported or conflicting security/date identity"


@pytest.mark.parametrize("currency,profile_currency,provenance", [
    ("USD", "EUR", "activity"), (None, "USD", "assetProfile"),
])
def test_historical_diagnostic_coherent_currency_provenance(monkeypatch, currency, profile_currency, provenance):
    row = destination(currency=currency)
    row["assetProfile"]["currency"] = profile_currency
    finding = comparison(monkeypatch, [row])[0]
    assert finding["category"] == "coherent_single"
    assert finding["denomination"] == "USD"
    assert finding["currency_provenance"] == provenance


def test_historical_diagnostic_coherent_legacy_profile_precedence(monkeypatch):
    row = destination(currency=None)
    row["SymbolProfile"] = row.pop("assetProfile")
    finding = comparison(monkeypatch, [row])[0]
    assert finding["category"] == "coherent_single"
    assert finding["currency_provenance"] == "SymbolProfile"
    row["assetProfile"] = {**row["SymbolProfile"], "currency": "EUR"}
    assert comparison(monkeypatch, [row])[0]["category"] == "uncertain"


@pytest.mark.parametrize("currency,reason", [
    ("", "missing currency"), ("AAA", "unsupported currency"), (False, "missing currency")])
def test_coherent_dividend_currency_invalid_never_falls_back(monkeypatch, currency, reason):
    finding = comparison(monkeypatch, [destination(currency=currency)])[0]
    assert finding["category"] == "uncertain"
    assert finding["reason"] == reason


def test_historical_diagnostic_coherent_unavailable_wire_is_uncertain(monkeypatch):
    from types import SimpleNamespace
    row = destination()
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: SimpleNamespace(
        status_code=200, raise_for_status=lambda: None, json=lambda: {"activities": [row], "count": 1}))
    _, _, positions = ghostfolio.ghost_get_existing_orders({**CFG, "dry_run": True})
    finding = diagnostics.historical_dividend_comparison(ibkr.parse_cash_dividends(report(divs=div_xml())), ACC, {}, positions)[0]
    assert finding["category"] == "uncertain"
    assert finding["reason"] == "original JSON numeric evidence unavailable"


@pytest.mark.parametrize("currency,price", [("GBP", 0.25), ("GBp", 25)])
def test_historical_diagnostic_coherent_activity_denomination_over_profile(monkeypatch, currency, price):
    xml = report(divs=div_xml(symbol="KO.L").replace('currency="USD"', 'currency="GBP"'))
    row = destination(currency=currency, unitPrice=price)
    row["assetProfile"].update(symbol="KO.L", currency="GBp")
    finding = comparison(monkeypatch, [row], xml)[0]
    assert finding["category"] == "coherent_single"
    assert finding["denomination"] == currency
    assert finding["currency"] == "GBP"
    assert finding["currency_provenance"] == "activity"


def test_historical_diagnostic_coherent_decimal_decode_does_not_add_failures(monkeypatch):
    wire = json.dumps({"activities": [destination()], "count": 1}).replace(
        '"unitPrice": 0.25', '"unitPrice": 1e999999999999999999999999')
    _, comments, pos = read(monkeypatch, [], wire)
    assert comments == {(ACC, f"dividend#{ISIN_KO}#2026-07-15")}
    assert pos["dividend_evidence"][0]["exact_json"] is False


@pytest.mark.parametrize("mutation,error", [("count", "incomplete list"), ("quantity", "redacted"),
                                         ("profile", "invalid asset profile")])
def test_historical_diagnostic_coherent_reader_failures_unchanged(monkeypatch, mutation, error):
    row = destination()
    if mutation == "quantity":
        row["quantity"] = None
    if mutation == "profile":
        row["assetProfile"] = None
    wire = json.dumps({"activities": [row], "count": 2 if mutation == "count" else 1})
    with pytest.raises(RuntimeError, match=error):
        read(monkeypatch, [row], wire)


def test_historical_diagnostic_coherent_account_scoped(monkeypatch):
    assert comparison(monkeypatch, [destination(accountId="other")])[0]["category"] == "absent"


@pytest.mark.parametrize("changes", [{"isDraft": True}, {"date": "2026-07-16T00:00:00Z"}])
def test_historical_diagnostic_coherent_weak_identity_never_certifies(monkeypatch, changes):
    assert all(finding["category"] != "coherent_single"
               for finding in comparison(monkeypatch, [destination(**changes)]))


def representations(monkeypatch, rows, xml=None, identities=None, wire=None, reverse=False):
    """Supply independently known synthetic identities in internal evidence.

    These annotations are not API activity fields or a new public comment format.
    A real reader does not claim component/partition identity from amounts.
    """
    _, _, positions = read(monkeypatch, rows, wire)
    source = ibkr.parse_cash_dividends(xml or report(divs=div_xml()))
    for item, identity in zip(positions["dividend_evidence"], identities or []):
        item.update(identity)
    return diagnostics.historical_dividend_comparison(list(reversed(source)) if reverse else source,
                                          ACC, {}, positions)


def component(action):
    return ("U1", "1", "USD", action, "20260701")


def ordinary_bonus():
    return report(divs=div_xml(amount="15") + div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"'))


def test_representations_ordinary_bonus_complete_components(monkeypatch):
    finding = representations(monkeypatch,
        [destination(unitPrice=0.15), destination(id="bonus", unitPrice=0.1)], ordinary_bonus(),
        [{"representation": "components", "component": component("A1")},
         {"representation": "components", "component": component("A2")}])[0]
    assert finding["category"] == "coherent_components"
    assert finding["source_quantity"] == 100
    representation = finding["representations"][0]
    assert representation["quantity_deltas"] == [0, 0]  # not summed to 200
    assert representation["gross_delta"] == representation["fee_delta"] == 0
    assert len(representation["component_deltas"]) == 2


def test_representations_split_pil_is_one_component(monkeypatch):
    pil = div_xml(amount="10").replace('type="Dividends"', 'type="Payment In Lieu Of Dividends"')
    finding = representations(monkeypatch, [destination()], report(divs=div_xml(amount="15") + pil),
                             [{"representation": "payment", "component": component("A1")}])[0]
    assert finding["category"] == "coherent_components"
    assert finding["source_gross"] == 25
    assert finding["representations"][0]["component_deltas"][0]["gross_delta"] == 0


def test_representations_competing_complete_sets_with_discrepancies(monkeypatch):
    rows = [destination(id="whole", unitPrice=0.26), destination(id="ordinary", unitPrice=0.15),
            destination(id="bonus", unitPrice=0.1), destination(id="whole-2", quantity=99)]
    identities = [{"representation": "whole"},
                  {"representation": "split", "component": component("A1")},
                  {"representation": "split", "component": component("A2")},
                  {"representation": "other-whole"}]
    finding = representations(monkeypatch, rows, ordinary_bonus(), identities)[0]
    assert finding["category"] == "probable_repetition"
    first, second, third = finding["representations"]
    assert first["gross_delta"] == 1 and first["coherent"] is False
    assert second["coherent"] is True
    assert third["quantity_deltas"] == [-1] and third["gross_delta"] == Decimal("-0.25")
    assert third["coherent"] is False


def test_representations_component_vector_cannot_hide_offsetting_deltas(monkeypatch):
    finding = representations(monkeypatch,
        [destination(unitPrice=0.16), destination(id="bonus", unitPrice=0.09)], ordinary_bonus(),
        [{"representation": "split", "component": component("A1")},
         {"representation": "split", "component": component("A2")}])[0]
    assert finding["category"] == "differences"
    assert finding["gross_delta"] == 0
    assert [part["gross_delta"] for part in finding["representations"][0]["component_deltas"]] == [1, -1]


@pytest.mark.parametrize("identities", [
    [{"representation": "split", "component": component("A1")}],
    [{"representation": "split", "component": component("A1")},
     {"representation": "split", "component": component("A1")}],
    [{"representation": "split", "component": component("A1")},
     {"representation": "split", "component": component("unknown")}],
])
def test_representations_incomplete_or_duplicate_components_stay_uncertain(monkeypatch, identities):
    rows = [destination(id=f"row-{index}", unitPrice=0.125) for index in range(len(identities))]
    finding = representations(monkeypatch, rows, ordinary_bonus(), identities)[0]
    assert finding["category"] == "uncertain"
    assert finding["reason"] == "incomplete or conflicting component coverage"
    assert "representations" not in finding


def test_representations_without_identity_never_search_amount_subsets(monkeypatch):
    rows = [destination(id="ordinary", unitPrice=0.15), destination(id="bonus", unitPrice=0.1),
            destination(id="whole", unitPrice=0.25)]
    finding = representations(monkeypatch, rows, ordinary_bonus())[0]
    assert finding["category"] == "uncertain"
    assert finding["reason"] == "component partition identity not proven"


@pytest.mark.parametrize("reverse", [False, True])
def test_representations_contested_ownership_in_either_order(monkeypatch, reverse):
    # Same canonical reference, different source securities: neither group owns
    # the destination exclusively, even though the first security could match.
    other = div_xml().replace('conid="1"', 'conid="2"').replace('currency="USD"', 'currency="EUR"')
    # Supply separate synthetic source groups with the same canonical reference
    # to exercise globally contested ownership.
    source = [ibkr.parse_cash_dividends(report(divs=part))[0] for part in (div_xml(), other)]
    _, _, positions = read(monkeypatch, [destination()])
    findings = diagnostics.historical_dividend_comparison(source[::-1] if reverse else source, ACC, {}, positions)
    assert len(findings) == 2
    assert all(finding["category"] == "uncertain" for finding in findings)
    assert all(finding["reason"] == "contested destination ownership" for finding in findings)


def test_representations_globally_unique_distinct_groups(monkeypatch):
    xml = report(divs=div_xml() + div_xml(date="20260716"))
    rows = [destination(), destination(id="next-day", comment=f"dividend#{ISIN_KO}#2026-07-16",
                                      date="2026-07-16T00:00:00Z")]
    findings = representations(monkeypatch, rows, xml)
    assert [finding["category"] for finding in findings] == ["coherent_single", "coherent_single"]
    assert [finding["activity_ids"] for finding in findings] == [["dividend-1"], ["next-day"]]


def test_representations_fractional_quantity_and_sub_float_signed_deltas(monkeypatch):
    xml = report(divs=div_xml(amount="0.625")).replace('quantity="100"', 'quantity="2.5"')
    row = destination(quantity=2.5)
    wire = json.dumps({"activities": [row], "count": 1}).replace(
        '"unitPrice": 0.25', '"unitPrice": 0.249999999999999999999')
    finding = representations(monkeypatch, [row], xml, wire=wire)[0]
    assert finding["category"] == "differences"
    assert finding["quantity_delta"] == 0
    assert finding["gross_delta"] == Decimal("-0.0000000000000000000025")
    row["quantity"] = 2.75
    finding = representations(monkeypatch, [row], xml)[0]
    assert finding["quantity_delta"] == Decimal("0.25")
    assert finding["gross_delta"] == Decimal("0.0625")


@pytest.mark.parametrize("tax,refund,fee,expected_fee,delta", [
    ("-4", "1", 2, 3, -1), ("-1", "4", 1, 0, 1),
])
def test_representations_fee_convention_and_signed_tax_refunds(monkeypatch, tax, refund, fee, expected_fee, delta):
    taxes = "".join(div_xml(amount=amount).replace('type="Dividends"', 'type="Withholding Tax"')
                    for amount in (tax, refund))
    finding = representations(monkeypatch, [destination(fee=fee)], report(divs=div_xml() + taxes))[0]
    assert finding["source_fee"] == expected_fee
    assert finding["fee_delta"] == delta
    assert finding["signed_tax_total"] == Decimal(tax) + Decimal(refund)
    assert [row["amount"] for row in finding["signed_tax_rows"]] == [tax, refund]


@pytest.mark.parametrize("currency,profile_currency,price,provenance", [
    (None, "USD", 0.25, "assetProfile"), ("GBP", "GBp", 0.25, "activity"),
    ("GBp", "GBP", 25, "activity"),
])
def test_representations_currency_provenance_and_denomination(monkeypatch, currency, profile_currency, price, provenance):
    broker_currency = "USD" if currency is None else "GBP"
    xml = report(divs=div_xml().replace('currency="USD"', f'currency="{broker_currency}"'))
    row = destination(currency=currency, unitPrice=price)
    row["assetProfile"]["currency"] = profile_currency
    finding = representations(monkeypatch, [row], xml)[0]
    assert finding["category"] == "coherent_single"
    assert finding["currency_provenance"] == provenance
    assert finding["denomination"] == (currency or profile_currency)
    assert finding["gross_delta"] == 0


def test_representations_unsupported_currency_context_stays_uncertain(monkeypatch):
    finding = representations(monkeypatch, [destination(currency="AAA")])[0]
    assert finding["category"] == "uncertain"
    assert finding["reason"] == "unsupported currency"


@pytest.mark.parametrize("changes", [
    {"comment": "legacy KO dividend"},
    {"date": "2026-07-14T22:00:00Z"}, {"date": "2026-07-15T00:00:00+02:00"},
    {"isDraft": True}, {"isExcluded": True},
    {"assetProfile": {"symbol": "KO", "isin": ISIN_KO, "dataSource": "MANUAL"}},
    {"assetProfile": {"symbol": "PEP", "isin": ISIN_KO, "dataSource": "YAHOO"}},
])
def test_evidence_weak_history_is_accounted_without_certification(monkeypatch, changes):
    findings = comparison(monkeypatch, [destination(**changes)])
    assert sum(finding["source"] is not None for finding in findings) == 1
    assert any("dividend-1" in finding["activity_ids"] for finding in findings)
    assert all(finding["category"] in ("absent", "uncertain") for finding in findings)
    assert all("representations" not in finding for finding in findings)


@pytest.mark.parametrize("mode", ["old", "missing", "empty", "conflict", "short"])
def test_evidence_incomplete_source_quantity_is_uncertain(monkeypatch, mode):
    finding = comparison(monkeypatch, [destination()], structured_input_xml(mode))[0]
    assert finding["category"] == "uncertain"
    assert "source quantity" in finding["reason"]


@pytest.mark.parametrize("bounds,expected", [
    ('fromDate="20260701" toDate="20260731"', ("2026-07-01", "2026-07-31")),
    ("", None), ('fromDate="bad" toDate="20260731"', None),
    ('fromDate="2026071" toDate="20260731"', None),
    ('fromDate="20260701" toDate="2026073"', None),
    ('fromDate="２０２６０７０１" toDate="20260731"', None),
    ('fromDate="20260801" toDate="20260731"', None),
])
def test_evidence_window_requires_explicit_valid_bounds(bounds, expected):
    xml = report().replace('fromDate="20200101" toDate="20261231"', bounds)
    assert ibkr.historical_dividend_report_window(xml) == expected


def test_evidence_conflicting_statement_windows_are_not_inferred():
    xml = ('<R><FlexStatement fromDate="20260701" toDate="20260731"/>'
           '<FlexStatement fromDate="20260801" toDate="20260831"/></R>')
    assert ibkr.historical_dividend_report_window(xml) is None


@pytest.mark.parametrize("window,category", [(None, "uncertain"),
    (("2026-07-01", "2026-07-31"), "outside_window")])
def test_evidence_unmatched_older_history_and_empty_report(monkeypatch, window, category):
    _, _, pos = read(monkeypatch, [destination(date="2025-07-15T00:00:00Z")])
    findings = diagnostics.historical_dividend_comparison([], ACC, {}, pos, window)
    assert len(findings) == 1
    assert findings[0]["category"] == category
    assert findings[0]["source"] is None and findings[0]["activity_ids"] == ["dividend-1"]


def test_evidence_absent_destination_and_info_coverage(monkeypatch, caplog):
    findings = comparison(monkeypatch, [])
    assert len(findings) == 1 and findings[0]["category"] == "absent"
    caplog.set_level(logging.INFO)
    diagnostics.log_historical_dividend_comparison(findings, ACC)
    assert "source_groups=1 unmatched_destination=0" in caplog.text
    assert findings[0]["source"] in caplog.text and "no canonical destination identity" in caplog.text
    assert "1 to check, 0 informational, 0 noise" in caplog.text


def identity(findings):
    return {check["check"]: check for check in findings[0]["identity_checks"]}


def test_historical_diagnostic_identity_six_checks_expose_expected_observed(monkeypatch):
    finding = comparison(monkeypatch, [destination()])[0]
    checks = identity([finding])
    assert list(checks) == ["active", "id", "data_source", "symbol", "date", "isin"]
    assert all(check["status"] == "pass" for check in checks.values())
    assert checks["date"]["expected"] == "2026-07-15"
    assert checks["date"]["observed"] == {"utc": "2026-07-15", "local": "2026-07-15"}
    assert checks["isin"]["expected"] == checks["isin"]["observed"] == ISIN_KO
    assert finding["category"] == "coherent_single"


@pytest.mark.parametrize("changes,failed,observed", [
    ({"isDraft": True}, "active", False),
    ({"id": ""}, "id", ""),
    ({"assetProfile": {"symbol": "KO", "isin": ISIN_KO, "dataSource": "MANUAL"}}, "data_source", "MANUAL"),
    ({"assetProfile": {"symbol": "PEP", "isin": ISIN_KO, "dataSource": "YAHOO"}}, "symbol", "PEP"),
    ({"date": "2026-07-16T00:00:00Z"}, "date", {"utc": "2026-07-16", "local": "2026-07-16"}),
    ({"assetProfile": {"symbol": "KO", "isin": "US0000000002", "dataSource": "YAHOO"}}, "isin", "US0000000002"),
])
def test_historical_diagnostic_identity_each_check_fails_alone(monkeypatch, changes, failed, observed):
    finding = comparison(monkeypatch, [destination(**changes)])[0]
    checks = identity([finding])
    assert [name for name, check in checks.items() if check["status"] == "fail"] == [failed]
    assert checks[failed]["observed"] == observed
    assert finding["category"] == "uncertain" and "representations" not in finding


@pytest.mark.parametrize("tz,stored,expected_local", [
    ("Europe/Paris", "2026-01-14T23:00:00.000Z", "2026-01-15"),  # winter, UTC+1
    ("Europe/Paris", "2026-07-14T22:00:00.000Z", "2026-07-15"),  # summer, UTC+2
])
def test_historical_diagnostic_identity_paris_local_date(monkeypatch, tz, stored, expected_local):
    monkeypatch.setenv("TZ", tz)
    comment = f"dividend#{ISIN_KO}#{expected_local}"
    xml = report(divs=div_xml().replace("20260715", expected_local.replace("-", "")))
    finding = comparison(monkeypatch, [destination(date=stored, comment=comment)], xml)[0]
    date = identity([finding])["date"]
    assert date["status"] == "pass" and date["observed"]["local"] == expected_local
    assert date["observed"]["utc"] != expected_local
    assert finding["category"] == "coherent_single"


def test_historical_diagnostic_identity_utc_instant_crossing_paris_midnight(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Paris")
    date = identity(comparison(monkeypatch, [destination(date="2026-07-15T00:00:00Z")]))["date"]
    assert date["status"] == "pass"  # 02:00 Paris, same calendar day
    date = identity(comparison(monkeypatch, [destination(date="2026-07-15T23:00:00Z")]))["date"]
    assert date["status"] == "fail" and date["observed"] == {"utc": "2026-07-15", "local": "2026-07-16"}


@pytest.mark.parametrize("profile_isin", [None, ""])
def test_historical_diagnostic_identity_absent_isin_permits_amount_comparison(monkeypatch, profile_isin):
    profile = {"symbol": "KO", "dataSource": "YAHOO", "currency": "USD"}
    if profile_isin is not None:
        profile["isin"] = profile_isin
    finding = comparison(monkeypatch, [destination(assetProfile=profile)])[0]
    isin = identity([finding])["isin"]
    assert isin["status"] == "unavailable" and isin["expected"] == ISIN_KO and isin["observed"] is None
    assert finding["category"] == "coherent_single"
    assert finding["gross_delta"] == finding["fee_delta"] == 0


def test_historical_diagnostic_identity_conflicting_isin_blocks_amount_comparison(monkeypatch):
    profile = {"symbol": "KO", "isin": "US0000000002", "dataSource": "YAHOO", "currency": "USD"}
    finding = comparison(monkeypatch, [destination(assetProfile=profile)])[0]
    assert identity([finding])["isin"]["status"] == "fail"
    assert finding["category"] == "uncertain" and "gross_delta" not in finding


@pytest.mark.parametrize("tz,reason", [("", "TZ is missing"), ("Not/AZone", "TZ is not a valid IANA timezone")])
def test_historical_diagnostic_identity_invalid_tz_makes_date_unavailable(monkeypatch, tz, reason):
    monkeypatch.setenv("TZ", tz)
    finding = comparison(monkeypatch, [destination()])[0]
    date = identity([finding])["date"]
    assert date["status"] == "unavailable" and date["reason"] == f"{reason}; forced preview"
    assert date["observed"] == {"utc": "2026-07-15", "local": None}
    assert not any(check["status"] == "fail" for check in finding["identity_checks"])


def test_historical_diagnostic_actionable_anomaly_block_and_failed_check_counts(monkeypatch, caplog):
    profile = {"symbol": "PEP", "isin": ISIN_KO, "dataSource": "YAHOO", "currency": "USD"}
    findings = comparison(monkeypatch, [destination(date="2026-07-16T00:00:00Z", assetProfile=profile)])
    caplog.set_level(logging.INFO)
    diagnostics.log_historical_dividend_comparison(findings, ACC)
    text = caplog.text
    assert "Dividend to check: uncertain" in text
    assert f"Security: KO (ISIN {ISIN_KO}), dividend date 2026-07-15" in text
    assert "Identity check symbol fail for activity dividend-1: expected KO, found PEP" in text
    assert "Identity check date fail" in text and "UTC date 2026-07-16" in text and "local date" in text
    assert "Ghostfolio: activity dividend-1 (PEP) on 2026-07-16" in text
    assert "quantity 100, gross 25.00 USD, fee 0.00 USD" in text and "Nothing was written." in text
    assert "failed_checks=date:1,symbol:1" in text


def test_historical_diagnostic_actionable_outside_window_shows_destination_values(monkeypatch, caplog):
    _, _, pos = read(monkeypatch, [destination(date="2025-07-15T00:00:00Z")])
    findings = diagnostics.historical_dividend_comparison([], ACC, {}, pos, ("2026-07-01", "2026-07-31"))
    caplog.set_level(logging.INFO)
    diagnostics.log_historical_dividend_comparison(findings, ACC)
    assert "Ghostfolio: activity" not in caplog.text  # outside window logs at DEBUG only
    caplog.set_level(logging.DEBUG)
    diagnostics.log_historical_dividend_comparison(findings, ACC)
    assert "Dividend outside report window" in caplog.text
    assert "Ghostfolio: activity dividend-1 (KO) on 2025-07-15" in caplog.text
    assert "quantity 100, gross 25.00 USD" in caplog.text
    assert findings[0]["source"] is None


def test_historical_diagnostic_actionable_proximity_skip_is_explained_not_certified(monkeypatch, caplog):
    weak = destination(comment="legacy KO dividend", date="2026-07-17T00:00:00Z")
    findings = comparison(monkeypatch, [weak])
    absent = findings[0]
    assert absent["category"] == "absent" and "representations" not in absent
    assert absent["proximity"]["matched_date"] == "2026-07-17"
    assert [item["activity_id"] for item in absent["proximity"]["candidates"]] == ["dividend-1"]
    caplog.set_level(logging.INFO)
    diagnostics.log_historical_dividend_comparison(findings, ACC)
    assert "skipped by proximity" in caplog.text
    assert "Weak candidate: activity dividend-1 (comment legacy KO dividend, 2026-07-17)" in caplog.text
    assert "quantity 100, gross 25.00 USD" in caplog.text


def test_historical_diagnostic_actionable_no_proximity_note_beyond_window(monkeypatch):
    far = destination(comment="legacy", date="2026-07-25T00:00:00Z")
    absent = comparison(monkeypatch, [far])[0]
    assert absent["category"] == "absent" and "proximity" not in absent
    assert "skipped by proximity" not in absent["reason"]


def test_historical_diagnostic_actionable_levels_and_privacy(monkeypatch, caplog):
    coherent = comparison(monkeypatch, [destination()])
    caplog.set_level(logging.INFO)
    diagnostics.log_historical_dividend_comparison(coherent, ACC)
    assert "Dividend coherent" not in caplog.text  # coherent detail is DEBUG only
    assert "failed_checks=none" in caplog.text
    caplog.clear()
    caplog.set_level(logging.DEBUG)
    diagnostics.log_historical_dividend_comparison(coherent, ACC)
    assert "Dividend coherent: coherent" in caplog.text
    assert CFG["ghost_host"] not in caplog.text


def test_historical_diagnostic_actionable_proximity_lists_every_weak_candidate_with_local_date(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Paris")
    rows = [destination(id="near-1", comment="legacy", date="2026-07-16T22:00:00Z"),
            destination(id="near-2", comment="legacy", date="2026-07-18T00:00:00Z"),
            destination(id="far", comment="legacy", date="2026-07-25T00:00:00Z")]
    proximity = comparison(monkeypatch, rows)[0]["proximity"]
    assert [item["activity_id"] for item in proximity["candidates"]] == ["near-1", "near-2"]
    assert proximity["candidates"][0]["utc_date"] == "2026-07-16"
    assert proximity["candidates"][0]["local_date"] == "2026-07-17"


def test_historical_diagnostic_actionable_source_values_survive_failed_identity(monkeypatch):
    profile = {"symbol": "PEP", "isin": ISIN_KO, "dataSource": "YAHOO", "currency": "USD"}
    finding = comparison(monkeypatch, [destination(assetProfile=profile)])[0]
    assert finding["category"] == "uncertain"
    assert (finding["source_quantity"], finding["source_gross"], finding["source_fee"],
            finding["source_currency"]) == (Decimal(100), Decimal("25.00"), Decimal(0), "USD")
    text = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "IBKR: quantity 100, gross 25.00 USD, fee 0.00 USD" in text


def test_historical_diagnostic_actionable_destination_before_duplicate_identity_early_return(monkeypatch):
    finding = comparison(monkeypatch, [destination(id="dup"), destination(id="dup")])[0]
    assert finding["reason"] == "duplicate destination activity identity"
    assert [item["activity_id"] for item in finding["destination"]] == ["dup", "dup"]
    assert all(item["utc_date"] == "2026-07-15" for item in finding["destination"])


def test_coherent_dividend_legacy_identity_claims_old_symbol_comment_once(monkeypatch):
    row = destination(comment="dividend#KO#2026-07-15")
    findings = comparison(monkeypatch, [row])
    assert len(findings) == 1
    assert findings[0]["category"] == "coherent_single"
    assert findings[0]["activity_ids"] == ["dividend-1"]
    assert sum("dividend-1" in finding["activity_ids"] for finding in findings) == 1


def test_coherent_dividend_legacy_identity_uses_comment_before_row_checks(monkeypatch):
    profile = {"symbol": "PEP", "isin": ISIN_KO, "dataSource": "YAHOO", "currency": "USD"}
    row = destination(comment="dividend#KO#2026-07-15", date="2026-07-16T00:00:00Z",
                      assetProfile=profile)
    findings = comparison(monkeypatch, [row])
    assert len(findings) == 1
    finding = findings[0]
    assert finding["source"] == f"dividend#{ISIN_KO}#2026-07-15"
    assert finding["category"] == "uncertain"
    assert [check["check"] for check in finding["identity_checks"]
            if check["status"] == "fail"] == ["symbol", "date"]
    assert finding["readable"]["class"] == "to_check"


@pytest.mark.parametrize("comment", ["dividend#PEP#2026-07-15", "dividend#KO#2026-07-16"])
def test_coherent_dividend_legacy_identity_residual_non_claim_is_accounted_once(monkeypatch, comment):
    findings = comparison(monkeypatch, [destination(comment=comment)])
    assert [finding["category"] for finding in findings] == ["absent", "uncertain"]
    assert findings[0]["source"] == f"dividend#{ISIN_KO}#2026-07-15"
    assert findings[1]["source"] is None
    assert sum("dividend-1" in finding["activity_ids"] for finding in findings) == 1


def test_coherent_dividend_legacy_identity_uses_resolved_symbol(monkeypatch):
    row = destination(comment="dividend#COKE#2026-07-15")
    row["assetProfile"]["symbol"] = "COKE"
    _, _, positions = read(monkeypatch, [row])
    source = ibkr.parse_cash_dividends(report(divs=div_xml()))
    findings = diagnostics.historical_dividend_comparison(source, ACC, {ISIN_KO: "COKE"}, positions)
    assert len(findings) == 1 and findings[0]["category"] == "coherent_single"


def skip_cause(monkeypatch, rows, xml=None):
    _, comments, positions = read(monkeypatch, rows)
    source = ibkr.parse_cash_dividends(xml or report(divs=div_xml()))
    return diagnostics.historical_dividend_comparison(source, ACC, {}, positions, None, comments)[0]


def test_coherent_dividend_legacy_identity_failed_date_stays_in_claimed_block(monkeypatch, caplog):
    carrier = destination(id="old", comment="dividend#KO#2026-07-15", date="2026-07-17T00:00:00Z")
    finding = skip_cause(monkeypatch, [carrier])
    assert finding["category"] == "uncertain" and "proximity" not in finding
    assert "historical_comment" not in finding
    assert [(check["check"], check["status"]) for check in finding["identity_checks"]
            if check["status"] == "fail"] == [("date", "fail")]
    caplog.set_level(logging.INFO)
    diagnostics.log_historical_dividend_comparison([finding], ACC)
    assert "Identity check date fail for activity old" in caplog.text
    assert "Skipped by proximity" not in caplog.text
    assert "quantity 100, gross 25.00 USD" in caplog.text


def test_coherent_dividend_legacy_identity_inactive_carrier_stays_in_claimed_block(monkeypatch):
    carrier = destination(id="old", comment="dividend#KO#2026-07-15", date="2026-07-17T00:00:00Z",
                          isDraft=True)
    finding = skip_cause(monkeypatch, [carrier])
    assert finding["category"] == "uncertain"
    assert "historical_comment" not in finding
    assert {check["check"] for check in finding["identity_checks"]
            if check["status"] == "fail"} == {"active", "date"}


def test_historical_diagnostic_skip_cause_proximity_only(monkeypatch):
    finding = skip_cause(monkeypatch, [destination(comment="legacy", date="2026-07-17T00:00:00Z")])
    assert finding["category"] == "absent" and "historical_comment" not in finding
    assert "skipped by proximity" in finding["reason"]


def test_historical_diagnostic_skip_cause_only_canonical_neighbour_is_not_proximity_skipped(monkeypatch):
    canonical = destination(id="canon", comment=f"dividend#{ISIN_KO}#2026-07-16", date="2026-07-16T00:00:00Z")
    finding = skip_cause(monkeypatch, [canonical])
    assert finding["category"] == "absent"
    assert "proximity" not in finding and "skipped by proximity" not in finding["reason"]


def test_historical_diagnostic_skip_cause_manual_neighbour_shows_both_gross(monkeypatch):
    canonical = destination(id="canon", comment=f"dividend#{ISIN_KO}#2026-07-16", date="2026-07-16T00:00:00Z")
    manual = destination(id="manual", comment="manual", date="2026-07-17T00:00:00Z", unitPrice=0.5)
    finding = skip_cause(monkeypatch, [canonical, manual])
    proximity = finding["proximity"]
    assert [item["activity_id"] for item in proximity["candidates"]] == ["manual"]
    assert proximity["source_gross"] == "25.00 USD" and proximity["candidate_gross"] == "50.0 USD"
    text = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "Gross: source 25.00 USD, candidate 50.0 USD" in text
    assert "activity canon" not in text


def test_historical_diagnostic_skip_cause_import_selection_unchanged(monkeypatch):
    canonical = destination(id="canon", comment=f"dividend#{ISIN_KO}#2026-07-16", date="2026-07-16T00:00:00Z")
    manual = destination(id="manual", comment="manual", date="2026-07-17T00:00:00Z")
    for rows in ([canonical], [canonical, manual]):
        _, comments, before = read(monkeypatch, rows)
        snapshot = {key: list(value) for key, value in before["dividend_dates"].items()}
        source = ibkr.parse_cash_dividends(report(divs=div_xml()))
        diagnostics.historical_dividend_comparison(source, ACC, {}, before, None, comments)
        assert {key: list(value) for key, value in before["dividend_dates"].items()} == snapshot


def test_historical_diagnostic_skip_cause_other_account_comment_ignored(monkeypatch):
    carrier = destination(comment="dividend#KO#2026-07-15", accountId="other-account",
                          date="2026-07-25T00:00:00Z")
    finding = skip_cause(monkeypatch, [carrier])
    assert "historical_comment" not in finding and "proximity" not in finding


def currency_finding(monkeypatch, rows, xml=None):
    return comparison(monkeypatch, rows, xml)[0]


def test_coherent_dividend_currency_conflicting_supported_codes(monkeypatch):
    finding = currency_finding(monkeypatch, [destination(currency="KRW")])
    assert finding["category"] == "uncertain"
    assert finding["reason"] == "conflicting currencies"
    assert finding["currency_context"] == {"source": "USD", "destination": ["KRW"], "provenance": ["activity"]}
    assert "Currency: IBKR USD, Ghostfolio KRW (from activity)" in \
        diagnostics.format_historical_dividend_finding(finding, ACC)


def test_coherent_dividend_currency_missing_destination(monkeypatch):
    row = destination()
    del row["currency"]
    del row["assetProfile"]["currency"]
    finding = currency_finding(monkeypatch, [row])
    assert finding["reason"] == "missing currency"
    assert finding["currency_context"]["destination"] == [None]
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "Currency: IBKR USD, Ghostfolio unavailable" in block
    assert "None" not in block


def test_coherent_dividend_currency_conflicting_currency(monkeypatch):
    finding = currency_finding(monkeypatch, [destination(currency="EUR")])
    assert finding["reason"] == "conflicting currencies"
    assert finding["currency_context"] == {"source": "USD", "destination": ["EUR"], "provenance": ["activity"]}


def test_coherent_dividend_currency_precedes_invalid_numeric_evidence(monkeypatch):
    finding = currency_finding(monkeypatch, [destination(currency="EUR", unitPrice=None)])
    assert finding["reason"] == "conflicting currencies"
    assert finding["currency_context"] == {
        "source": "USD", "destination": ["EUR"], "provenance": ["activity"]}


def test_coherent_dividend_currency_equal_krw_is_supported(monkeypatch):
    finding = currency_finding(monkeypatch, [destination(currency="KRW")],
                               xml=report(divs=div_xml().replace('currency="USD"', 'currency="KRW"')))
    assert finding["category"] == "coherent_single"
    assert finding["source_currency"] == "KRW"
    assert finding["gross_delta"] == 0


def test_coherent_dividend_currency_unknown_code_is_unsupported(monkeypatch):
    xml = report(divs=div_xml().replace('currency="USD"', 'currency="AAA"'))
    finding = currency_finding(monkeypatch, [destination(currency="AAA")], xml=xml)
    assert finding["category"] == "uncertain"
    assert finding["reason"] == "unsupported currency"
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "Dividend information: unsupported currency" in block
    assert "Currency: IBKR AAA, Ghostfolio AAA" in block


def delta_wire(row, price):
    return json.dumps({"activities": [row], "count": 1}).replace(
        '"unitPrice": 0.25', f'"unitPrice": {price}')


@pytest.mark.parametrize("currency,amount,price,fee,quantity,expected", [
    ("USD", "25.00", "0.25", 0, 100, "none"),
    ("USD", "25.00", "0.250001", 0, 100, "noise"),
    ("USD", "25.00", "0.2549", 0, 100, "other"),
    ("USD", "25.00", "0.2501", 0, 100, "minimal"),
    ("EUR", "25.00", "0.2501", 0, 100, "minimal"),
    ("EUR", "25.00", "0.2499", 0, 100, "minimal"),
    ("USD", "25.00", "0.25", 0.004, 100, "noise"),
    ("USD", "25.00", "0.25", 0.01, 100, "minimal"),
    ("USD", "25.00", "0.25", 0.02, 100, "other"),
    ("USD", "25.00", "0.2501", 0, 101, "quantity"),
    ("USD", "25.00", "0.25", 0, 100.000000000001, "quantity"),
    ("JPY", "2500", "25.004", 0, 100, "noise"),
    ("JPY", "2500", "25.005", 0, 100, "other"),
    ("JPY", "2500", "25.01", 0, 100, "minimal"),
    ("JPY", "2500", "25.02", 0, 100, "other"),
])
def test_dividend_readable_classes_deltas(monkeypatch, currency, amount, price, fee, quantity, expected):
    xml = report(divs=div_xml(amount=amount).replace('currency="USD"', f'currency="{currency}"'))
    row = destination(currency=currency, fee=fee, quantity=quantity, unitPrice=25 if currency == "JPY" else 0.25)
    row["assetProfile"]["currency"] = currency
    wire = json.dumps({"activities": [row], "count": 1}).replace(
        f'"unitPrice": {row["unitPrice"]}', f'"unitPrice": {price}', 1)
    _, _, positions = read(monkeypatch, [row], wire)
    source = ibkr.parse_cash_dividends(xml)
    finding = diagnostics.historical_dividend_comparison(source, ACC, {}, positions)[0]
    assert finding["delta_class"] == expected


def test_dividend_readable_classes_noise_stays_counted_and_visible(monkeypatch):
    row = destination(unitPrice=0.25)
    finding = comparison(monkeypatch, [row], wire=delta_wire(row, "0.250001"))[0]
    assert finding["delta_class"] == "noise"
    assert finding["category"] == "differences"
    assert finding["gross_delta"] == Decimal("0.0001")


def test_dividend_readable_classes_strongest_class_wins():
    classify = diagnostics.classify_dividend_deltas
    zero = Decimal(0)
    assert classify("USD", [zero], [Decimal("0.001")], [Decimal("0.01")]) == "minimal"
    assert classify("USD", [zero], [Decimal("0.01")], [Decimal("0.5")]) == "other"
    assert classify("USD", [Decimal("1")], [Decimal("0.001")], [zero]) == "quantity"
    assert classify("JPY", [zero], [Decimal("0.4")], [zero]) == "noise"


def readable(monkeypatch, rows, comments=(), xml=None):
    _, _, positions = read(monkeypatch, rows)
    source = ibkr.parse_cash_dividends(xml or report(divs=div_xml()))
    return diagnostics.historical_dividend_comparison(source, ACC, {}, positions, existing_dividend_comments=set(comments))


def test_dividend_readable_pairs_probable_duplicate(monkeypatch):
    group = destination(unitPrice=0.2501)
    twin = destination(id="dividend-2", comment="legacy KO dividend", quantity=50, unitPrice=0.25)
    findings = readable(monkeypatch, [group, twin])
    by_source = {f["source"] is None: f for f in findings}
    assert by_source[False]["readable"]["label"] == "minimal difference, cause unknown"
    assert by_source[False]["readable"]["related"] == ["dividend-2"]
    legacy = by_source[True]
    assert legacy["category"] == "uncertain"
    assert legacy["readable"]["class"] == "to_check" and legacy["readable"]["label"] == "probable duplicate"


def test_dividend_readable_pairs_legacy_row_of_another_day_is_not_duplicate(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", date="2026-07-16T00:00:00Z")
    findings = readable(monkeypatch, [destination(), twin])
    legacy = [f for f in findings if f["source"] is None][0]
    assert legacy["readable"]["label"] == "uncertain" and legacy["readable"]["class"] == "to_check"


@pytest.mark.parametrize("prices,equal", [((0.125, 0.125), True), ((0.125, 0.126), False)])
def test_dividend_readable_pairs_equal_total_split(monkeypatch, prices, equal):
    rows = [destination(id=f"dividend-{i}", quantity=100, unitPrice=price)
            for i, price in enumerate(prices, 1)]
    finding = readable(monkeypatch, rows)[0]
    assert finding["category"] == "uncertain"
    assert finding["readable"]["class"] == "information"
    if equal:
        assert finding["readable"]["label"] == "total equal to IBKR, split over 2 rows"
        assert "proven" not in finding["readable"]["label"]
    else:
        assert finding["readable"]["label"] == "evidence limitation"
        assert finding["reason"] == "component partition identity not proven"


def test_coherent_dividend_legacy_identity_equal_row_is_not_an_absent_outside_pair(monkeypatch):
    carrier = destination(id="dividend-9", comment="dividend#KO#2026-07-15")
    findings = readable(monkeypatch, [carrier], comments=[(ACC, "dividend#KO#2026-07-15")])
    assert len(findings) == 1
    assert findings[0]["category"] == "coherent_single"
    assert findings[0]["readable"]["class"] == "coherent"


def test_coherent_dividend_legacy_identity_other_amount_is_one_to_check_block(monkeypatch):
    carrier = destination(id="dividend-9", comment="dividend#KO#2026-07-15", unitPrice=0.26)
    findings = readable(monkeypatch, [carrier], comments=[(ACC, "dividend#KO#2026-07-15")])
    assert len(findings) == 1
    assert findings[0]["category"] == "differences"
    assert findings[0]["readable"]["class"] == "to_check"


def test_dividend_readable_pairs_unpaired_absent_is_to_check(monkeypatch):
    finding = readable(monkeypatch, [])[0]
    assert finding["category"] == "absent"
    assert finding["readable"]["class"] == "to_check"
    assert finding["readable"]["label"] == "possibly missing in Ghostfolio"


@pytest.mark.parametrize("actionable", [False, True])
@pytest.mark.parametrize("active", [False, True])
def test_dividend_coverage_message_consistency(monkeypatch, caplog, actionable, active):
    """Coverage limits stay informational in the report and notification state."""
    from ghostfolio_ibkr_sync import app
    from ghostfolio_ibkr_sync.outcome import new_run_outcome

    caplog.set_level(logging.INFO)
    rows = [destination(
        id=f"outside-{index}",
        comment=f"dividend#outside-{index}#2026-07-15",
        isDraft=not active,
    ) for index in range(15)]
    if actionable:
        rows.append(destination(unitPrice=0.26))
    _, _, positions = read(monkeypatch, rows)
    source = ibkr.parse_cash_dividends(report(divs=div_xml())) if actionable else []
    findings = diagnostics.historical_dividend_comparison(source, ACC, {}, positions)

    out = new_run_outcome()
    counts = diagnostics.log_historical_dividend_comparison(findings, ACC, outcome=out)
    assert counts == {"to_check": int(actionable), "informational": 15, "noise": 0}
    limitations = [finding for finding in findings if finding["source"] is None]
    assert len(limitations) == 15
    assert all(finding["category"] == "uncertain" for finding in limitations)
    for finding in limitations:
        assert finding["readable"]["class"] == "information"
        block = diagnostics.format_historical_dividend_finding(finding, ACC)
        assert "Dividend information: evidence limitation" in block
        assert "Action: No action needed." in block
        assert block.count("Action:") == 1 and "fix it by hand" not in block
    assert caplog.text.count("Dividend information: evidence limitation") == 15
    assert f"Dividend report: {int(actionable)} to check, 15 informational, 0 noise" in caplog.text
    assert caplog.text.count("no user correction is requested") == 15
    warnings = [record.message for record in caplog.records if "Dividend to check:" in record.message]
    assert len(warnings) == int(actionable)
    assert len(out["actions"].get("dividend_check", set())) == int(actionable)

    sent = []
    monkeypatch.setattr(app, "load_notification_delivery", lambda: ({}, "configured"))
    monkeypatch.setattr(app, "send_notification", lambda settings, title, body: sent.append(body) or "sent")
    app.finalize_run(out, 0)
    assert len(sent) == int(actionable)
    if actionable:
        assert "dividend_check (1)" in sent[0]
        assert not any(row["id"] in sent[0] for row in rows)
    else:
        assert "Cycle result: success;" in caplog.text


@pytest.mark.parametrize("reason", [
    "component partition identity not proven", "incomplete or conflicting component coverage",
    "original JSON numeric evidence unavailable", "unsupported decimal range", "unsupported currency",
    "destination outside proven source coverage",
    "destination UTC date outside explicit report window; source evidence unavailable",
    "inactive destination outside proven source coverage",
])
def test_dividend_evidence_limitation_message_consistency(monkeypatch, caplog, reason):
    """A proposed match must not turn a named evidence limit into a fix request."""
    from ghostfolio_ibkr_sync.outcome import new_run_outcome

    caplog.set_level(logging.INFO)
    _, _, positions = read(monkeypatch, [destination()])
    source = ibkr.parse_cash_dividends(report(divs=div_xml()))
    findings = diagnostics.historical_dividend_findings(source, ACC, {}, positions)
    findings[0].update(category="uncertain", reason=reason)
    diagnostics.classify_dividend_findings(findings)
    assert findings[0]["match"]["confidence"] == "strong"
    out = new_run_outcome()
    counts = diagnostics.log_historical_dividend_comparison(findings, ACC, outcome=out)
    assert counts == {"to_check": 0, "informational": 1, "noise": 0}
    block = diagnostics.format_historical_dividend_finding(findings[0], ACC)
    assert "Action: No action needed." in block and block.count("Action:") == 1
    assert "Dividend to check:" not in caplog.text
    assert "no user correction is requested" in caplog.text
    assert out["actions"] == {}


def test_dividend_evidence_limitation_message_consistency_outside_window(monkeypatch, caplog):
    from ghostfolio_ibkr_sync.outcome import new_run_outcome

    caplog.set_level(logging.DEBUG)
    _, _, positions = read(monkeypatch, [destination(date="2025-07-15T00:00:00Z")])
    findings = diagnostics.historical_dividend_comparison(
        [], ACC, {}, positions, ("2026-07-01", "2026-07-31"))
    out = new_run_outcome()
    counts = diagnostics.log_historical_dividend_comparison(findings, ACC, outcome=out)
    assert counts == {"to_check": 0, "informational": 0, "noise": 0}
    blocks = [record for record in caplog.records if "Dividend outside report window:" in record.message]
    assert len(blocks) == 1 and blocks[0].levelno == logging.DEBUG
    assert "Action: No action needed." in blocks[0].message
    assert "no user correction is requested" in caplog.text
    assert out["actions"] == {}


def test_dividend_readable_pairs_other_classes_and_catch_all(monkeypatch):
    coherent = readable(monkeypatch, [destination()])[0]
    assert coherent["readable"]["class"] == "coherent"
    old = destination(date="2025-07-15T00:00:00Z")
    _, _, positions = read(monkeypatch, [old])
    window = diagnostics.historical_dividend_comparison([], ACC, {}, positions, ("2026-07-01", "2026-07-31"))[0]
    assert window["readable"]["class"] == "outside_window"
    krw = readable(monkeypatch, [destination(currency="KRW")],
                   xml=report(divs=div_xml().replace('currency="USD"', 'currency="KRW"')))[0]
    assert krw["readable"]["class"] == "coherent"
    missing = readable(monkeypatch, [destination(currency=None, assetProfile={
        "symbol": "KO", "isin": ISIN_KO, "dataSource": "YAHOO"})])[0]
    assert missing["readable"]["class"] == "to_check" and missing["readable"]["reason"]
    far = readable(monkeypatch, [destination(quantity=101)])[0]
    assert far["readable"]["label"] == "quantity difference"
    noise = readable(monkeypatch, [destination(unitPrice=0.250001)])[0]
    assert noise["readable"]["class"] == "noise"


def test_dividend_readable_pairs_equal_total_needs_accepted_identity(monkeypatch):
    rows = [destination(id=f"dividend-{i}", unitPrice=0.125, isDraft=True) for i in (1, 2)]
    finding = readable(monkeypatch, rows)[0]
    assert finding["category"] == "uncertain"
    assert finding["readable"]["class"] == "to_check" and finding["readable"]["label"] == "uncertain"


def report_text(findings, caplog, level="INFO"):
    caplog.clear()
    caplog.set_level(getattr(logging, level))
    diagnostics.log_historical_dividend_comparison(findings, ACC)
    return caplog.text


def assert_plain(text):
    assert "Decimal(" not in text and "[" not in text.replace("[DRY RUN]", "")
    assert not re.search(r"\d[eE][-+]?\d", text)


def test_dividend_readable_report_quantity_difference_with_two_legacy_twins(monkeypatch, caplog):
    rows = [destination(quantity=101),
            destination(id="dividend-2", comment="legacy KO dividend"),
            destination(id="dividend-3", comment="legacy KO dividend 2")]
    findings = readable(monkeypatch, rows)
    group = [f for f in findings if f["source"] is not None][0]
    twin = [f for f in findings if f["source"] is None][0]
    block = diagnostics.format_historical_dividend_finding(group, ACC)
    assert "Dividend to check: quantity difference" in block
    assert "IBKR: quantity 100, gross 25.00 USD, fee 0.00 USD" in block
    assert "Ghostfolio: activity dividend-1 (KO) on 2026-07-15, quantity 101, gross 25.25 USD" in block
    assert "Difference (Ghostfolio minus IBKR): quantity +1" in block
    assert "Probable duplicates" in block and "dividend-2, dividend-3" in block
    assert "Action:" in block and block.endswith("Nothing was written.")
    twin_block = diagnostics.format_historical_dividend_finding(twin, ACC)
    assert "This row looks like a duplicate" in twin_block and "Nothing was written." in twin_block
    assert_plain(block + twin_block)
    text = report_text(findings, caplog)
    assert "3 to check, 0 informational, 0 noise" in text
    assert text.index("to check, 0 informational") < text.index("Dividend to check: quantity difference")


def test_dividend_readable_report_plain_decimals_without_exponent(monkeypatch, caplog):
    row = destination(unitPrice=0.25, quantity=100.0000001)
    findings = readable(monkeypatch, [row])
    block = diagnostics.format_historical_dividend_finding(findings[0], ACC)
    assert "quantity +0.0000001" in block
    assert_plain(block)
    assert diagnostics._plain(Decimal("1E-7")) == "0.0000001" and diagnostics._plain(Decimal("1E+3")) == "1000"
    assert diagnostics._plain(0.0000001) == "0.0000001"


def test_coherent_dividend_format_quantizes_money_and_keeps_exact_quantity(monkeypatch, caplog):
    row = destination(quantity=100, unitPrice=0.24995)
    finding = readable(monkeypatch, [row])[0]
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "Ghostfolio: activity dividend-1 (KO) on 2026-07-15, quantity 100, " \
           "gross 25.00 USD, fee 0.00 USD" in block
    assert "Difference (Ghostfolio minus IBKR): quantity +0, gross -0.01 USD, fee +0.00 USD" in block
    assert diagnostics._plain_money(Decimal("2.5"), "JPY") == "3"
    assert diagnostics._plain_money(Decimal("-2.5"), "KRW") == "-3"

    failed = comparison(monkeypatch, [destination(isDraft=True)])
    text = report_text(failed, caplog)
    assert "categories=uncertain:1 failed_checks=active:1 unavailable_checks=none" in text
    assert "{" not in text and "}" not in text


def test_coherent_dividend_action_is_single_and_outside_match_section(monkeypatch):
    cases = [
        readable(monkeypatch, [destination(),
                              destination(id="dividend-2", comment="legacy KO dividend")]),
        readable(monkeypatch, [destination(unitPrice=0.2501)]),
        readable(monkeypatch, []),
    ]
    for findings in cases:
        for finding in findings:
            block = diagnostics.format_historical_dividend_finding(finding, ACC)
            assert block.count("\n  Action:") == 1
            assert "Proposed action:" not in block
            assert block.index("Proposed match") < block.index("\n  Action:")

    quantity = readable(monkeypatch, [destination(quantity=50, unitPrice=0.5)])[0]
    block = diagnostics.format_historical_dividend_finding(quantity, ACC)
    assert "Dividend to check: quantity difference" in block
    assert "Action: Compare activity dividend-1 with the IBKR statement" in block
    assert "Action: No action needed" not in block


def test_coherent_dividend_action_targets_compared_row_with_legacy_splits(monkeypatch):
    rows = [destination(quantity=1, unitPrice=1000, currency="JPY"),
            destination(id="history-400", comment="legacy KO dividend", quantity=100,
                        unitPrice=4, currency="JPY"),
            destination(id="history-600", comment="legacy KO dividend 2", quantity=100,
                        unitPrice=6, currency="JPY")]
    for row in rows:
        row["assetProfile"]["currency"] = "JPY"
    xml = report(divs=div_xml(amount="1000").replace('currency="USD"', 'currency="JPY"'))
    findings = readable(monkeypatch, rows, xml=xml)
    before = summary_of(findings)
    group = next(finding for finding in findings if finding["source"] is not None)
    assert group["category"] == "differences"
    assert group["readable"]["label"] == "quantity difference"
    assert group["match"]["confidence"] == "strong"
    block = diagnostics.format_historical_dividend_finding(group, ACC)
    assert "Ghostfolio: activity dividend-1 (KO)" in block
    assert "Keep, quantity differs: activity dividend-1 (KO)" in block
    assert "Differs: activity history-400 (KO)" in block
    assert "Differs: activity history-600 (KO)" in block
    actions = [line.strip() for line in block.splitlines() if line.strip().startswith("Action:")]
    assert len(actions) == 1
    assert actions[0].startswith("Action: Compare activity dividend-1 with the IBKR statement")
    assert "quantity" in actions[0]
    assert "history-" not in actions[0] and "No action" not in actions[0]
    assert summary_of(findings) == before
    assert_plain(block)


def test_dividend_readable_report_levels_and_summary_order(monkeypatch, caplog):
    info = [destination(id=f"dividend-{i}", unitPrice=0.125) for i in (1, 2)]
    text = report_text(readable(monkeypatch, info), caplog)
    assert "0 to check, 1 informational, 0 noise" in text
    assert "total equal to IBKR, split over 2 rows" in text
    assert text.index("Dividend information") < text.index("0 to check, 1 informational")
    noise = readable(monkeypatch, [destination(unitPrice=0.250001)])
    assert "0 to check, 0 informational, 1 noise" in report_text(noise, caplog)
    assert "Dividend noise" not in caplog.text
    assert "Dividend noise: rounding noise" in report_text(noise, caplog, "DEBUG")
    coherent = readable(monkeypatch, [destination()])
    assert "Dividend coherent" not in report_text(coherent, caplog)
    assert "Dividend coherent" in report_text(coherent, caplog, "DEBUG")


def match_of(findings):
    return [f for f in findings if f["source"] is not None][0].get("match")


def test_dividend_match_strong_canonical_keep_and_legacy_twin_duplicate(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend")
    match = match_of(readable(monkeypatch, [destination(), twin]))
    assert match["confidence"] == "strong"
    labels = {row["activity_id"]: row["label"] for row in match["rows"]}
    assert labels == {"dividend-1": "Keep", "dividend-2": "Duplicate"}
    assert match["action_activity_id"] == "dividend-2"


def test_dividend_match_strong_twin_with_other_quantity_same_gross_and_fee(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", quantity=50, unitPrice=0.5)
    match = match_of(readable(monkeypatch, [destination(), twin]))
    assert [row["label"] for row in match["rows"]] == ["Keep", "Duplicate"]
    assert [row["values"]["quantity"] for row in match["rows"]] == [Decimal(100), Decimal(50)]


def test_dividend_match_strong_unequal_twin_is_differs(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", unitPrice=0.26)
    match = match_of(readable(monkeypatch, [destination(), twin]))
    assert [row["label"] for row in match["rows"]] == ["Keep", "Differs"]
    assert match["action_activity_id"] == "dividend-2"


def test_dividend_match_strong_compared_row_with_other_gross_is_not_strong(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend")
    match = match_of(readable(monkeypatch, [destination(unitPrice=0.26), twin]))
    assert [(row["activity_id"], row["label"]) for row in match["rows"]] == [
        ("dividend-1", "Differs"), ("dividend-2", "Keep")]


def test_dividend_match_strong_twin_of_another_day_is_no_candidate(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", date="2026-07-16T00:00:00Z")
    match = match_of(readable(monkeypatch, [destination(), twin]))
    assert [row["activity_id"] for row in match["rows"]] == ["dividend-1"]


def test_dividend_match_strong_proximity_row_equal_in_gross_and_fee(monkeypatch):
    other = destination(id="dividend-3", comment="legacy KO dividend")
    findings = readable(monkeypatch, [other])
    assert findings[0]["category"] == "absent" and findings[0]["proximity"]["candidates"]
    match = findings[0]["match"]
    assert match["confidence"] == "strong"
    assert [(row["activity_id"], row["origin"], row["label"]) for row in match["rows"]] == [
        ("dividend-3", "proximity", "Keep")]
    assert match["action_activity_id"] is None


def test_dividend_match_strong_proximity_row_of_another_day_is_not_strong(monkeypatch):
    near = destination(id="dividend-3", comment="legacy KO dividend", date="2026-07-16T00:00:00Z")
    findings = readable(monkeypatch, [near])
    assert findings[0]["category"] == "absent" and findings[0]["match"]["confidence"] != "strong"


def test_dividend_match_strong_leaves_classes_categories_and_counts_unchanged(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend")
    findings = readable(monkeypatch, [destination(unitPrice=0.2501), twin])
    stripped = [{k: v for k, v in f.items() if k != "match"} for f in findings]
    again = diagnostics.classify_dividend_findings([{k: v for k, v in f.items() if k != "readable"} for f in stripped])
    assert [(f["category"], f["readable"]["class"], f["readable"]["label"]) for f in findings] == \
        [(f["category"], f["readable"]["class"], f["readable"]["label"]) for f in again]


def assert_weak(match, ids):
    assert match["confidence"] == "weak"
    assert [row["activity_id"] for row in match["rows"]] == ids
    assert {row["label"] for row in match["rows"]} == {"Differs"}
    assert match["manual_comparison"] is True
    assert match["action_activity_id"] == ids[0]


def test_dividend_match_weak_one_unit_gross_gap(monkeypatch):
    match = match_of(readable(monkeypatch, [destination(unitPrice=0.2501)]))
    assert_weak(match, ["dividend-1"])


def test_dividend_match_weak_quantity_gap_with_other_gross(monkeypatch):
    match = match_of(readable(monkeypatch, [destination(quantity=50)]))
    assert_weak(match, ["dividend-1"])
    assert match["rows"][0]["values"]["quantity"] == Decimal(50)


def test_dividend_match_weak_proximity_window_row(monkeypatch):
    near = destination(id="dividend-3", comment="legacy KO dividend", date="2026-07-16T00:00:00Z")
    findings = readable(monkeypatch, [near])
    assert findings[0]["category"] == "absent"
    assert_weak(findings[0]["match"], ["dividend-3"])
    assert findings[0]["match"]["rows"][0]["origin"] == "proximity"


def test_dividend_match_weak_twins_all_differ_without_keep(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", unitPrice=0.26)
    match = match_of(readable(monkeypatch, [destination(unitPrice=0.2501), twin]))
    assert_weak(match, ["dividend-1", "dividend-2"])


def test_dividend_match_weak_strong_still_beats_weak(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", unitPrice=0.26)
    match = match_of(readable(monkeypatch, [destination(), twin]))
    assert match["confidence"] == "strong" and match["manual_comparison"] is False


def test_dividend_match_weak_no_candidate_reads_none(monkeypatch):
    findings = readable(monkeypatch, [])
    assert findings[0]["category"] == "absent"
    assert findings[0]["match"] == {"confidence": "none", "rows": [], "action_activity_id": None,
                                    "manual_comparison": False}


def test_dividend_match_weak_leaves_classes_categories_and_counts_unchanged(monkeypatch):
    twin = destination(id="dividend-2", comment="legacy KO dividend", unitPrice=0.26)
    findings = readable(monkeypatch, [destination(quantity=50), twin])
    stripped = [{k: v for k, v in f.items() if k not in ("match", "readable")} for f in findings]
    again = diagnostics.classify_dividend_findings(stripped)
    assert [(f["category"], f["readable"]["class"], f["readable"]["label"]) for f in findings] == \
        [(f["category"], f["readable"]["class"], f["readable"]["label"]) for f in again]


def summary_of(findings):
    return ([(f["category"], f["readable"]["class"], f["readable"]["label"]) for f in findings],
            sorted(f["readable"]["class"] for f in findings))


def test_dividend_match_identity_failed_row_is_differs_and_weak(monkeypatch):
    for change in ({"isDraft": True}, {"isExcluded": True},
                   {"assetProfile": {"symbol": "KO", "isin": "US0000000000", "dataSource": "YAHOO",
                                     "currency": "USD"}}):
        match = match_of(readable(monkeypatch, [destination(**change)]))
        assert match["confidence"] == "weak" and match["manual_comparison"] is True
        assert [(row["activity_id"], row["label"]) for row in match["rows"]] == [("dividend-1", "Differs")]


def test_dividend_match_identity_unavailable_isin_stays_keep(monkeypatch):
    profile = {"symbol": "KO", "dataSource": "YAHOO", "currency": "USD"}
    match = match_of(readable(monkeypatch, [destination(assetProfile=profile)]))
    assert match["confidence"] == "strong"
    assert [(row["activity_id"], row["label"]) for row in match["rows"]] == [("dividend-1", "Keep")]


def test_dividend_match_identity_failed_row_leaves_categories_unchanged(monkeypatch):
    findings = readable(monkeypatch, [destination(isDraft=True)])
    assert findings[0]["category"] == "uncertain"
    assert findings[0]["reason"] == "inactive, unsupported or conflicting security/date identity"


def test_dividend_match_unchanged_strong_block_on_both_sides(monkeypatch, caplog):
    twin = destination(id="dividend-2", comment="legacy KO dividend")
    findings = readable(monkeypatch, [destination(), twin])
    group = [f for f in findings if f["source"] is not None][0]
    legacy = [f for f in findings if f["source"] is None][0]
    for finding in (group, legacy):
        block = diagnostics.format_historical_dividend_finding(finding, ACC)
        assert "Proposed match (strong: same security, local day, gross and fee)" in block
        assert "IBKR " in block and "quantity 100, gross 25.00 USD, fee 0.00 USD" in block
        assert "Keep: activity dividend-1 (KO), local day 2026-07-15, UTC date 2026-07-15" in block
        assert "Duplicate: activity dividend-2 (KO)" in block
        if finding is group:
            assert "Action: No action needed." in block
        else:
            assert "Action: Check whether activity dividend-2 repeats" in block
        assert block.count("\n  Action:") == 1 and "Proposed action:" not in block
        assert block.endswith("Nothing was written.")
        assert_plain(block)


def test_dividend_match_unchanged_weak_and_none_blocks(monkeypatch):
    weak = readable(monkeypatch, [destination(unitPrice=0.2501)])[0]
    block = diagnostics.format_historical_dividend_finding(weak, ACC)
    assert "Proposed match (weak:" in block and "Differs: activity dividend-1" in block
    assert "Keep:" not in block and "no row is proposed to keep" in block
    none = diagnostics.format_historical_dividend_finding(readable(monkeypatch, [])[0], ACC)
    assert "Proposed match: no confident match" in none and none.endswith("Nothing was written.")
    assert_plain(block + none)


def test_dividend_match_unchanged_classes_categories_summary_and_exits(monkeypatch, caplog):
    twin = destination(id="dividend-2", comment="legacy KO dividend", unitPrice=0.26)
    findings = readable(monkeypatch, [destination(unitPrice=0.2501), twin])
    before = summary_of(findings)
    stripped = [{k: v for k, v in f.items() if k not in ("match", "match_source", "readable")}
                for f in findings]
    assert summary_of(diagnostics.classify_dividend_findings(stripped)) == before
    text = report_text(findings, caplog)
    assert "Dividend report: 2 to check, 0 informational, 0 noise" in text
    assert "categories=" in text and "Proposed match" in text


def jpy_case(monkeypatch, amount="2541", price="25.4", fee=0, quantity=100, rate="25.4",
             second_action=False, accrual_quantity=None):
    divs = div_xml(amount=amount).replace('currency="USD"', 'currency="JPY"')
    if second_action:
        divs += div_xml(amount=amount).replace('currency="USD"', 'currency="JPY"').replace(
            'actionID="A1"', 'actionID="A2"')
    xml = report(divs=divs)
    if accrual_quantity is not None:
        xml = xml.replace('quantity="100"', f'quantity="{accrual_quantity}"')
    if rate is not None:
        xml = xml.replace('code="Re"', f'code="Re" grossRate="{rate}"')
    row = destination(currency="JPY", fee=fee, quantity=quantity, unitPrice=25.4)
    row["assetProfile"]["currency"] = "JPY"
    wire = json.dumps({"activities": [row], "count": 1}).replace('"unitPrice": 25.4', f'"unitPrice": {price}', 1)
    _, _, positions = read(monkeypatch, [row], wire)
    findings = diagnostics.historical_dividend_comparison(ibkr.parse_cash_dividends(xml), ACC, {}, positions)
    assert len(findings) == 1
    return findings[0]


@pytest.mark.parametrize("status,expected", [
    ("would correct", "Would correct"), ("confirmed", "Corrected after exact readback"),
    ("manual approval needed", "Manual approval needed"), ("automatic work deferred", "Correction deferred"),
    ("unresolved", "Unresolved request"), ("blocked", "Restore the missing"),
    ("rejected", "Association rejected"),
])
def test_amount_cause_report_uses_observed_review_outcomes(status, expected):
    cause = {"label": "source-proven correction", "reason": "Exact source replacement.", "action": "correct"}
    block = diagnostics.format_amount_cause(cause, status)
    assert expected in block and block.count("Action:") == 1
    assert "source-proven correction" in block
    if status != "confirmed":
        assert "Corrected" not in block


def test_amount_cause_report_information_and_missing_proof_request_no_correction():
    block = diagnostics.format_amount_cause({"label": "printed-gross cent rounding", "reason": "Source only.",
                                            "action": "information"}, "pending")
    assert "No correction requested for the proven source fields" in block
    blocked = diagnostics.format_amount_cause({"label": "replacement proof unavailable", "reason": "Partial source.",
                                              "action": "to_check"}, "pending")
    assert "Restore the missing" in blocked
    uncertain = diagnostics.format_amount_cause({"label": "replacement proof unavailable", "reason": "Source changed.",
                                                "action": "to_check"}, "unresolved")
    assert "do not resend" in uncertain and uncertain.count("Action:") == 1


@pytest.mark.parametrize("authority,status,expected", [
    ("balanced", "would correct", "Would correct"),
    ("off", "pending", "Manual approval needed"),
    ("balanced", "unresolved request; account writes blocked", "do not resend"),
])
def test_amount_cause_report_historical_uses_unique_qualified_review(monkeypatch, authority, status, expected):
    from copy import deepcopy
    from ghostfolio_ibkr_sync import activity_review as review
    from test_activity_review import destination as review_destination, source_events
    finding = jpy_case(monkeypatch, amount="2540", price="25.4", fee=1)
    xml = report(divs=div_xml(amount="2540").replace('currency="USD"', 'currency="JPY"'))
    events = source_events(xml)
    row = review_destination("dividend#KO#2026-07-15", id="dividend-1", type="DIVIDEND",
                             currency="JPY", date="2026-07-15T00:00:00Z", quantity=Decimal("100"),
                             unitPrice=Decimal("25.4"), fee=Decimal("1"))
    proposals, _ = review.refresh_proposals({}, events, [row], {"U1": "acc"}, reconciliation=authority, timezone="UTC")
    # The legacy phase changes the reference only. It does not grant a fee update.
    for item in proposals.values():
        item["status"] = status
    diagnostics.attach_review_amount_causes([finding], proposals, "acc")
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "source-proven correction" in block and expected in block
    assert block.count("Action:") == 1 and "fix it by hand" not in block
    assert "comment" in block
    ambiguous = deepcopy(proposals)
    item = next(iter(ambiguous.values()))
    ambiguous["second"] = dict(item, key="second", **{"source event": "another"})
    original = jpy_case(monkeypatch, amount="2540", price="25.4", fee=1)
    diagnostics.attach_review_amount_causes([original], ambiguous, "acc")
    assert original["readable"]["label"] == "minimal difference, cause unknown"
    for item in proposals.values():
        item["actionable"] = False
        item["status"] = "Partial versioned dividend action coverage"
    partial = jpy_case(monkeypatch, amount="2540", price="25.4", fee=1)
    diagnostics.attach_review_amount_causes([partial], proposals, "acc")
    assert partial["readable"]["label"] == "minimal difference, cause unknown"


@pytest.mark.parametrize("amount", ["2541", "2539"])
def test_coherent_dividend_one_jpy_proven_pattern_both_directions(monkeypatch, amount, caplog):
    finding = jpy_case(monkeypatch, amount=amount)
    assert finding["declared_rate"] == Decimal("25.4")
    assert finding["readable"]["class"] == "information"
    assert finding["readable"]["label"] == "legacy declared-rate rounding"
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "Dividend information: legacy declared-rate rounding" in block
    assert "Reason: Legacy row uses the declared rate; IBKR paid a rounded cash amount." in block
    assert block.count("Action:") == 1 and "  Action: No action: IBKR rounding accepted." in block
    caplog.set_level("INFO")
    counts = diagnostics.log_historical_dividend_comparison([finding], ACC)
    assert counts == {"to_check": 0, "informational": 1, "noise": 0}
    assert "legacy declared-rate rounding" in caplog.text


@pytest.mark.parametrize("case", [
    {"rate": None},
    {"rate": "NaN"},
    {"rate": "Infinity"},
    {"rate": "25.5"},
    {"price": "25.41", "amount": "2540"},
    {"fee": 1, "amount": "2540"},
    {"fee": 1},
    {"quantity": 101},
    {"accrual_quantity": "101"},
    {"second_action": True, "amount": "1271", "price": "25.4"},
], ids=lambda case: ",".join(f"{k}={v}" for k, v in case.items()))
def test_coherent_dividend_declared_rate_negative_boundaries_stay_to_check(monkeypatch, case):
    finding = jpy_case(monkeypatch, **case)
    assert finding["readable"]["class"] == "to_check"
    assert finding["readable"]["label"] != "legacy declared-rate rounding"
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert "No action: IBKR rounding accepted." not in block


def test_coherent_dividend_declared_rate_unit_negatives_are_minimal_cause_unknown(monkeypatch):
    for case in ({"rate": None}, {"fee": 1}, {"price": "25.41", "amount": "2540"}):
        finding = jpy_case(monkeypatch, **case)
        assert finding["readable"]["label"] == "minimal difference, cause unknown"


def test_coherent_dividend_declared_rate_only_one_action_retained(monkeypatch):
    assert jpy_case(monkeypatch)["declared_rate"] == Decimal("25.4")
    assert "declared_rate" not in jpy_case(monkeypatch, second_action=True, amount="1270")
    assert "declared_rate" not in jpy_case(monkeypatch, rate=None)


def test_coherent_dividend_declared_rate_two_units_stay_other(monkeypatch):
    finding = jpy_case(monkeypatch, amount="2542")
    assert finding["readable"]["label"] == "amount difference"


@pytest.mark.parametrize("source_quantity,label", [
    ("1", "Keep"), ("1.0000001", "Keep, quantity differs"),
])
def test_coherent_dividend_keep_quantity_has_no_tolerance(monkeypatch, source_quantity, label):
    xml = report(divs=div_xml()).replace('quantity="100"', f'quantity="{source_quantity}"')
    finding = readable(monkeypatch, [destination(quantity=1, unitPrice=25)], xml=xml)[0]
    assert finding["match"]["confidence"] == "strong"
    block = diagnostics.format_historical_dividend_finding(finding, ACC)
    assert f"    {label}: activity dividend-1 (KO)" in block
    if label != "Keep":
        assert "Action: Compare activity dividend-1" in block
        assert "compare the quantity by hand" in block


@pytest.mark.parametrize("price,expected", [(0.25, False), (0.26, True)])
def test_operator_action_diagnostic_warning_and_summary(monkeypatch, caplog, price, expected):
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    out = new_run_outcome()
    findings = comparison(monkeypatch, [destination(unitPrice=price)])
    counts = diagnostics.log_historical_dividend_comparison(findings, ACC, outcome=out)
    assert bool(out["actions"].get("dividend_check")) == expected
    blocks = [r for r in caplog.records if "Dividend to check:" in r.message]
    assert bool(blocks) == expected
    assert all(r.levelno >= logging.WARNING for r in blocks)
    if expected:
        assert counts["to_check"] > 0
        assert all(r.message.count("Action:") == 1 for r in blocks)


def test_operator_action_diagnostic_limitation_has_no_impossible_reminder(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    from ghostfolio_ibkr_sync.outcome import new_run_outcome
    out = new_run_outcome()
    xml = report(divs=div_xml(amount="15") + div_xml(amount="10").replace('actionID="A1"', 'actionID="A2"'))
    findings = comparison(monkeypatch, [destination(unitPrice=0.15), destination(id="dividend-2", unitPrice=0.10)], xml)
    assert findings[0]["reason"] == "component partition identity not proven"
    diagnostics.log_historical_dividend_comparison(findings, ACC, outcome=out)
    assert out["actions"] == {}
    assert "Evidence limitation" in caplog.text


@pytest.mark.parametrize("raw,profile_code,source_code", [(None, "USD", "USD"), ("KRW", "USD", "KRW"), ("KRW", "KRW", "KRW")])
def test_effective_currency_resolution_diagnostics(monkeypatch, raw, profile_code, source_code):
    row = destination(currency=raw)
    row["assetProfile"]["currency"] = profile_code
    xml = report(divs=div_xml().replace('currency="USD"', f'currency="{source_code}"'))
    finding = currency_finding(monkeypatch, [row], xml=xml)
    assert finding["category"] == "coherent_single"
    assert finding["denomination"] == source_code
