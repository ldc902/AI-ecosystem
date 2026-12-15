from app.agent_planning import (
    TASK_PLAN_REQUIRED_SECTIONS,
    _task_plan_has_required_sections,
    build_fallback_task_plan,
)


def test_fallback_plan_is_task_specific_and_contains_all_analysis_sections():
    task = (
        "Implement durable agent memory search, add regression tests for cross-agent "
        "isolation, and commit the changes to eco32."
    )

    plan = build_fallback_task_plan(task)

    assert _task_plan_has_required_sections(plan)
    assert "Implement durable agent memory search" in plan
    assert "regression tests for cross-agent isolation" in plan
    assert "commit the changes to eco32" in plan
    assert "Decompose the assigned task into concrete deliverables" in plan
    assert "Validate every deliverable against its acceptance checks" in plan
    for heading in TASK_PLAN_REQUIRED_SECTIONS:
        assert f"{heading}:" in plan


def test_fallback_plan_bounds_long_task_briefs_without_dropping_its_structure():
    task = "Build and verify a durable agent capability. " * 100
    plan = build_fallback_task_plan(task)

    assert len(plan) < 7000
    assert "[task brief truncated; the full request remains in execution context]" in plan
    assert _task_plan_has_required_sections(plan)
    for heading in TASK_PLAN_REQUIRED_SECTIONS:
        assert f"{heading}:" in plan


def test_fallback_plan_handles_missing_task_text_without_inventing_a_goal():
    plan = build_fallback_task_plan("  \n ")

    assert _task_plan_has_required_sections(plan)
    assert "No explicit task text was available" in plan
    assert "stop before execution if no actionable objective exists" in plan
