from types import SimpleNamespace

import pytest

from app.go_to_market import (
    build_product_go_to_market_pack,
    go_to_market_plan_matches_task,
)


def _build(**overrides):
    product = SimpleNamespace(
        id="private-product-1",
        name="Operations Reporting Toolkit",
        description="A private reporting automation product.",
    )
    values = {
        "business_model": "saas",
        "target_customer": "Small operations teams with recurring reporting work",
        "problem": "Teams spend hours combining reports from separate business systems",
        "offer": "A reporting workflow that combines recurring reports into one review process",
        "differentiator": "Designed around the team's existing reporting steps rather than a generic dashboard",
        "pricing_model": "subscription",
        "price_and_terms": "Monthly subscription; final price requires buyer and cost validation.",
        "channels": ["search_content", "marketplaces", "partnerships", "direct_sales"],
        "constraints": ["Keep the first experiment small", "No customer data in public examples"],
        "launch_window_days": 21,
        "spend_ceiling": None,
        "validation_summary": {
            "summary": {
                "record_count": 2,
                "outcome_record_counts": {"positive": 1, "neutral": 1, "negative": 0, "inconclusive": 0},
                "event_type_record_counts": {"problem_interview": 1, "pricing_feedback": 1},
            }
        },
    }
    values.update(overrides)
    return product, build_product_go_to_market_pack(product, **values)


def test_go_to_market_pack_builds_distinct_channel_experiments_and_sales_assets():
    product, result = _build()
    files = result["files"]
    plan = result["plan"]

    assert plan["product_id"] == product.id
    assert plan["product_name"] == product.name
    assert plan["business_model"] == "saas"
    assert plan["execution_status"] == "prepared_not_launched"
    assert plan["external_actions_performed"] is False
    assert plan["market_demand_verified"] is False
    assert plan["sales_verified"] is False
    assert plan["revenue_verified"] is False
    assert plan["validation_evidence"]["record_count"] == 2
    assert plan["validation_evidence"]["independently_verified"] is False
    assert len(plan["channels"]) == 4
    assert {item["channel_id"] for item in plan["channels"]} == {
        "search_content", "marketplaces", "partnerships", "direct_sales",
    }
    assert all(item["status"] == "prepared_not_launched" for item in plan["channels"])
    assert all(item["actual_results"] is None for item in plan["channels"])
    assert "fees" in next(x for x in plan["channels"] if x["channel_id"] == "marketplaces")["guardrail"]
    assert "No commission" in next(x for x in plan["channels"] if x["channel_id"] == "partnerships")["guardrail"]
    assert "No automated scraping" in next(x for x in plan["channels"] if x["channel_id"] == "direct_sales")["guardrail"]
    assert len(files) == 7
    assert all(result["plan_id"] in path for path in result["file_paths"])
    assert any(path.endswith("landing-page-copy.md") for path in files)
    assert any(path.endswith("marketplace-listing-draft.md") for path in files)
    assert any(path.endswith("partner-brief.md") for path in files)
    assert any(path.endswith("direct-sales-preparation.md") for path in files)
    assert any(path.endswith("measurement-template.csv") for path in files)

    landing = next(value for path, value in files.items() if path.endswith("landing-page-copy.md"))
    assert product.name in landing
    assert "not been published" in landing
    listing = next(value for path, value in files.items() if path.endswith("marketplace-listing-draft.md"))
    assert "no listing has been submitted or published" in listing


def test_go_to_market_plan_identity_is_deterministic_and_changes_with_plan_inputs():
    _, first = _build()
    _, repeated = _build()
    _, changed = _build(channels=["communities", "referrals", "launch_platforms"])

    assert first["plan_id"] == repeated["plan_id"]
    assert first["file_paths"] == repeated["file_paths"]
    assert first["plan_id"] != changed["plan_id"]
    assert all(path.startswith("go-to-market/plans/") for path in first["file_paths"])


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"channels": ["search_content", "search_content", "marketplaces"]}, "unique"),
        ({"channels": ["search_content", "marketplaces"]}, "between 3 and 8"),
        ({"channels": ["search_content", "marketplaces", "unknown_channel"]}, "Unsupported"),
        ({"business_model": "unknown_model"}, "business_model"),
        ({"pricing_model": "cryptocurrency"}, "pricing_model"),
        ({"launch_window_days": 4}, "launch_window_days"),
        ({"target_customer": "short"}, "target_customer"),
    ],
)
def test_go_to_market_pack_rejects_invalid_inputs(overrides, match):
    with pytest.raises(ValueError, match=match):
        _build(**overrides)


def test_go_to_market_task_intent_matches_requested_acquisition_work():
    assert go_to_market_plan_matches_task("Prepare a multi-channel go-to-market plan for my product.")
    assert go_to_market_plan_matches_task("Build the customer acquisition channel strategy.")
    assert go_to_market_plan_matches_task("Create a launch plan and sales enablement pack.")
    assert not go_to_market_plan_matches_task("Review the product source files.")
    assert not go_to_market_plan_matches_task("Do not create a marketing plan.")
    assert not go_to_market_plan_matches_task("")
