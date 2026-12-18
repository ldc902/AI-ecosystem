import json

import pytest

from app.affiliate_reporting import import_affiliate_report


CSV_HEADER = (
    "day,sessions,clicks,conversions,orders,sales,gross,approved,paid,"
    "traffic,fixed,txid,currency,cohort"
)
CSV_ROWS = (
    "2026-11-01,1000,100,10,10,1200,120,100,80,20,5,day-1,USD,campaign-nov\n"
    "2026-11-02,2000,200,20,20,2400,240,200,160,40,5,day-2,USD,campaign-nov"
)
MAPPING = {
    "sessions": "sessions",
    "clicks": "clicks",
    "conversions": "conversions",
    "orders": "orders",
    "attributed_order_sales": "sales",
    "gross_commissions": "gross",
    "approved_commissions": "approved",
    "paid_commissions": "paid",
    "traffic_costs": "traffic",
    "fixed_costs": "fixed",
    "row_id": "txid",
    "currency": "currency",
    "cohort_id": "cohort",
    "report_date": "day",
}


def _args(report_data=CSV_HEADER + "\n" + CSV_ROWS, **overrides):
    result = {
        "format": "csv",
        "report_data": report_data,
        "field_mapping": MAPPING,
        "cohort_id": "campaign-nov",
        "currency": "USD",
        "source_name": "Example affiliate network",
        "report_id": "statement-2026-11",
        "period_start": "2026-11-01",
        "period_end": "2026-11-30",
    }
    result.update(overrides)
    return result


def test_import_affiliate_report_aggregates_csv_and_reconciles_cash_separately():
    result = import_affiliate_report(_args())
    assert result["status"] == "imported_and_reconciled"
    assert result["report_metadata"]["rows_imported"] == 2
    assert result["report_metadata"]["cohort_id"] == "campaign-nov"
    assert result["import_integrity"]["row_ids_unique"] is True
    assert result["import_integrity"]["row_cohort_matches_declaration"] is True
    assert result["import_integrity"]["row_currency_matches_declaration"] is True
    assert result["import_integrity"]["row_dates_within_reporting_period"] is True

    report = result["reconciliation"]
    assert report["activity"] == {
        "sessions": 3000,
        "clicks": 300,
        "conversions": 30,
        "orders": 30,
        "attributed_order_sales": 3600.0,
    }
    assert report["commission_reconciliation"]["gross_commissions"] == 360.0
    assert report["commission_reconciliation"]["approved_commissions"] == 300.0
    assert report["commission_reconciliation"]["paid_commissions"] == 240.0
    assert report["commission_reconciliation"]["unpaid_approved_commissions"] == 60.0
    assert report["period_economics"]["total_costs"] == 70.0
    assert report["period_economics"]["operating_profit_on_approved_commissions"] == 230.0
    assert report["period_economics"]["cash_result_on_paid_commissions"] == 170.0


def test_import_affiliate_report_supports_json_and_unknown_paid_amounts():
    rows = [
        {
            "visits": 10, "taps": 2, "leads": 1, "orders": 1,
            "sales": 25, "gross": 5, "approved": 4,
        },
    ]
    result = import_affiliate_report({
        "format": "json",
        "report_data": json.dumps(rows),
        "field_mapping": {
            "sessions": "visits", "clicks": "taps", "conversions": "leads",
            "orders": "orders", "attributed_order_sales": "sales",
            "gross_commissions": "gross", "approved_commissions": "approved",
        },
        "cohort_id": "json-cohort",
        "currency": "USD",
    })
    report = result["reconciliation"]
    assert report["commission_reconciliation"]["paid_commissions"] is None
    assert report["period_economics"]["cash_result_on_paid_commissions"] is None
    assert report["period_economics"]["operating_profit_on_approved_commissions"] == 4.0
    assert result["import_integrity"]["traffic_costs_mapped"] is False
    assert result["import_integrity"]["fixed_costs_mapped"] is False
    assert any("Unmapped traffic costs" in item for item in result["limitations"])


@pytest.mark.parametrize(
    "report_data, mapping, message",
    [
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace("day-2", "day-1"),
            MAPPING,
            "Duplicate report row ID",
        ),
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace(",160,40,5,day-2", ",,40,5,day-2"),
            MAPPING,
            "paid_commissions must be populated for every row",
        ),
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace("campaign-nov", "campaign-dec", 1),
            MAPPING,
            "different cohort",
        ),
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace(",USD,campaign-nov", ",EUR,campaign-nov", 1),
            MAPPING,
            "different currency",
        ),
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace(",120,100,80,", ",120,500,80,", 1),
            MAPPING,
            "approved_commissions must not exceed gross_commissions",
        ),
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace(",1000,100,", ",1000,not-a-number,", 1),
            MAPPING,
            "clicks must be a non-negative numeric value",
        ),
    ],
)
def test_import_affiliate_report_rejects_ambiguous_or_inconsistent_rows(
    report_data, mapping, message
):
    with pytest.raises(ValueError, match=message):
        import_affiliate_report(_args(report_data=report_data, field_mapping=mapping))


def test_import_affiliate_report_requires_explicit_complete_column_mapping():
    mapping = dict(MAPPING)
    mapping.pop("approved_commissions")
    with pytest.raises(ValueError, match="field_mapping must include"):
        import_affiliate_report(_args(field_mapping=mapping))


def test_import_affiliate_report_rejects_duplicate_headers_and_malformed_csv():
    duplicate_header = "sessions,sessions\n1,1"
    with pytest.raises(ValueError, match="headers must be unique"):
        import_affiliate_report(_args(
            report_data=duplicate_header,
            field_mapping={"sessions": "sessions"},
        ))
    with pytest.raises(ValueError, match="same number of columns"):
        import_affiliate_report(_args(
            report_data=CSV_HEADER + "\n1,2",
        ))


def test_import_affiliate_report_rejects_invalid_period_and_oversized_input():
    with pytest.raises(ValueError, match="must not be earlier"):
        import_affiliate_report(_args(period_start="2026-11-30", period_end="2026-11-01"))
    with pytest.raises(ValueError, match="2 MB import limit"):
        import_affiliate_report(_args(report_data="x" * 2_000_001))


def test_import_affiliate_report_rejects_non_integer_counts_and_duplicate_json_keys():
    invalid_rows = [
        {
            "visits": 10.5, "taps": 2, "leads": 1, "orders": 1,
            "sales": 25, "gross": 5, "approved": 4,
        },
    ]
    mapping = {
        "sessions": "visits", "clicks": "taps", "conversions": "leads",
        "orders": "orders", "attributed_order_sales": "sales",
        "gross_commissions": "gross", "approved_commissions": "approved",
    }
    with pytest.raises(ValueError, match="whole-number count"):
        import_affiliate_report({
            "format": "json", "report_data": json.dumps(invalid_rows),
            "field_mapping": mapping, "cohort_id": "cohort", "currency": "USD",
        })
    with pytest.raises(ValueError, match="duplicate field name"):
        import_affiliate_report({
            "format": "json",
            "report_data": '[{"sessions":1,"sessions":2}]',
            "field_mapping": {"sessions": "sessions"},
            "cohort_id": "cohort", "currency": "USD",
        })


def test_import_affiliate_report_requires_paid_values_to_be_complete_when_mapped():
    report = (
        "s,c,v,o,sales,gross,approved,paid\n"
        "1,1,1,1,10,2,2,\n"
    )
    result = import_affiliate_report({
        "format": "csv",
        "report_data": report,
        "field_mapping": {
            "sessions": "s", "clicks": "c", "conversions": "v", "orders": "o",
            "attributed_order_sales": "sales", "gross_commissions": "gross",
            "approved_commissions": "approved", "paid_commissions": "paid",
        },
        "cohort_id": "cohort", "currency": "USD",
    })
    assert result["reconciliation"]["commission_reconciliation"]["paid_commissions"] is None


@pytest.mark.parametrize(
    "report_data, message",
    [
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace("2026-11-02", "2026-12-02"),
            "falls outside the declared reporting period",
        ),
        (
            CSV_HEADER + "\n" + CSV_ROWS.replace("2026-11-02", "11/02/2026"),
            "report_date must use YYYY-MM-DD format",
        ),
    ],
)
def test_import_affiliate_report_checks_each_mapped_row_date(report_data, message):
    with pytest.raises(ValueError, match=message):
        import_affiliate_report(_args(report_data=report_data))


def test_import_affiliate_report_requires_declared_period_when_dates_are_mapped():
    arguments = _args(period_start=None, period_end=None)
    with pytest.raises(ValueError, match="report_date mapping requires period_start and period_end"):
        import_affiliate_report(arguments)
