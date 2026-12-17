"""Safe ingestion and reconciliation of user-supplied affiliate reports.

The importer normalizes a bounded CSV or JSON export using explicit column
mappings, then delegates all business calculations to the shared financial
reconciliation function. It never connects to an affiliate network.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.financial_analysis import analyze_affiliate_campaign_performance


MAX_REPORT_BYTES = 2_000_000
MAX_REPORT_ROWS = 10_000
MAX_CELL_CHARS = 10_000
MAX_AMOUNT = Decimal("1000000000000000")

_REQUIRED_NUMERIC_FIELDS = (
    "sessions",
    "clicks",
    "conversions",
    "orders",
    "attributed_order_sales",
    "gross_commissions",
    "approved_commissions",
)
_OPTIONAL_NUMERIC_FIELDS = (
    "paid_commissions",
    "traffic_costs",
    "fixed_costs",
)
_ALLOWED_MAPPING_FIELDS = frozenset(
    (*_REQUIRED_NUMERIC_FIELDS, *_OPTIONAL_NUMERIC_FIELDS, "row_id", "cohort_id", "currency", "report_date")
)
_AMOUNT_PATTERN = re.compile(r"^[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+]?\d+)?$")


def _clean_label(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a non-empty string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > maximum or any(ord(char) < 32 for char in cleaned):
        raise ValueError(f"{field} must be a non-empty string of at most {maximum} characters.")
    return cleaned


def _parse_report_rows(report_data: str, report_format: str) -> tuple[list[dict[str, Any]], list[str]]:
    if not isinstance(report_data, str) or not report_data.strip():
        raise ValueError("report_data must contain CSV or JSON text.")
    if len(report_data.encode("utf-8")) > MAX_REPORT_BYTES:
        raise ValueError("report_data exceeds the 2 MB import limit.")

    if report_format == "csv":
        try:
            parsed_rows = list(csv.reader(io.StringIO(report_data, newline=""), strict=True))
        except csv.Error as exc:
            raise ValueError("report_data contains malformed CSV.") from exc
        if not parsed_rows:
            raise ValueError("CSV report must include a header and at least one data row.")
        headers = [str(item).strip() for item in parsed_rows[0]]
        if not headers or any(not item for item in headers):
            raise ValueError("CSV report headers must be non-empty.")
        if len(set(headers)) != len(headers):
            raise ValueError("CSV report headers must be unique after trimming whitespace.")
        rows: list[dict[str, Any]] = []
        for line_number, values in enumerate(parsed_rows[1:], start=2):
            if not values or all(not str(value).strip() for value in values):
                continue
            if len(values) != len(headers):
                raise ValueError(f"CSV row {line_number} does not have the same number of columns as the header.")
            if any(len(str(value)) > MAX_CELL_CHARS for value in values):
                raise ValueError(f"CSV row {line_number} contains a cell that exceeds the size limit.")
            rows.append(dict(zip(headers, values)))
            if len(rows) > MAX_REPORT_ROWS:
                raise ValueError("Affiliate report exceeds the 10,000-row import limit.")
        if not rows:
            raise ValueError("CSV report must contain at least one non-empty data row.")
        return rows, headers

    if report_format == "json":
        def reject_duplicate_keys(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"JSON report contains a duplicate field name: {key}.")
                result[key] = value
            return result

        try:
            payload = json.loads(
                report_data,
                parse_float=Decimal,
                parse_int=Decimal,
                object_pairs_hook=reject_duplicate_keys,
            )
        except (json.JSONDecodeError, InvalidOperation) as exc:
            raise ValueError("report_data must be valid JSON.") from exc
        if not isinstance(payload, list) or not payload:
            raise ValueError("JSON report must be a non-empty array of row objects.")
        if len(payload) > MAX_REPORT_ROWS:
            raise ValueError("Affiliate report exceeds the 10,000-row import limit.")
        if any(not isinstance(row, dict) for row in payload):
            raise ValueError("Every JSON report row must be an object.")
        headers = list(payload[0].keys())
        if not headers or any(not isinstance(key, str) or not key.strip() for key in headers):
            raise ValueError("JSON report field names must be non-empty strings.")
        for row_number, row in enumerate(payload, start=1):
            if any(not isinstance(key, str) for key in row):
                raise ValueError(f"JSON report row {row_number} contains a non-string field name.")
            if any(isinstance(value, (dict, list)) for value in row.values()):
                raise ValueError(f"JSON report row {row_number} must contain only scalar field values.")
            if any(len(str(value)) > MAX_CELL_CHARS for value in row.values() if value is not None):
                raise ValueError(f"JSON report row {row_number} contains a cell that exceeds the size limit.")
        return payload, headers

    raise ValueError("format must be either csv or json.")


def _parse_amount(value: Any, field: str, row_number: int) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Row {row_number}: {field} must be a non-negative numeric value.")
    raw = str(value).strip()
    if not raw or not _AMOUNT_PATTERN.fullmatch(raw):
        raise ValueError(f"Row {row_number}: {field} must be a non-negative numeric value without currency symbols or separators.")
    try:
        amount = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"Row {row_number}: {field} must be a valid numeric value.") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"Row {row_number}: {field} must be a finite non-negative amount.")
    if amount > MAX_AMOUNT:
        raise ValueError(f"Row {row_number}: {field} exceeds the supported amount.")
    return amount


def _validate_currency(value: Any) -> str:
    currency = _clean_label(value, "currency", 12).upper()
    if not currency.replace("-", "").isalnum():
        raise ValueError("currency must be a short alphanumeric label.")
    return currency


def _validate_period(arguments: dict[str, Any]) -> tuple[str | None, str | None]:
    start = arguments.get("period_start")
    end = arguments.get("period_end")
    if start is None and end is None:
        return None, None
    if start is None or end is None:
        raise ValueError("period_start and period_end must be supplied together.")
    start_text = _clean_label(start, "period_start", 10)
    end_text = _clean_label(end, "period_end", 10)
    try:
        start_date = date.fromisoformat(start_text)
        end_date = date.fromisoformat(end_text)
    except ValueError as exc:
        raise ValueError("Report period dates must use YYYY-MM-DD format.") from exc
    if start_date.isoformat() != start_text or end_date.isoformat() != end_text:
        raise ValueError("Report period dates must use YYYY-MM-DD format.")
    if end_date < start_date:
        raise ValueError("period_end must not be earlier than period_start.")
    return start_text, end_text


def import_affiliate_report(arguments: dict[str, Any]) -> dict[str, Any]:
    """Import one user-supplied affiliate report and reconcile its declared cohort."""
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    report_format = arguments.get("format")
    if not isinstance(report_format, str) or report_format not in {"csv", "json"}:
        raise ValueError("format must be either csv or json.")
    rows, headers = _parse_report_rows(arguments.get("report_data"), report_format)

    mapping = arguments.get("field_mapping")
    if not isinstance(mapping, dict):
        raise ValueError("field_mapping must be an object mapping report columns to canonical fields.")
    unknown_fields = set(mapping) - _ALLOWED_MAPPING_FIELDS
    if unknown_fields:
        raise ValueError("field_mapping contains unsupported canonical fields.")
    missing_fields = set(_REQUIRED_NUMERIC_FIELDS) - set(mapping)
    if missing_fields:
        raise ValueError(
            "field_mapping must include: " + ", ".join(sorted(missing_fields)) + "."
        )

    normalized_mapping: dict[str, str] = {}
    for canonical, source_column in mapping.items():
        if not isinstance(source_column, str) or not source_column.strip():
            raise ValueError(f"field_mapping.{canonical} must name a non-empty source column.")
        normalized_mapping[canonical] = source_column.strip()
    if len(set(normalized_mapping.values())) != len(normalized_mapping):
        raise ValueError("Each canonical field must map to a different report column.")
    unavailable_columns = set(normalized_mapping.values()) - set(headers)
    if unavailable_columns:
        raise ValueError(
            "The report is missing mapped columns: " + ", ".join(sorted(unavailable_columns)) + "."
        )

    cohort_id = _clean_label(arguments.get("cohort_id"), "cohort_id", 120)
    currency = _validate_currency(arguments.get("currency"))
    period_start, period_end = _validate_period(arguments)
    if "report_date" in mapping and (period_start is None or period_end is None):
        raise ValueError("report_date mapping requires period_start and period_end.")
    period_start_date = date.fromisoformat(period_start) if period_start else None
    period_end_date = date.fromisoformat(period_end) if period_end else None

    sums = {field: Decimal("0") for field in (*_REQUIRED_NUMERIC_FIELDS, *(
        field for field in _OPTIONAL_NUMERIC_FIELDS if field in mapping
    ))}
    paid_blank_rows = 0
    paid_populated_rows = 0
    seen_row_ids: set[str] = set()

    for row_index, row in enumerate(rows, start=1):
        if "row_id" in mapping:
            raw_row_id = row.get(mapping["row_id"])
            row_id = _clean_label(raw_row_id, f"row_id at report row {row_index}", 200)
            if row_id in seen_row_ids:
                raise ValueError(f"Duplicate report row ID detected at row {row_index}: {row_id}.")
            seen_row_ids.add(row_id)

        if "cohort_id" in mapping:
            row_cohort = _clean_label(row.get(mapping["cohort_id"]), f"cohort_id at report row {row_index}", 120)
            if row_cohort != cohort_id:
                raise ValueError(f"Report row {row_index} belongs to a different cohort.")
        if "currency" in mapping:
            row_currency = _validate_currency(row.get(mapping["currency"]))
            if row_currency != currency:
                raise ValueError(f"Report row {row_index} uses a different currency.")
        if "report_date" in mapping:
            raw_date = _clean_label(row.get(mapping["report_date"]), f"report_date at row {row_index}", 10)
            try:
                row_date = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise ValueError(f"Report row {row_index} report_date must use YYYY-MM-DD format.") from exc
            if row_date.isoformat() != raw_date:
                raise ValueError(f"Report row {row_index} report_date must use YYYY-MM-DD format.")
            if row_date < period_start_date or row_date > period_end_date:
                raise ValueError(f"Report row {row_index} date falls outside the declared reporting period.")

        for field in _REQUIRED_NUMERIC_FIELDS:
            amount = _parse_amount(row.get(mapping[field]), field, row_index)
            if field in {"sessions", "clicks", "conversions", "orders"} and amount != amount.to_integral_value():
                raise ValueError(f"Row {row_index}: {field} must be a whole-number count.")
            sums[field] += amount

        for field in ("traffic_costs", "fixed_costs"):
            if field in mapping:
                sums[field] += _parse_amount(row.get(mapping[field]), field, row_index)

        if "paid_commissions" in mapping:
            raw_paid = row.get(mapping["paid_commissions"])
            if raw_paid is None or not str(raw_paid).strip():
                paid_blank_rows += 1
            else:
                paid_populated_rows += 1
                sums["paid_commissions"] += _parse_amount(raw_paid, "paid_commissions", row_index)

    if paid_blank_rows and paid_populated_rows:
        raise ValueError(
            "paid_commissions must be populated for every row or blank for every row; partial payout totals are ambiguous."
        )
    if paid_blank_rows == len(rows):
        sums.pop("paid_commissions", None)

    for field, value in sums.items():
        if value > MAX_AMOUNT:
            raise ValueError(f"Aggregated {field} exceeds the supported amount.")

    calculation_input: dict[str, Any] = {
        field: int(value) if field in {"sessions", "clicks", "conversions", "orders"} else float(value)
        for field, value in sums.items()
    }
    calculation_input["currency"] = currency
    reconciliation = analyze_affiliate_campaign_performance(calculation_input)

    raw_source = arguments.get("source_name")
    source_name = _clean_label(raw_source, "source_name", 100) if raw_source is not None else None
    raw_report_id = arguments.get("report_id")
    report_id = _clean_label(raw_report_id, "report_id", 120) if raw_report_id is not None else None

    return {
        "status": "imported_and_reconciled",
        "report_metadata": {
            "source_name": source_name,
            "report_id": report_id,
            "cohort_id": cohort_id,
            "period_start": period_start,
            "period_end": period_end,
            "format": report_format,
            "rows_imported": len(rows),
            "currency": currency,
        },
        "import_integrity": {
            "row_ids_unique": True if "row_id" in mapping else None,
            "row_id_column": mapping.get("row_id"),
            "row_cohort_matches_declaration": True if "cohort_id" in mapping else None,
            "row_currency_matches_declaration": True if "currency" in mapping else None,
            "row_dates_within_reporting_period": True if "report_date" in mapping else None,
            "partial_paid_commission_rows_rejected": True,
            "raw_report_retained": False,
            "traffic_costs_mapped": "traffic_costs" in mapping,
            "fixed_costs_mapped": "fixed_costs" in mapping,
            "paid_commissions_reported": "paid_commissions" in mapping and paid_blank_rows == 0,
        },
        "reconciliation": reconciliation,
        "limitations": [
            "The importer processes only the report text supplied to this tool; it does not authenticate a network, account, report, attribution model, or statement.",
            "Column meanings and reporting definitions must be checked against the provider's current documentation before mapping.",
            "Rows are aggregated as one declared attribution cohort. Do not combine overlapping date ranges, currencies, campaigns, or attribution windows.",
            "When report_date is mapped, every row is checked against the inclusive declared period; without that mapping, period metadata is not independently verified against row dates.",
            "A paid-commission column is reported as unknown when all its rows are blank; mixed blank and populated payout rows are rejected.",
            "Unmapped traffic costs or fixed costs are treated as zero; reported profit excludes any costs not mapped into the import.",
            "The importer does not fetch reports, create affiliate links, join programs, purchase traffic, send messages, or move money.",
        ],
    }
