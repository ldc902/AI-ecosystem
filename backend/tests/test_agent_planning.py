from app.agent_planning import (
    TASK_PLAN_REQUIRED_SECTIONS,
    _task_plan_has_required_sections,
    build_fallback_task_plan,
    task_plan_token_budget,
)



def test_task_plan_token_budget_reduces_short_queries_without_skipping_planning():
    assert task_plan_token_budget("Hello", 1200) == 512
    assert task_plan_token_budget("What is this project for?", 1200) == 512
    assert task_plan_token_budget("Please create a short 5-second video.", 1200) == 768


def test_agent_execution_budget_preserves_defaults_for_a_simple_fallback_task():
    from app.agent_planning import (
        build_agent_execution_budget,
        build_fallback_task_plan,
        build_task_plan_record,
    )

    plan = build_task_plan_record(
        build_fallback_task_plan("Inspect recent commits from a public repository."),
        source="kernel_fallback",
    )
    budget = build_agent_execution_budget(plan)

    assert budget["strategy"] == "adaptive_task_complexity"
    assert budget["complexity_units"] == 1
    assert budget["max_tool_turns"] == 8
    assert budget["max_external_tool_calls"] == 12


def test_agent_execution_budget_scales_for_long_fallback_task_briefs():
    from app.agent_planning import build_agent_execution_budget

    plan = {
        "source": "kernel_fallback",
        "goal": "deliver " * 240,
        "acceptance_criteria": ["Complete the requested task."],
        "work_units": [],
    }
    budget = build_agent_execution_budget(plan)

    assert budget["goal_word_count"] == 240
    assert budget["complexity_units"] == 2
    assert budget["max_tool_turns"] == 16
    assert budget["max_external_tool_calls"] == 24


def test_agent_execution_budget_scales_for_multi_deliverable_model_plans():
    from app.agent_planning import build_agent_execution_budget

    plan = {
        "source": "model",
        "goal": "Deliver a multi-stage product across several independent work packages.",
        "acceptance_criteria": [f"Verify deliverable {index}." for index in range(8)],
        "work_units": [{"unit_id": f"work-{index:02d}"} for index in range(1, 7)],
    }
    budget = build_agent_execution_budget(plan)

    assert budget["complexity_units"] == 6
    assert budget["max_tool_turns"] == 48
    assert budget["max_external_tool_calls"] == 72
    assert budget["work_unit_count"] == 6
    assert budget["acceptance_criterion_count"] == 8


def test_agent_execution_budget_clamps_only_at_the_task_execution_ceiling():
    from app.agent_planning import build_agent_execution_budget

    plan = {
        "source": "model",
        "goal": "Execute the complete multi-deliverable task.",
        "acceptance_criteria": [f"Criterion {index}." for index in range(32)],
        "work_units": [{"unit_id": f"work-{index:02d}"} for index in range(1, 17)],
    }
    budget = build_agent_execution_budget(plan)

    assert budget["complexity_units"] == 8
    assert budget["max_tool_turns"] == 64
    assert budget["max_external_tool_calls"] == 96
    assert budget["work_unit_count"] == 8
    assert budget["acceptance_criterion_count"] == 32


def test_task_plan_token_budget_preserves_full_capacity_for_complex_or_income_work():
    multi_domain = (
        "Build a website, connect payment integrations, create promotional videos, "
        "and develop a customer acquisition strategy."
    )
    assert task_plan_token_budget(multi_domain, 1200) == 1200
    assert task_plan_token_budget("Let's make money", 1200) == 1200
    assert task_plan_token_budget("Design an unfamiliar system.\nThen implement and verify it.", 1200) == 1200
    assert task_plan_token_budget("A highly detailed request " * 30, 1200) == 1200


def test_task_plan_token_budget_respects_the_configured_ceiling():
    assert task_plan_token_budget("Hello", 400) == 400
    assert task_plan_token_budget("Create a simple image", 2048) == 768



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
    assert "Evaluation and decision rationale:" in plan
    assert "feasibility remains conditional" in plan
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



def test_plan_rejects_repeated_filler_even_when_every_heading_is_present():
    filler = "\n".join(f"{heading}: xxxxxxxxxx" for heading in TASK_PLAN_REQUIRED_SECTIONS)

    assert not _task_plan_has_required_sections(filler)


def test_plan_accepts_short_but_distinct_substantive_sections():
    sections = {
        "Goal": "Ship durable memory.",
        "Acceptance criteria": "Tests pass reliably.",
        "Known constraints and context": "Preserve privacy boundaries.",
        "Unknowns and prerequisites": "Check provider availability.",
        "Ordered strategy": "1. Inspect source files. 2. Implement the kernel. 3. Verify regression tests.",
        "Risks, permissions and approval gates": "Require explicit authorization.",
        "Verification and completion criteria": "Run focused regression tests.",
    }
    plan = "\n".join(f"{heading}: {sections[heading]}" for heading in TASK_PLAN_REQUIRED_SECTIONS)

    assert _task_plan_has_required_sections(plan)


def test_plan_accepts_markdown_sections_with_multiline_bullets():
    sections = []
    for index, heading in enumerate(TASK_PLAN_REQUIRED_SECTIONS, start=1):
        if heading == "Ordered strategy":
            sections.append(
                f"## {index}. {heading}\n"
                "1. Inspect the assigned task carefully.\n"
                "2. Verify the expected output independently."
            )
        else:
            sections.append(
                f"## {index}. {heading}\n"
                "- First substantive point\n"
                "- Second verified point"
            )

    assert _task_plan_has_required_sections("\n".join(sections))



def test_plan_rejects_missing_or_misordered_execution_steps():
    valid = build_fallback_task_plan("Add a memory regression test.")
    assert _task_plan_has_required_sections(valid)

    unnumbered = valid.replace(
        "1. Decompose the assigned task",
        "Decompose the assigned task",
    )
    assert not _task_plan_has_required_sections(unnumbered)

    skipped_number = valid.replace(
        "2. Map dependencies",
        "3. Map dependencies",
    )
    assert not _task_plan_has_required_sections(skipped_number)

    one_step = valid.replace(
        "Ordered strategy: 1. Decompose the assigned task into concrete deliverables and observable acceptance checks. 2. Map dependencies and identify the facts, files, services, and permissions required for each deliverable. 3. Verify prerequisites and gather current evidence before relying on assumptions. 4. Execute the smallest authorized sequence incrementally, preserving completed work and recording outcomes. 5. Validate every deliverable against its acceptance checks and revise incomplete items.",
        "Ordered strategy: 1. Inspect the assigned task and prepare its deliverables.",
    )
    assert not _task_plan_has_required_sections(one_step)


def test_eight_step_execution_plans_survive_routing_checkpoint_and_rendering():
    from app.agent_planning import (
        MAX_TASK_PLAN_WORK_UNITS,
        build_execution_capability_routes,
        build_task_plan_record,
        build_work_unit_progress,
        render_execution_work_breakdown,
    )

    objectives = [
        "Research current customer needs and market evidence.",
        "Analyze competitor positioning and pricing.",
        "Design product requirements and system architecture.",
        "Build the core application and public API.",
        "Create the visual identity and launch assets.",
        "Prepare customer communications and launch materials.",
        "Configure product analytics and the operations dashboard.",
        "Validate the complete release and prepare the final handover.",
    ]
    strategy = "\n".join(
        f"{index}. {objective}"
        for index, objective in enumerate(objectives, start=1)
    )
    dependencies = "\n".join(
        f"{index}: " + ("none" if index == 1 else f"work-{index - 1:02d}")
        for index in range(1, MAX_TASK_PLAN_WORK_UNITS + 1)
    )
    contracts = "\n".join(
        f"{index}: inputs=" + (
            "owner brief" if index == 1 else f"work-{index - 1:02d} deliverable"
        )
        + f" | outputs=Stage {index} deliverable | checks=Stage {index} acceptance evidence"
        for index in range(1, MAX_TASK_PLAN_WORK_UNITS + 1)
    )
    plan = f"""Goal: Deliver an integrated eight-stage product launch package.
Acceptance criteria:
- All eight planned deliverables are represented in the execution record.
- Every unit has explicit inputs, outputs, and acceptance checks.
- Declared prerequisites are enforced before dependent work begins.
- The complete plan remains available for routing, checkpointing, and review.
Known constraints and context: Use only capabilities exposed to the current agent.
Unknowns and prerequisites: Confirm runtime availability and permissions before external actions.
Ordered strategy:
{strategy}
Work-unit dependencies:
{dependencies}
Work-unit contracts:
{contracts}
Risks, permissions and approval gates: External writes require explicit task intent and applicable approval.
Verification and completion criteria: Verify each stage against its acceptance evidence and report unresolved blockers.
"""

    assert _task_plan_has_required_sections(plan)
    record = build_task_plan_record(plan)
    assert record is not None
    assert len(record["work_units"]) == MAX_TASK_PLAN_WORK_UNITS
    assert record["work_units"][-1]["unit_id"] == "work-08"
    assert record["work_units"][-1]["depends_on"] == ["work-07"]
    assert record["work_units"][-1]["output_deliverables"] == "Stage 8 deliverable"
    assert record["work_execution_graph"]["dependency_status"] == "declared"
    assert record["work_execution_graph"]["parallel_waves"][-1] == ["work-08"]

    routes = build_execution_capability_routes(
        record,
        {"mcp_release_validation"},
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
        connected_tool_names={"mcp_release_validation"},
        available_tool_descriptions={
            "mcp_release_validation": (
                "Validate release status and prepare a final operations handover."
            ),
        },
        task_text="Validate the release and prepare the final operations handover.",
    )
    assert len(routes["work_units"]) == MAX_TASK_PLAN_WORK_UNITS
    final_route = routes["work_units"][-1]
    assert final_route["work_unit_id"] == "work-08"
    assert final_route["recommended_tools"][0]["tool_name"] == "mcp_release_validation"
    assert final_route["recommended_tools"][0]["connected_operation"] is True

    checkpoint = build_work_unit_progress(record)
    assert checkpoint["unit_count"] == MAX_TASK_PLAN_WORK_UNITS
    assert checkpoint["units"][-1]["work_unit_id"] == "work-08"
    breakdown = render_execution_work_breakdown(record, allow_auto_spawn=False)
    assert "work-08 (sequence 8" in breakdown
    assert objectives[-1] in breakdown

    nine_step_plan = plan.replace(
        "8. Validate the complete release and prepare the final handover.",
        "8. Validate the complete release and prepare the final handover.\n"
        "9. Publish the release without the required authorization.",
    )
    assert not _task_plan_has_required_sections(nine_step_plan)


def test_plan_rejects_duplicate_strategy_steps_even_when_numbered_sequentially():
    plan = build_fallback_task_plan("Build and verify the requested feature.")
    duplicated = plan.replace(
        "2. Map dependencies and identify the facts, files, services, and permissions required for each deliverable.",
        "2. DECOMPOSE the assigned task into concrete deliverables and observable acceptance checks!",
    )

    assert duplicated != plan
    assert not _task_plan_has_required_sections(duplicated)



def test_acceptance_criteria_extraction_preserves_discrete_markdown_bullets():
    from app.agent_planning import extract_acceptance_criteria

    plan = """Goal: Complete the requested implementation.
Acceptance criteria:
- Create the requested artifact in the specified format.
- Verify each material outcome using recorded evidence.
- Report all remaining blockers.
Known constraints and context: Do not invent external results.
Unknowns and prerequisites: Confirm available tools and permissions.
Ordered strategy:
1. Inspect the task and required outcome.
2. Implement the requested deliverable.
3. Verify the deliverable against the explicit criteria.
Risks, permissions and approval gates: External writes require authorization.
Verification and completion criteria: Confirm every required criterion is addressed.
"""
    assert extract_acceptance_criteria(plan) == [
        "Create the requested artifact in the specified format.",
        "Verify each material outcome using recorded evidence.",
        "Report all remaining blockers.",
    ]


def test_acceptance_criteria_extraction_supports_legacy_inline_fallback_plans():
    from app.agent_planning import extract_acceptance_criteria, build_fallback_task_plan

    criteria = extract_acceptance_criteria(
        build_fallback_task_plan("Build a tested agent feature and document it.")
    )
    assert len(criteria) == 2
    assert "requested format" in criteria[0]
    assert "evidence gaps" in criteria[1]


def test_acceptance_criteria_extraction_preserves_long_criteria_without_truncation():
    from app.agent_planning import extract_acceptance_criteria

    long_criterion = "Verify every required item and supporting evidence. " + ("Preserve detail. " * 40)
    plan = "Acceptance criteria:\n- " + long_criterion + "\n"
    assert extract_acceptance_criteria(plan) == [long_criterion.strip()]



def test_kernel_verification_requires_exact_evidence_backed_coverage():
    from app.agent_planning import (
        build_fallback_task_plan,
        enforce_verification_coverage,
        extract_acceptance_criteria,
    )

    plan = build_fallback_task_plan("Create a tested deliverable and report blockers.")
    criteria = extract_acceptance_criteria(plan)
    valid = enforce_verification_coverage(plan, {
        "verified": True,
        "decision": "VERIFIED",
        "summary": "All criteria passed.",
        "checks": [
            {
                "criterion": criterion,
                "status": "VERIFIED",
                "evidence": "A recorded test or inspected deliverable supports this check.",
            }
            for criterion in criteria
        ],
        "blockers": [],
    })
    assert valid["verified"] is True
    assert [item["criterion"] for item in valid["checks"][:len(criteria)]] == criteria

    permissive = enforce_verification_coverage(plan, {
        "verified": True,
        "decision": "VERIFIED",
        "summary": "Everything looks complete.",
        "checks": [{
            "criterion": "The deliverable is complete.",
            "status": "VERIFIED",
            "evidence": "The candidate answer claims success.",
        }],
        "blockers": [],
    })
    assert permissive["verified"] is False
    assert permissive["decision"] == "INCOMPLETE"
    assert all(
        any(
            check["criterion"] == criterion
            and check["status"] == "NOT_VERIFIED"
            for check in permissive["checks"]
        )
        for criterion in criteria
    )
    assert any("omitted required acceptance criterion" in item for item in permissive["blockers"])

    evidence_free = enforce_verification_coverage(plan, {
        "verified": True,
        "decision": "VERIFIED",
        "summary": "Checks passed.",
        "checks": [
            {"criterion": criterion, "status": "VERIFIED", "evidence": ""}
            for criterion in criteria
        ],
        "blockers": [],
    })
    assert evidence_free["verified"] is False


def test_kernel_verification_collapses_conflicting_duplicate_criterion_checks():
    from app.agent_planning import enforce_verification_coverage, extract_acceptance_criteria

    plan = """Goal: Create a video and report its status.
Acceptance criteria:
- Produce the requested MP4 video.
- Report unsupported items and evidence gaps truthfully.
Known constraints and context: Do not claim an asset exists without evidence.
Unknowns and prerequisites: Use the configured provider only when available.
Ordered strategy:
1. Confirm the user asked for a video.
2. Generate the MP4 through the configured provider.
3. Inspect the saved asset and report the result.
Risks, permissions and approval gates: Do not bypass provider permissions.
Verification and completion criteria: Inspect the MP4 asset and report blockers.
"""
    criteria = extract_acceptance_criteria(plan)
    assert len(criteria) == 2

    result = enforce_verification_coverage(plan, {
        "verified": False,
        "decision": "INCOMPLETE",
        "summary": "The verifier returned contradictory duplicate rows.",
        "checks": [
            {
                "criterion": criteria[0],
                "status": "NOT_VERIFIED",
                "evidence": "No MP4 asset was found.",
            },
            {
                "criterion": criteria[1],
                "status": "NOT_VERIFIED",
                "evidence": "The evidence-gap statement was not confirmed.",
            },
            {
                "criterion": criteria[0],
                "status": "VERIFIED",
                "evidence": "A saved MP4 asset was reported.",
            },
        ],
        "blockers": [
            "Verifier omitted required acceptance criterion: " + criteria[0],
            "Verifier omitted required acceptance criterion: " + criteria[1],
        ],
    })

    assert result["verified"] is False
    assert [item["criterion"] for item in result["checks"]] == criteria
    assert result["checks"][0]["status"] == "NOT_VERIFIED"
    assert "Conflicting verification statuses" in result["checks"][0]["evidence"]
    assert result["checks"][1]["status"] == "NOT_VERIFIED"
    assert not any(
        blocker.startswith("Verifier omitted required acceptance criterion:")
        for blocker in result["blockers"]
    )


def test_kernel_verification_matches_numbered_variants_without_duplicate_rows():
    from app.agent_planning import enforce_verification_coverage

    plan = """Goal: Create and validate the requested deliverable.
Acceptance criteria:
- Produce every explicit deliverable in the requested format and satisfy every stated constraint.
- Report unsupported items and evidence gaps truthfully.
Known constraints and context: Do not claim artifacts exist without evidence.
Unknowns and prerequisites: Use only configured capabilities and valid permissions.
Ordered strategy:
1. Inspect the task and available services.
2. Execute the requested operation through an authorized capability.
3. Verify the resulting artifact and report the evidence.
Risks, permissions and approval gates: Billable actions require task authorization.
Verification and completion criteria: Confirm every acceptance criterion independently.
"""
    result = enforce_verification_coverage(plan, {
        "verified": True,
        "decision": "VERIFIED",
        "summary": "Both requested checks are supported by the execution record.",
        "checks": [
            {
                "criterion": "1. Produce every explicit deliverable in the requested format and satisfy every stated constraint.",
                "status": "VERIFIED",
                "evidence": "The generated MP4 asset is recorded with its media type and storage reference.",
            },
            {
                "criterion": "2. Report unsupported items and evidence gaps truthfully.",
                "status": "VERIFIED",
                "evidence": "The execution report identifies the provider and authorization boundaries.",
            },
        ],
        "blockers": [
            "Verifier omitted required acceptance criterion: Produce every explicit deliverable in the requested format and satisfy every stated constraint."
        ],
    })

    assert result["verified"] is True
    assert len(result["checks"]) == 2
    assert [item["status"] for item in result["checks"]] == ["VERIFIED", "VERIFIED"]
    assert result["blockers"] == []



def test_valid_plan_becomes_a_versioned_structured_execution_artifact():
    from app.agent_planning import build_task_plan_record

    plan = """Goal: Build and ship a durable agent capability.
Acceptance criteria:
- Persist the agent's pre-action plan on its execution record.
- Return the plan in run history for audit and review.
Known constraints and context: Preserve agent-private memory and tool boundaries.
Unknowns and prerequisites: Confirm the run API includes execution steps.
Ordered strategy:
1. Inspect the execution model and existing trace API.
2. Implement the structured plan artifact and migration.
3. Expose plan details in the run interface.
Risks, permissions and approval gates: Avoid exposing private configuration or credentials.
Verification and completion criteria: Confirm the plan is persisted and returned after completion.
"""
    record = build_task_plan_record(plan, source="model")

    assert record is not None
    assert record["version"] == 3
    assert record["evaluation_source"] == "kernel_derived"
    assert "Feasibility: provisional" in record["evaluation_and_decision_rationale"]
    assert record["source"] == "model"
    assert record["phase"] == "pre_action"
    assert record["analysis_completed_before_actions"] is True
    assert record["goal"] == "Build and ship a durable agent capability."
    assert record["acceptance_criteria"] == [
        "Persist the agent's pre-action plan on its execution record.",
        "Return the plan in run history for audit and review.",
    ]
    assert len(record["ordered_strategy"]) == 3
    assert record["risks_permissions_and_approval_gates"].startswith("Avoid exposing")
    assert record["raw"] == plan.strip()


def test_invalid_plan_is_not_promoted_to_a_durable_execution_artifact():
    from app.agent_planning import build_task_plan_record

    assert build_task_plan_record("Goal: do it.") is None



def test_model_plan_preserves_every_goal_capability_in_live_work_unit_routing():
    from app.agent_planning import build_task_plan_record

    plan = """Goal: Build a website and multiplayer game, create a launch video, and evaluate the investment case.
Acceptance criteria:
- Deliver the requested website and playable game concept.
- Produce the launch video asset.
- Include an evidence-based investment assessment.
Known constraints and context: Use only capabilities available to this agent at run time.
Unknowns and prerequisites: Confirm tool schemas, required source material, and service permissions.
Ordered strategy:
1. Inspect the request and confirm the required outputs.
2. Execute the requested deliverables in the appropriate sequence.
3. Verify each output against its acceptance criteria.
Risks, permissions and approval gates: Connected write operations remain subject to task intent and owner permissions.
Verification and completion criteria: Confirm the software, game, media, and investment outputs independently.
"""

    record = build_task_plan_record(plan, source="model")

    assert record is not None
    coverage = record["capability_coverage"]
    assert {"engineering", "games", "creation", "finance"} <= set(
        coverage["required_domains"]
    )
    assert coverage["uncovered_domains"] == []
    assert set(coverage["required_domains"]) <= set(coverage["covered_domains"])
    assert set(coverage["supplemented_domains"]) == set(coverage["required_domains"])
    execution_unit = next(
        unit for unit in record["work_units"]
        if unit["unit_id"] == coverage["supplemented_work_unit_id"]
    )
    assert set(coverage["required_domains"]) <= set(execution_unit["capability_domains"])
    assert coverage["routing_only"] is True
    assert "do not restrict agent scope" in coverage["policy"]


def test_kernel_supplements_missing_domains_to_the_last_actionable_preparation_step():
    from app.agent_planning import build_task_plan_record

    plan = """Goal: Build a multiplayer game, deliver a launch video, and evaluate the investment case.
Acceptance criteria:
- The game prototype is playable.
- A launch video asset is delivered.
- The investment case is supported by an evidence-based assessment.
Known constraints and context: Use only capabilities actually exposed to the agent.
Unknowns and prerequisites: Confirm source material and connected-service permissions.
Ordered strategy:
1. Build the multiplayer game prototype.
2. Prepare the final delivery package.
3. Verify the acceptance criteria and evidence.
Risks, permissions and approval gates: External writes require explicit task intent and approval.
Verification and completion criteria: Verify the game, video asset, and investment assessment.
"""

    record = build_task_plan_record(plan)
    assert record is not None
    coverage = record["capability_coverage"]
    assert coverage["supplemented_work_unit_id"] == "work-02"
    units = {item["unit_id"]: item for item in record["work_units"]}
    assert {"creation", "finance"} <= set(units["work-02"]["capability_domains"])
    assert "creation" not in units["work-01"]["capability_domains"]
    assert "finance" not in units["work-01"]["capability_domains"]


def test_execution_plan_builds_capability_tagged_work_units_and_delegation_guidance():
    from app.agent_planning import (
        build_task_plan_record,
        render_execution_work_breakdown,
    )

    plan = """Goal: Build a secure education product and validate its market fit.
Acceptance criteria:
- Deliver a working API and a deployment plan.
- Provide evidence for the market assessment and launch recommendations.
Known constraints and context: Use existing authorized services and preserve agent-private data.
Unknowns and prerequisites: Confirm available cloud services, data access, and required approvals.
Ordered strategy:
1. Research the education market and compare provider options.
2. Build a secure cloud API for course delivery.
3. Validate product analytics and write the launch playbook.
Risks, permissions and approval gates: Do not infer credentials, permission, or customer consent.
Verification and completion criteria: Verify the API, evidence, and final launch deliverables independently.
"""

    record = build_task_plan_record(plan, source="model")

    assert record is not None
    assert len(record["work_units"]) == 3
    assert [unit["sequence"] for unit in record["work_units"]] == [1, 2, 3]
    assert record["work_units"][0]["capability_domains"]
    assert "research" in record["work_units"][0]["capability_domains"]
    assert "engineering" in record["work_units"][1]["capability_domains"]
    assert "security" in record["work_units"][1]["capability_domains"]
    assert "data" in record["work_units"][2]["capability_domains"]
    assert "education" in record["required_capability_domains"]

    enabled = render_execution_work_breakdown(record, allow_auto_spawn=True)
    assert "Pre-action evaluation (provisional" in enabled
    assert "create a focused child" in enabled
    assert "relevant subset of acceptance criteria" in enabled
    assert "real handoff or prerequisite" in enabled

    disabled = render_execution_work_breakdown(record, allow_auto_spawn=False)
    assert "Automatic child-agent creation is disabled" in disabled
    assert "without attempting to spawn children" in disabled



def test_exact_work_unit_lookup_supports_traceable_delegation():
    from app.agent_planning import build_task_plan_record, find_execution_work_unit

    plan = """Goal: Research and build a small training platform.
Acceptance criteria:
- Document the market and its target users.
- Deliver a working platform prototype.
Known constraints and context: Use available tools only.
Unknowns and prerequisites: Confirm data sources and service access.
Ordered strategy:
1. Research the education market and user needs.
2. Build and test the training platform prototype.
Risks, permissions and approval gates: Do not assume credentials or permission.
Verification and completion criteria: Verify the research and prototype independently.
"""
    record = build_task_plan_record(plan)

    unit = find_execution_work_unit(record, "work-02")
    assert unit is not None
    assert unit["unit_id"] == "work-02"
    assert unit["objective"] == "Build and test the training platform prototype."
    assert "engineering" in unit["capability_domains"]
    assert find_execution_work_unit(record, "work-99") is None
    assert find_execution_work_unit(None, "work-01") is None



def test_planner_evaluation_is_preserved_as_a_separate_structured_stage():
    from app.agent_planning import build_fallback_task_plan, build_task_plan_record

    plan = build_fallback_task_plan("Assess and implement a new integration.")
    plan = plan.replace(
        "Evaluation and decision rationale: Preliminary evaluation only; feasibility remains conditional on confirming prerequisites and runtime capability availability. Estimate expected benefit and effort against the acceptance criteria, compare material alternatives and trade-offs, and revise the approach when evidence changes the risk or feasibility assessment.",
        "Evaluation and decision rationale: The integration is feasible using the confirmed API, offers measurable workflow-time savings, and has lower maintenance effort than a custom connector. Proceed with the existing API after validating its write permissions.",
    )
    record = build_task_plan_record(plan, source="model")

    assert record is not None
    assert record["evaluation_source"] == "planner"
    assert "measurable workflow-time savings" in record["evaluation_and_decision_rationale"]

    kernel_record = build_task_plan_record(
        build_fallback_task_plan("Prepare a verified project plan."),
        source="kernel_fallback",
    )
    assert kernel_record is not None
    assert kernel_record["evaluation_source"] == "kernel_fallback"




def test_execution_capability_routes_map_each_work_unit_to_live_agent_tools():
    from app.agent_planning import build_execution_capability_routes, build_task_plan_record

    plan = """Goal: Deliver a product launch package.
Acceptance criteria:
- Research the relevant SaaS documentation.
- Build an application with working API interfaces.
- Create visual launch assets.
Evaluation and decision rationale: Use the existing product workflow where it provides the requested outputs; validate each capability before execution.
Known constraints and context: Use only tools exposed to this agent at runtime.
Unknowns and prerequisites: Confirm the connected services and their current permissions.
Ordered strategy:
1. Research SaaS documentation.
2. Build the application software and validate API interfaces.
3. Create image brand assets for the launch campaign.
Risks, permissions and approval gates: Connected writes remain subject to task intent and owner approval.
Verification and completion criteria: Verify the research sources, application files, and generated image assets.
"""
    record = build_task_plan_record(plan)
    assert record is not None

    groups = {
        "Research, public browsing and service discovery": {"browser_open_public_page"},
        "Software, code and digital-product engineering": {"create_or_update_workspace_product"},
        "Image, animation and video creation": {"generate_workspace_image"},
        "Communications and connected workspace applications": {"send_workspace_email"},
    }
    hints = {
        "research": ["Research, public browsing and service discovery"],
        "engineering": ["Software, code and digital-product engineering"],
        "creation": ["Image, animation and video creation"],
        "product": ["Software, code and digital-product engineering"],
        "marketing": [
            "Image, animation and video creation",
            "Communications and connected workspace applications",
        ],
    }
    routes = build_execution_capability_routes(
        record,
        {
            "browser_open_public_page",
            "create_or_update_workspace_product",
            "generate_workspace_image",
            "send_workspace_email",
            "format_report",
        },
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )

    by_id = {item["work_unit_id"]: item for item in routes["work_units"]}
    assert by_id["work-01"]["status"] == "mapped"
    assert "browser_open_public_page" in by_id["work-01"]["mapped_tool_groups"][0]["tool_names"]
    assert by_id["work-02"]["status"] == "mapped"
    assert by_id["work-03"]["status"] == "mapped"
    assert "product" in by_id["work-03"]["mapped_domains"]
    assert "generate_workspace_image" in {
        name
        for group in by_id["work-03"]["mapped_tool_groups"]
        for name in group["tool_names"]
    }
    assert routes["other_available_tool_names"] == ["format_report"]
    assert "permission filtering" in routes["inventory_scope"]


def test_execution_capability_routes_identify_partial_and_missing_capabilities():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [
            {
                "unit_id": "work-01",
                "sequence": 1,
                "objective": "Model investment risk and returns.",
                "capability_domains": ["finance", "marketing"],
            }
        ]
    }
    groups = {
        "Research, public browsing and service discovery": {"browser_open_public_page"},
        "Financial research and scenario modelling": {"analyze_investment_case"},
        "Business development, sales and lawful monetization": {"analyze_business_unit_economics"},
        "Image, animation and video creation": {"generate_workspace_image"},
        "Communications and connected workspace applications": {"send_workspace_email"},
    }
    hints = {
        "finance": [
            "Financial research and scenario modelling",
            "Business development, sales and lawful monetization",
        ],
        "marketing": [
            "Business development, sales and lawful monetization",
            "Image, animation and video creation",
            "Communications and connected workspace applications",
        ],
    }

    unmapped = build_execution_capability_routes(
        plan,
        {"browser_open_public_page"},
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )["work_units"][0]
    assert unmapped["status"] == "capability_gap"
    assert unmapped["missing_domains"] == ["finance", "marketing"]
    assert "Discover or connect" in unmapped["next_action"]
    assert unmapped["capability_discovery_tools"] == []

    discovery = build_execution_capability_routes(
        plan,
        {
            "browser_open_public_page",
            "discover_mcp_servers",
            "connect_mcp_server",
            "discover_public_apis",
            "connect_public_api",
        },
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )["work_units"][0]
    assert [item["tool_name"] for item in discovery["capability_discovery_tools"]] == [
        "discover_mcp_servers", "discover_public_apis",
    ]
    assert all(item["connection_requires_candidate"] for item in discovery["capability_discovery_tools"])
    assert discovery["tool_selection_status"] == "discovery_available"
    assert "connect_mcp_server" not in {
        item["tool_name"] for item in discovery["capability_discovery_tools"]
    }

    connected = build_execution_capability_routes(
        plan,
        {"browser_open_public_page", "mcp_123_analyze_financial_model"},
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
        connected_tool_names={"mcp_123_analyze_financial_model"},
    )["work_units"][0]
    assert connected["status"] == "inspect_connected_operations"
    assert "Inspect connected operation schemas" in connected["next_action"]

    partial = build_execution_capability_routes(
        plan,
        {"browser_open_public_page", "analyze_investment_case"},
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )["work_units"][0]
    assert partial["status"] == "partially_mapped"
    assert partial["mapped_domains"] == ["finance"]
    assert partial["missing_domains"] == ["marketing"]


def test_execution_capability_routes_report_whole_task_cross_domain_coverage():
    from app.agent_planning import build_execution_capability_routes

    archive_task = (
        "Transcribe rare handwritten music notation into a searchable digital score "
        "with source references."
    )
    archive_tool = "mcp_music_archive_transcription"
    plan = {
        "work_units": [
            {
                "unit_id": "research-build",
                "sequence": 1,
                "objective": "Research competitor documentation and build a software prototype.",
                "capability_domains": ["research", "engineering"],
            },
            {
                "unit_id": "finance-support",
                "sequence": 2,
                "objective": "Analyze financial statements and map customer support operations.",
                "capability_domains": ["finance", "customer_support"],
            },
            {
                "unit_id": "archive-transcription",
                "sequence": 3,
                "objective": "Execute the requested archive transcription and verify the digital score.",
                "capability_domains": [],
            },
        ]
    }
    groups = {
        "Research, public browsing and service discovery": {"browser_open_public_page"},
        "Software, code and digital-product engineering": {"create_or_update_workspace_product"},
        "Financial research and scenario modelling": {"analyze_investment_case"},
    }
    hints = {
        "research": ["Research, public browsing and service discovery"],
        "engineering": ["Software, code and digital-product engineering"],
        "finance": ["Financial research and scenario modelling"],
    }
    available = {
        "browser_open_public_page",
        "create_or_update_workspace_product",
        "analyze_investment_case",
        "discover_mcp_servers",
        "discover_public_apis",
        archive_tool,
    }
    routes = build_execution_capability_routes(
        plan,
        available,
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
        connected_tool_names={archive_tool},
        available_tool_descriptions={
            archive_tool: (
                "Transcribe handwritten music notation and historical scores "
                "into searchable digital music with source references."
            )
        },
        task_text=archive_task,
    )

    coverage = routes["coverage_summary"]
    assert coverage["status"] == "partial"
    assert coverage["work_unit_count"] == 3
    assert coverage["mapped_work_unit_count"] == 1
    assert coverage["partially_mapped_work_unit_count"] == 1
    assert coverage["unclassified_work_unit_count"] == 1
    assert coverage["unclassified_work_unit_ids"] == ["archive-transcription"]
    assert coverage["unclassified_units_with_candidates"] == 1
    assert coverage["required_domains"] == [
        "research", "engineering", "finance", "customer_support"
    ]
    assert coverage["mapped_domains"] == ["research", "engineering", "finance"]
    assert coverage["missing_domains"] == ["customer_support"]
    assert coverage["domain_coverage_percent"] == 75
    assert archive_tool in coverage["recommended_tool_names"]
    assert "does not prove" in coverage["evidence_boundary"]

    by_id = {unit["work_unit_id"]: unit for unit in routes["work_units"]}
    assert by_id["research-build"]["status"] == "mapped"
    assert by_id["finance-support"]["status"] == "inspect_connected_operations"
    assert by_id["archive-transcription"]["recommended_tools"][0]["tool_name"] == archive_tool
    assert {
        item["tool_name"]
        for unit in routes["work_units"]
        for item in unit["capability_discovery_tools"]
    } == {"discover_mcp_servers", "discover_public_apis"}
    assert all(
        item["tool_name"] in available
        for unit in routes["work_units"]
        for item in unit["recommended_tools"]
    )


def test_execution_capability_routes_do_not_mutate_the_saved_execution_plan():
    from app.agent_planning import build_execution_capability_routes

    plan = {"work_units": [{"unit_id": "work-01", "capability_domains": ["research"]}]}
    routes = build_execution_capability_routes(
        plan,
        set(),
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
    )

    assert "capability_routing" not in plan
    assert routes["work_units"][0]["status"] == "capability_gap"



def test_execution_capability_routes_cover_games_plugins_investments_and_email():
    from app.agent_planning import build_execution_capability_routes, build_task_plan_record

    plan = """Goal: Build and launch a connected multiplayer game.
Acceptance criteria:
- The game prototype has playable levels.
- Required plugin operations are connected and inspected.
- Investment analysis compares portfolio scenarios.
- Launch email content is prepared for authorized recipients.
Evaluation and decision rationale: Reuse exposed tools before discovering new services and keep external actions permission-scoped.
Known constraints and context: Only runtime-exposed tool schemas may be selected.
Unknowns and prerequisites: Confirm connector availability and task authorization before external writes.
Ordered strategy:
1. Build the multiplayer game prototype and implement game levels.
2. Connect the required MCP plugin and inspect OpenAPI integration operations.
3. Evaluate stock portfolio scenarios and venture capital valuation assumptions.
4. Prepare the launch email newsletter for the specified recipients.
Risks, permissions and approval gates: Sending email and external connector writes require task intent and all applicable approvals.
Verification and completion criteria: Verify game files, connector schemas, scenario calculations, and the prepared email.
"""
    record = build_task_plan_record(plan)
    assert record is not None

    software = "Software, code and digital-product engineering"
    source_control = "Source control and GitHub delivery"
    media = "Image, animation and video creation"
    discovery = "Research, public browsing and service discovery"
    finance = "Financial research and scenario modelling"
    communications = "Communications and connected workspace applications"
    repository = "Repositories, shared knowledge and generated assets"
    groups = {
        software: {"create_or_update_workspace_product"},
        source_control: {"github_repository_operation"},
        media: {"generate_workspace_image"},
        discovery: {"discover_mcp_servers", "connect_mcp_server", "discover_public_apis", "connect_public_api"},
        finance: {"analyze_investment_case", "compare_investment_scenarios"},
        communications: {"send_workspace_email"},
        repository: {"search_workflow_memory"},
    }
    hints = {
        "analysis": [finance],
        "engineering": [software, source_control],
        "operations": [software],
        "games": [software, source_control, media],
        "integrations": [discovery, software, source_control],
        "finance": [finance],
        "communications": [communications, repository],
    }
    available = {
        "create_or_update_workspace_product",
        "github_repository_operation",
        "discover_mcp_servers",
        "connect_mcp_server",
        "discover_public_apis",
        "connect_public_api",
        "analyze_investment_case",
        "compare_investment_scenarios",
        "send_workspace_email",
    }
    routes = build_execution_capability_routes(
        record,
        available,
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )
    by_id = {item["work_unit_id"]: item for item in routes["work_units"]}

    assert "games" in by_id["work-01"]["mapped_domains"]
    assert by_id["work-01"]["status"] == "mapped"
    assert "integrations" in by_id["work-02"]["mapped_domains"]
    assert by_id["work-02"]["status"] == "mapped"
    assert "finance" in by_id["work-03"]["mapped_domains"]
    assert by_id["work-03"]["status"] == "mapped"
    assert "communications" in by_id["work-04"]["mapped_domains"]
    assert by_id["work-04"]["status"] == "mapped"



def test_execution_plan_derives_parallel_waves_only_from_complete_dependencies():
    from app.agent_planning import build_task_plan_record, render_execution_work_breakdown

    plan = """Goal: Launch a software service with research, design, implementation, and release.
Acceptance criteria:
- Research and design can progress independently.
- Implementation integrates both research and design outputs.
- Release occurs after implementation is verified.
Known constraints and context: Work only with available tools and confirmed evidence.
Unknowns and prerequisites: Confirm environment and release permissions before publishing.
Ordered strategy:
1. Research target users and technical requirements.
2. Create the service design and interface specification.
3. Build the service using the research and design outputs.
4. Verify and prepare the release package.
Work-unit dependencies:
1: none
2: none
3: 1, 2
4: 3
Risks, permissions and approval gates: External release actions require explicit task authorization.
Verification and completion criteria: Verify research evidence, design artifacts, integrated implementation, and release checks.
"""
    record = build_task_plan_record(plan)
    assert record is not None
    graph = record["work_execution_graph"]
    assert graph["dependency_status"] == "declared"
    assert graph["parallelism_policy"] == "declared_dependencies_only"
    assert graph["parallel_waves"] == [
        ["work-01", "work-02"],
        ["work-03"],
        ["work-04"],
    ]
    assert record["work_units"][0]["depends_on"] == []
    assert record["work_units"][2]["depends_on"] == ["work-01", "work-02"]
    assert record["work_units"][2]["parallel_wave"] == 2

    breakdown = render_execution_work_breakdown(record, allow_auto_spawn=True)
    assert "Parallel-ready wave 1: work-01, work-02" in breakdown
    assert "Never start a later wave before its prerequisites" in breakdown
    assert "depends on: work-01, work-02" in breakdown


def test_incomplete_or_forward_dependency_declarations_fail_closed_to_sequential():
    from app.agent_planning import build_task_plan_record

    base = """Goal: Produce and verify a small software deliverable.
Acceptance criteria:
- Deliver the implementation and verification evidence.
Known constraints and context: Use only available tools.
Unknowns and prerequisites: Confirm required inputs.
Ordered strategy:
1. Research the required implementation.
2. Build the implementation.
3. Verify the implementation.
{dependency_section}
Risks, permissions and approval gates: Do not bypass tool permissions.
Verification and completion criteria: Confirm the implementation and checks.
"""
    incomplete = build_task_plan_record(base.format(
        dependency_section="Work-unit dependencies:\n1: none\n2: 1"
    ))
    assert incomplete is not None
    assert incomplete["work_execution_graph"]["dependency_status"] == "unspecified"
    assert [unit["depends_on"] for unit in incomplete["work_units"]] == [
        [], ["work-01"], ["work-02"],
    ]
    assert [unit["parallel_wave"] for unit in incomplete["work_units"]] == [1, 2, 3]
    assert incomplete["work_execution_graph"]["parallel_waves"] == [
        ["work-01"], ["work-02"], ["work-03"],
    ]

    forward = build_task_plan_record(base.format(
        dependency_section="Work-unit dependencies:\n1: 2\n2: none\n3: 2"
    ))
    assert forward is not None
    assert forward["work_execution_graph"]["dependency_status"] == "unspecified"
    assert [unit["depends_on"] for unit in forward["work_units"]] == [
        [], ["work-01"], ["work-02"],
    ]


def test_capability_routes_preserve_work_unit_dependency_metadata():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-02",
            "sequence": 2,
            "objective": "Build the application.",
            "capability_domains": ["engineering"],
            "input_artifacts": "Verified feature requirements",
            "output_deliverables": "Runnable application source",
            "acceptance_checks": "Source files pass the application build.",
            "depends_on": ["work-01"],
            "parallel_wave": 2,
        }]
    }
    routes = build_execution_capability_routes(
        plan,
        {"create_or_update_workspace_product"},
        capability_group_catalog={
            "Software, code and digital-product engineering": {
                "create_or_update_workspace_product",
            }
        },
        capability_domain_tool_group_hints={
            "engineering": ["Software, code and digital-product engineering"],
        },
    )

    unit = routes["work_units"][0]
    assert unit["input_artifacts"] == "Verified feature requirements"
    assert unit["output_deliverables"] == "Runnable application source"
    assert unit["acceptance_checks"] == "Source files pass the application build."
    assert unit["depends_on"] == ["work-01"]
    assert unit["parallel_wave"] == 2





def test_execution_acceptance_criteria_include_valid_work_unit_contracts_only():
    from app.agent_planning import (
        extract_acceptance_criteria,
        extract_execution_acceptance_criteria,
    )

    plan = """Goal: Deliver a decision-ready brief and runnable service.
Acceptance criteria:
- The final brief addresses the requested decision.
- The service artifact is saved and its behavior is validated.
Known constraints and context: Use the supplied brief and only available capabilities.
Unknowns and prerequisites: Confirm source evidence and execution environment.
Ordered strategy:
1. Research customer needs and verify current evidence.
2. Build the service from the accepted requirements.
Work-unit dependencies:
1: none
2: work-01
Work-unit contracts:
1: inputs=Owner brief and public sources | outputs=Research brief | checks=At least three dated sources; distinguish facts from assumptions
2: inputs=work-01 research brief | outputs=Runnable service artifact | checks=Required source files are present and the behavior test passes
Risks, permissions and approval gates: External publication and spending require authorization.
Verification and completion criteria: Independently verify the final brief and service behavior.
"""

    criteria = extract_execution_acceptance_criteria(plan)
    assert criteria[:2] == extract_acceptance_criteria(plan)
    assert "work-01: At least three dated sources; distinguish facts from assumptions" in criteria
    assert (
        "work-02: Required source files are present and the behavior test passes"
        in criteria
    )

    incomplete_contracts = plan.replace(
        "2: inputs=work-01 research brief | outputs=Runnable service artifact | checks=Required source files are present and the behavior test passes\n",
        "",
    )
    assert extract_execution_acceptance_criteria(incomplete_contracts) == (
        extract_acceptance_criteria(incomplete_contracts)
    )


def test_kernel_verification_gates_each_work_unit_and_records_only_evidence_status():
    from app.agent_planning import (
        build_task_plan_record,
        build_work_unit_progress,
        enforce_verification_coverage,
        extract_execution_acceptance_criteria,
        finalize_work_unit_progress,
        record_work_unit_tool_result,
        render_work_unit_progress,
    )

    plan = """Goal: Deliver a decision-ready brief and runnable service.
Acceptance criteria:
- The final brief addresses the requested decision.
- The service artifact is saved and its behavior is validated.
Known constraints and context: Use the supplied brief and only available capabilities.
Unknowns and prerequisites: Confirm source evidence and execution environment.
Ordered strategy:
1. Research customer needs and verify current evidence.
2. Build the service from the accepted requirements.
Work-unit dependencies:
1: none
2: work-01
Work-unit contracts:
1: inputs=Owner brief and public sources | outputs=Research brief | checks=At least three dated sources; distinguish facts from assumptions
2: inputs=work-01 research brief | outputs=Runnable service artifact | checks=Required source files are present and the behavior test passes
Risks, permissions and approval gates: External publication and spending require authorization.
Verification and completion criteria: Independently verify the final brief and service behavior.
"""

    criteria = extract_execution_acceptance_criteria(plan)
    second_unit_criterion = (
        "work-02: Required source files are present and the behavior test passes"
    )
    partial_payload = {
        "verified": True,
        "decision": "VERIFIED",
        "summary": "The global checks and first stage passed, but the second stage has no check.",
        "checks": [
            {"criterion": item, "status": "VERIFIED", "evidence": "Evidence confirms this criterion."}
            for item in criteria if item != second_unit_criterion
        ],
        "blockers": [],
    }
    partial = enforce_verification_coverage(plan, partial_payload)
    assert partial["verified"] is False
    assert any(
        check["criterion"] == second_unit_criterion
        and check["status"] == "NOT_VERIFIED"
        for check in partial["checks"]
    )

    complete_payload = {
        "verified": True,
        "decision": "VERIFIED",
        "summary": "Every task-wide and stage-specific acceptance check has evidence.",
        "checks": [
            {"criterion": item, "status": "VERIFIED", "evidence": "PRIVATE_EVIDENCE_VALUE"}
            for item in criteria
        ],
        "blockers": [],
    }
    complete = enforce_verification_coverage(plan, complete_payload)
    assert complete["verified"] is True

    execution_plan = build_task_plan_record(plan)
    assert execution_plan is not None
    execution_plan["capability_routing"] = {"work_units": [{
        "work_unit_id": "work-01",
        "recommended_tools": [{"tool_name": "build_research_brief", "rank": 1}],
    }]}
    progress = build_work_unit_progress(execution_plan)
    progress["units"][1]["status"] = "delegated"
    finalized = finalize_work_unit_progress(
        progress,
        verification_status="verified",
        execution_plan=execution_plan,
        verification=complete,
    )
    by_id = {item["work_unit_id"]: item for item in finalized["units"]}
    assert by_id["work-01"]["status"] == "verified"
    assert by_id["work-02"]["status"] == "delegated"
    assert by_id["work-01"]["acceptance_verification"]["status"] == "verified"
    assert by_id["work-02"]["acceptance_verification"]["status"] == "verified"
    assert "PRIVATE_EVIDENCE_VALUE" not in str(finalized)
    assert "Unit acceptance evidence: verified (1/1 criterion(s) verified)." in (
        render_work_unit_progress(finalized)
    )

    failed_payload = {
        "verified": False,
        "decision": "INCOMPLETE",
        "summary": "The first unit no longer meets its acceptance check.",
        "checks": [
            {
                "criterion": item,
                "status": "NOT_VERIFIED" if item.startswith("work-01:") else "VERIFIED",
                "evidence": "A fresh re-check was performed.",
            }
            for item in criteria
        ],
        "blockers": [],
    }
    failed_verification = enforce_verification_coverage(plan, failed_payload)
    rechecked = finalize_work_unit_progress(
        finalized,
        verification_status="incomplete",
        execution_plan=execution_plan,
        verification=failed_verification,
    )
    rechecked_by_id = {item["work_unit_id"]: item for item in rechecked["units"]}
    assert rechecked_by_id["work-01"]["status"] == "needs_attention"
    assert rechecked_by_id["work-01"]["acceptance_verification"]["status"] == "incomplete"

    changed_plan = dict(execution_plan)
    changed_plan["work_units"] = [
        {
            **unit,
            "objective": (
                "Research a different customer segment and verify its evidence."
                if unit["unit_id"] == "work-01" else unit["objective"]
            ),
            "output_deliverables": (
                "A revised segment evidence brief"
                if unit["unit_id"] == "work-01" else unit["output_deliverables"]
            ),
        }
        for unit in execution_plan["work_units"]
    ]
    resumed_changed_contract = build_work_unit_progress(changed_plan, finalized)
    resumed_by_id = {
        item["work_unit_id"]: item for item in resumed_changed_contract["units"]
    }
    assert resumed_by_id["work-01"]["status"] == "awaiting_verification"
    assert "acceptance_verification" not in resumed_by_id["work-01"]

    revised = record_work_unit_tool_result(
        execution_plan,
        finalized,
        tool_name="build_research_brief",
        tool_call_id="call-revised-stage",
        result={"status": "saved", "private_token": "DO_NOT_RETAIN"},
        failed=False,
    )
    revised_by_id = {item["work_unit_id"]: item for item in revised["units"]}
    assert "acceptance_verification" not in revised_by_id["work-01"]
    assert revised_by_id["work-02"]["acceptance_verification"]["status"] == "verified"
    assert revised["verification_status"] == "pending"
    assert "DO_NOT_RETAIN" not in str(revised)



def test_work_unit_product_check_receipts_are_revision_bound_resumable_and_private():
    from app.agent_planning import (
        build_work_unit_progress,
        record_work_unit_tool_result,
        render_work_unit_progress,
    )

    plan = {
        "work_units": [
            {"unit_id": "work-01", "objective": "Build and verify the service."},
            {"unit_id": "work-02", "objective": "Revise the service artifact."},
        ],
        "capability_routing": {
            "work_units": [
                {"work_unit_id": "work-01", "recommended_tools": [
                    {"tool_name": "run_workspace_product_check", "rank": 1},
                ]},
                {"work_unit_id": "work-02", "recommended_tools": [
                    {"tool_name": "create_or_update_workspace_product", "rank": 1},
                ]},
            ],
        },
    }
    progress = record_work_unit_tool_result(
        plan,
        build_work_unit_progress(plan),
        tool_name="run_workspace_product_check",
        tool_call_id="check-current-revision",
        result={
            "product_id": "private-product-001",
            "action": "node_check",
            "status": "passed",
            "exit_code": 0,
            "artifact_revision_sha256": "a" * 64,
            "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
            "artifact_file_count": 2,
            "stdout": "DO_NOT_RETAIN_STDOUT",
            "stderr": "DO_NOT_RETAIN_STDERR",
            "private_token": "DO_NOT_RETAIN_TOKEN",
        },
        failed=False,
    )
    by_id = {unit["work_unit_id"]: unit for unit in progress["units"]}
    receipt = by_id["work-01"]["product_check_evidence"][0]
    assert receipt["status"] == "passed_for_revision"
    assert receipt["verified_for_revision"] is True
    assert receipt["artifact_revision_sha256"] == "a" * 64
    assert receipt["artifact_file_count"] == 2
    assert "DO_NOT_RETAIN" not in str(progress)
    assert "Product check: passed for revision" in render_work_unit_progress(progress)

    resumed = build_work_unit_progress(plan, progress)
    resumed_receipt = resumed["units"][0]["product_check_evidence"][0]
    assert resumed_receipt == receipt

    no_op_update = record_work_unit_tool_result(
        plan,
        resumed,
        tool_name="create_or_update_workspace_product",
        tool_call_id="same-revision-update",
        result={
            "product_id": "private-product-001",
            "status": "updated",
            "artifact_revision_sha256": "a" * 64,
            "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        },
        failed=False,
    )
    no_op_receipt = no_op_update["units"][0]["product_check_evidence"][0]
    assert no_op_receipt["status"] == "passed_for_revision"
    assert no_op_receipt["verified_for_revision"] is True

    revised_product = record_work_unit_tool_result(
        plan,
        no_op_update,
        tool_name="create_or_update_workspace_product",
        tool_call_id="different-revision-update",
        result={
            "product_id": "private-product-001",
            "status": "updated",
            "artifact_revision_sha256": "b" * 64,
            "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
            "private_token": "DO_NOT_RETAIN_MUTATION_TOKEN",
        },
        failed=False,
    )
    revised_receipt = revised_product["units"][0]["product_check_evidence"][0]
    assert revised_receipt["status"] == "superseded"
    assert revised_receipt["verified_for_revision"] is False
    assert revised_receipt["prior_status"] == "passed_for_revision"
    assert revised_receipt["superseded_by_tool_call_id"] == "different-revision-update"
    assert "superseded this check" in render_work_unit_progress(revised_product)
    assert "DO_NOT_RETAIN" not in str(revised_product)

    resumed_revised = build_work_unit_progress(plan, revised_product)
    assert resumed_revised["units"][0]["product_check_evidence"][0]["status"] == "superseded"


def test_work_unit_product_check_receipts_fail_closed_on_failed_or_inconsistent_results():
    from app.agent_planning import build_work_unit_progress, record_work_unit_tool_result

    plan = {
        "work_units": [{"unit_id": "work-01", "objective": "Run the saved product check."}],
        "capability_routing": {"work_units": [{
            "work_unit_id": "work-01",
            "recommended_tools": [{"tool_name": "run_workspace_product_check", "rank": 1}],
        }]},
    }
    base = {
        "product_id": "private-product-002",
        "action": "node_check",
        "artifact_revision_sha256": "c" * 64,
        "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        "artifact_file_count": 1,
    }

    failed = record_work_unit_tool_result(
        plan,
        build_work_unit_progress(plan),
        tool_name="run_workspace_product_check",
        tool_call_id="failed-check",
        result={**base, "status": "failed", "exit_code": 1},
        failed=True,
    )
    failed_receipt = failed["units"][0]["product_check_evidence"][0]
    assert failed_receipt["status"] == "failed_for_revision"
    assert failed_receipt["verified_for_revision"] is False

    inconsistent = record_work_unit_tool_result(
        plan,
        build_work_unit_progress(plan),
        tool_name="run_workspace_product_check",
        tool_call_id="inconsistent-check",
        result={**base, "action": "arbitrary_action", "status": "passed", "exit_code": 0},
        failed=False,
    )
    inconsistent_receipt = inconsistent["units"][0]["product_check_evidence"][0]
    assert inconsistent_receipt["status"] == "invalid_evidence"
    assert inconsistent_receipt["verified_for_revision"] is False

    unavailable = record_work_unit_tool_result(
        plan,
        build_work_unit_progress(plan),
        tool_name="run_workspace_product_check",
        tool_call_id="unavailable-check",
        result={**base, "status": "unavailable", "exit_code": None},
        failed=False,
    )
    unavailable_receipt = unavailable["units"][0]["product_check_evidence"][0]
    assert unavailable_receipt["status"] == "unverified_for_revision"
    assert unavailable_receipt["verified_for_revision"] is False


def test_work_unit_product_check_is_superseded_only_by_a_real_power_shell_product_change():
    from app.agent_planning import build_work_unit_progress, record_work_unit_tool_result

    plan = {
        "work_units": [
            {"unit_id": "work-01", "objective": "Check the product."},
            {"unit_id": "work-02", "objective": "Edit product files through the isolated shell."},
        ],
        "capability_routing": {"work_units": [
            {"work_unit_id": "work-01", "recommended_tools": [
                {"tool_name": "run_workspace_product_check", "rank": 1},
            ]},
            {"work_unit_id": "work-02", "recommended_tools": [
                {"tool_name": "run_workspace_powershell", "rank": 1},
            ]},
        ]},
    }
    checked = record_work_unit_tool_result(
        plan,
        build_work_unit_progress(plan),
        tool_name="run_workspace_product_check",
        tool_call_id="check-before-powershell",
        result={
            "product_id": "private-product-003",
            "action": "python_tests",
            "status": "passed",
            "exit_code": 0,
            "artifact_revision_sha256": "d" * 64,
            "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
            "artifact_file_count": 1,
        },
        failed=False,
    )
    unchanged = record_work_unit_tool_result(
        plan,
        checked,
        tool_name="run_workspace_powershell",
        tool_call_id="powershell-no-change",
        result={
            "product_id": "private-product-003",
            "status": "passed",
            "workspace_changes": {"added": [], "modified": [], "removed": []},
            "artifact_revision_sha256": "d" * 64,
            "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        },
        failed=False,
    )
    assert unchanged["units"][0]["product_check_evidence"][0]["status"] == "passed_for_revision"

    changed = record_work_unit_tool_result(
        plan,
        unchanged,
        tool_name="run_workspace_powershell",
        tool_call_id="powershell-changed-product",
        result={
            "product_id": "private-product-003",
            "status": "passed",
            "workspace_changes": {"added": [], "modified": ["src/index.js"], "removed": []},
            "artifact_revision_sha256": "e" * 64,
            "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        },
        failed=False,
    )
    changed_receipt = changed["units"][0]["product_check_evidence"][0]
    assert changed_receipt["status"] == "superseded"
    assert changed_receipt["superseded_by_tool"] == "run_workspace_powershell"



def test_work_unit_contracts_capture_inputs_outputs_and_acceptance_checks():
    from app.agent_planning import build_task_plan_record, render_execution_work_breakdown

    plan = """Goal: Produce a decision-ready market entry assessment.
Acceptance criteria:
- Compare at least three viable entry options.
- Include dated evidence and explicit assumptions.
Known constraints and context: Use supplied brief and verified external evidence.
Unknowns and prerequisites: Confirm market size, regulatory constraints and customer demand.
Ordered strategy:
1. Research customer demand and competitor positioning.
2. Build the market-entry comparison and recommendation.
Work-unit dependencies:
1: none
2: 1
Work-unit contracts:
1: inputs=User brief and verified public sources | outputs=Research brief with dated customer and competitor evidence | checks=At least three dated sources; distinguish facts from assumptions
2: inputs=work-01 research brief and owner constraints | outputs=Decision-ready market-entry comparison | checks=Compare at least three options; show assumptions, costs and downside risks
Risks, permissions and approval gates: No external commitments without authorization.
Verification and completion criteria: Verify each output and assess the global acceptance criteria.
"""
    record = build_task_plan_record(plan)
    assert record is not None
    first, second = record["work_units"]

    assert first["input_artifacts"] == "User brief and verified public sources"
    assert first["output_deliverables"] == "Research brief with dated customer and competitor evidence"
    assert first["acceptance_checks"] == "At least three dated sources; distinguish facts from assumptions"
    assert second["input_artifacts"] == "work-01 research brief and owner constraints"
    assert second["output_deliverables"] == "Decision-ready market-entry comparison"
    assert second["acceptance_checks"].startswith("Compare at least three options")

    breakdown = render_execution_work_breakdown(record, allow_auto_spawn=True)
    assert "Inputs: User brief and verified public sources" in breakdown
    assert "Expected outputs: Research brief with dated customer and competitor evidence" in breakdown
    assert "Work-unit acceptance checks: At least three dated sources" in breakdown


def test_incomplete_work_unit_contracts_are_ignored_as_a_set():
    from app.agent_planning import build_task_plan_record

    plan = """Goal: Build and verify a small application.
Acceptance criteria:
- Save source code and verify the relevant build.
Known constraints and context: Use only tools exposed to the current agent.
Unknowns and prerequisites: Check available product and runtime state.
Ordered strategy:
1. Prepare the source files.
2. Build and verify the application.
Work-unit contracts:
1: inputs=user brief | outputs=source files | checks=files saved
Risks, permissions and approval gates: Do not publish without permission.
Verification and completion criteria: Inspect source and build results.
"""
    record = build_task_plan_record(plan)
    assert record is not None
    assert all(
        unit[key] is None
        for unit in record["work_units"]
        for key in ("input_artifacts", "output_deliverables", "acceptance_checks")
    )



def test_upstream_work_unit_input_references_become_scheduler_dependencies():
    from app.agent_planning import build_task_plan_record

    plan = """Goal: Build a market assessment from verified research inputs.
Acceptance criteria:
- Deliver a decision-ready market comparison.
- Cite dated evidence and explicit assumptions.
Known constraints and context: Use the supplied brief and verified sources.
Unknowns and prerequisites: Confirm market size and customer segment definitions.
Ordered strategy:
1. Research customer demand and competitor positioning.
2. Build the market comparison using the research brief.
Work-unit dependencies:
1: none
2: none
Work-unit contracts:
1: inputs=User brief and supplied business context | outputs=Research brief with dated competitor and customer evidence | checks=Three dated sources and explicit facts versus assumptions
2: inputs=work-01 research brief and owner constraints | outputs=Decision-ready market comparison | checks=Compare at least three viable options and quantify material trade-offs
Risks, permissions and approval gates: No external commitments without authorization.
Verification and completion criteria: Verify the research and final comparison.
"""
    record = build_task_plan_record(plan)
    assert record is not None
    assert record["work_execution_graph"]["dependency_status"] == "declared"
    assert record["work_units"][1]["depends_on"] == ["work-01"]
    assert record["work_execution_graph"]["parallel_waves"] == [
        ["work-01"], ["work-02"],
    ]


def test_forward_or_unknown_work_unit_input_reference_invalidates_parallel_contract():
    from app.agent_planning import build_task_plan_record

    plan = """Goal: Build and verify a small application from a planned input.
Acceptance criteria:
- Save the source code and confirm the build succeeds.
- Verify the requested functionality.
Known constraints and context: Use the available runtime tools.
Unknowns and prerequisites: Confirm the build environment.
Ordered strategy:
1. Prepare the source files.
2. Build and verify the application.
Work-unit dependencies:
1: none
2: none
Work-unit contracts:
1: inputs=work-02 future artifact | outputs=Source files | checks=All required files are present
2: inputs=work-01 source files | outputs=Runnable application | checks=The application build passes
Risks, permissions and approval gates: Do not publish without authorization.
Verification and completion criteria: Inspect source and build results.
"""
    record = build_task_plan_record(plan)
    assert record is not None
    assert record["work_execution_graph"]["dependency_status"] == "unspecified"
    assert record["work_units"][0]["input_artifacts"] is None
    assert record["work_units"][1]["input_artifacts"] is None
    assert [unit["depends_on"] for unit in record["work_units"]] == [
        [], ["work-01"],
    ]



def test_execution_capability_routes_rank_concrete_tools_for_each_work_unit():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [
            {
                "unit_id": "work-01",
                "sequence": 1,
                "objective": "Research current competitor documentation and market sources.",
                "capability_domains": ["research"],
            },
            {
                "unit_id": "work-02",
                "sequence": 2,
                "objective": "Build a multiplayer game prototype with playable levels and sprites.",
                "capability_domains": ["engineering", "games"],
            },
            {
                "unit_id": "work-03",
                "sequence": 3,
                "objective": "Compare investment scenarios using NPV and sensitivity analysis.",
                "capability_domains": ["finance", "analysis"],
            },
            {
                "unit_id": "work-04",
                "sequence": 4,
                "objective": "Send the approved product launch newsletter by email to subscribers.",
                "capability_domains": ["communications", "marketing"],
            },
            {
                "unit_id": "work-05",
                "sequence": 5,
                "objective": "Search Linear issues related to the launch backlog.",
                "capability_domains": ["operations"],
            },
        ]
    }
    available = {
        "browser_open_public_page",
        "create_or_update_workspace_product",
        "run_workspace_product_check",
        "generate_workspace_image",
        "analyze_investment_case",
        "analyze_investment_sensitivity",
        "compare_investment_scenarios",
        "send_workspace_email",
        "send_email",
        "google_workspace_operation",
        "mcp_linear_search_issues",
        "format_report",
    }
    groups = {
        "Research, public browsing and service discovery": {"browser_open_public_page"},
        "Software, code and digital-product engineering": {
            "create_or_update_workspace_product",
            "run_workspace_product_check",
        },
        "Financial research and scenario modelling": {
            "analyze_investment_case",
            "analyze_investment_sensitivity",
            "compare_investment_scenarios",
        },
        "Image, animation and video creation": {"generate_workspace_image"},
        "Communications and connected workspace applications": {
            "send_workspace_email",
            "send_email",
            "google_workspace_operation",
        },
    }
    hints = {
        "research": ["Research, public browsing and service discovery"],
        "engineering": ["Software, code and digital-product engineering"],
        "games": [
            "Software, code and digital-product engineering",
            "Image, animation and video creation",
        ],
        "finance": ["Financial research and scenario modelling"],
        "analysis": ["Financial research and scenario modelling"],
        "communications": ["Communications and connected workspace applications"],
        "marketing": ["Communications and connected workspace applications"],
        "operations": ["Software, code and digital-product engineering"],
    }
    descriptions = {
        "mcp_linear_search_issues": "Search Linear issues and project work items.",
        "format_report": "Format and export a generic report.",
    }
    routes = build_execution_capability_routes(
        plan,
        available,
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
        connected_tool_names={"mcp_linear_search_issues"},
        available_tool_descriptions=descriptions,
    )
    by_id = {unit["work_unit_id"]: unit for unit in routes["work_units"]}

    def recommended(unit_id):
        return [item["tool_name"] for item in by_id[unit_id]["recommended_tools"]]

    assert recommended("work-01")[0] == "browser_open_public_page"
    assert "create_or_update_workspace_product" in recommended("work-02")
    assert "generate_workspace_image" in recommended("work-02")
    assert "compare_investment_scenarios" in recommended("work-03")
    assert "analyze_investment_sensitivity" in recommended("work-03")
    assert "send_workspace_email" in recommended("work-04")
    assert recommended("work-05")[0] == "mcp_linear_search_issues"
    assert by_id["work-05"]["recommended_tools"][0]["connected_operation"] is True

    draft_only = build_execution_capability_routes(
        {"work_units": [{
            "unit_id": "draft",
            "objective": "Draft an email newsletter for the launch campaign.",
            "capability_domains": ["communications"],
        }]},
        {"send_workspace_email", "send_email"},
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )["work_units"][0]
    assert draft_only["recommended_tools"] == []
    assert "do not restrict the agent" in routes["tool_selection_policy"]
    assert "full permission-filtered tool inventory remains available for any task" in routes["tool_selection_policy"]
    assert all(
        item["tool_name"] in available
        for unit in routes["work_units"]
        for item in unit["recommended_tools"]
    )


def test_work_unit_tool_recommendations_refresh_with_newly_connected_operations():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "objective": "Search Linear issues and retrieve project details.",
            "capability_domains": ["operations"],
        }]
    }
    groups = {}
    hints = {"operations": []}
    before = build_execution_capability_routes(
        plan,
        set(),
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
    )
    after = build_execution_capability_routes(
        plan,
        {"mcp_linear_search_issues"},
        capability_group_catalog=groups,
        capability_domain_tool_group_hints=hints,
        connected_tool_names={"mcp_linear_search_issues"},
        available_tool_descriptions={
            "mcp_linear_search_issues": "Search Linear issues and project details."
        },
    )

    assert before["work_units"][0]["recommended_tools"] == []
    assert after["work_units"][0]["recommended_tools"][0]["tool_name"] == "mcp_linear_search_issues"
    assert after["work_units"][0]["tool_selection_status"] == "ranked"



def test_connected_tool_selection_covers_documentation_support_data_and_cloud():
    from app.agent_planning import _rank_work_unit_tools

    available = {
        "mcp_notion_search_pages",
        "mcp_zendesk_search_tickets",
        "mcp_bigquery_query_dataset",
        "mcp_aws_inspect_cluster",
        "mcp_linear_search_issues",
    }
    descriptions = {
        "mcp_notion_search_pages": (
            "Search technical documentation, product guides, knowledge pages and API references."
        ),
        "mcp_zendesk_search_tickets": (
            "Search customer support tickets, conversations, service cases and unresolved issues."
        ),
        "mcp_bigquery_query_dataset": (
            "Query SQL datasets, analyze structured data and retrieve reporting aggregates."
        ),
        "mcp_aws_inspect_cluster": (
            "Inspect cloud infrastructure, AWS resources, Kubernetes cluster health and deployment state."
        ),
        "mcp_linear_search_issues": (
            "Search project issues and software delivery backlog items."
        ),
    }

    def best(task):
        ranked = _rank_work_unit_tools(task, available, descriptions)
        assert ranked
        assert ranked[0]["connected_operation"] is True
        return ranked[0]["tool_name"]

    assert best("Research the official technical documentation and SDK reference.") == "mcp_notion_search_pages"
    assert best("Review unresolved customer support tickets and service cases.") == "mcp_zendesk_search_tickets"
    assert best("Analyze structured sales datasets using SQL and build a reporting view.") == "mcp_bigquery_query_dataset"
    assert best("Inspect AWS cloud infrastructure and Kubernetes cluster health.") == "mcp_aws_inspect_cluster"



def test_send_tool_ranking_recognizes_explicit_requests_without_promoting_drafts_or_negation():
    from app.agent_planning import _rank_work_unit_tools

    available = {"send_workspace_email", "send_email"}
    explicit = _rank_work_unit_tools(
        "Send the approved product launch newsletter by email to subscribers.",
        available,
    )
    assert explicit
    assert explicit[0]["tool_name"] in available
    assert "explicit send intent" in explicit[0]["reason"]

    draft = _rank_work_unit_tools(
        "Draft an email newsletter for the product launch.",
        available,
    )
    assert draft == []

    negated = _rank_work_unit_tools(
        "Prepare the newsletter, but do not send it to subscribers.",
        available,
    )
    assert negated == []



def test_connected_email_sender_is_not_recommended_for_draft_only_work():
    from app.agent_planning import _rank_work_unit_tools

    available = {"mcp_gmail_send_message", "mcp_zendesk_search_tickets"}
    descriptions = {
        "mcp_gmail_send_message": (
            "Send an email message to specified recipients using Gmail."
        ),
        "mcp_zendesk_search_tickets": (
            "Search support tickets and customer conversations."
        ),
    }
    draft = _rank_work_unit_tools(
        "Draft an email newsletter for the product launch.",
        available,
        descriptions,
    )
    assert "mcp_gmail_send_message" not in {
        item["tool_name"] for item in draft
    }

    explicit = _rank_work_unit_tools(
        "Send the approved product launch newsletter by email to subscribers.",
        available,
        descriptions,
    )
    assert "mcp_gmail_send_message" in {
        item["tool_name"] for item in explicit
    }



def test_work_unit_progress_initializes_and_resumes_only_declared_units():
    from app.agent_planning import build_work_unit_progress

    plan = {
        "work_units": [
            {"unit_id": "work-01", "objective": "Research the market."},
            {"unit_id": "work-02", "objective": "Build the service."},
        ]
    }
    initial = build_work_unit_progress(plan)
    assert initial["version"] == 1
    assert initial["verification_status"] == "pending"
    assert [unit["status"] for unit in initial["units"]] == ["pending", "pending"]

    saved = {
        "version": 1,
        "verification_status": "incomplete",
        "units": [{
            "work_unit_id": "work-01",
            "objective": "stale objective is not authoritative",
            "status": "awaiting_verification",
            "attempt_count": 2,
            "last_tool": "browser_open_public_page",
            "last_tool_call_id": "call-2",
            "last_outcome": "succeeded",
            "events": [{"sequence": 2, "tool_name": "browser_open_public_page",
                        "tool_call_id": "call-2", "outcome": "succeeded"}],
        }, {
            "work_unit_id": "removed-unit",
            "objective": "obsolete",
            "status": "verified",
            "attempt_count": 999,
        }]
    }
    resumed = build_work_unit_progress(plan, saved)
    assert resumed["verification_status"] == "incomplete"
    assert len(resumed["units"]) == 2
    assert resumed["units"][0]["objective"] == "Research the market."
    assert resumed["units"][0]["status"] == "awaiting_verification"
    assert resumed["units"][0]["attempt_count"] == 2
    assert resumed["units"][1]["status"] == "pending"


def test_work_unit_progress_records_only_the_best_routed_tool_match_without_raw_results():
    from app.agent_planning import (
        build_work_unit_progress,
        record_work_unit_tool_result,
        render_work_unit_progress,
    )

    plan = {
        "work_units": [
            {"unit_id": "work-01", "objective": "Research customers."},
            {"unit_id": "work-02", "objective": "Build the software service."},
        ],
        "capability_routing": {
            "work_units": [
                {"work_unit_id": "work-01", "recommended_tools": [
                    {"tool_name": "browser_open_public_page", "rank": 1}]},
                {"work_unit_id": "work-02", "recommended_tools": [
                    {"tool_name": "create_or_update_workspace_product", "rank": 1}]},
            ]
        }
    }
    progress = build_work_unit_progress(plan)
    progress = record_work_unit_tool_result(
        plan,
        progress,
        tool_name="create_or_update_workspace_product",
        tool_call_id="call-build-1",
        result={"status": "saved", "private_token": "MUST_NOT_BE_STORED"},
        failed=False,
    )
    by_id = {unit["work_unit_id"]: unit for unit in progress["units"]}

    assert by_id["work-01"]["status"] == "pending"
    assert by_id["work-02"]["status"] == "awaiting_verification"
    assert by_id["work-02"]["attempt_count"] == 1
    assert by_id["work-02"]["last_tool_call_id"] == "call-build-1"
    assert "private_token" not in str(progress)
    assert "MUST_NOT_BE_STORED" not in render_work_unit_progress(progress)
    assert "not proof that its deliverable is complete" in render_work_unit_progress(progress)


def test_work_unit_progress_records_failures_retries_and_duplicate_suppression():
    from app.agent_planning import build_work_unit_progress, record_work_unit_tool_result

    plan = {
        "work_units": [{"unit_id": "work-01", "objective": "Inspect the repository."}],
        "capability_routing": {"work_units": [{
            "work_unit_id": "work-01",
            "recommended_tools": [{"tool_name": "github_repository_operation", "rank": 1}],
        }]}
    }
    progress = build_work_unit_progress(plan)
    progress = record_work_unit_tool_result(
        plan, progress, tool_name="github_repository_operation",
        tool_call_id="call-failed", result={"error": "service unavailable"}, failed=True,
    )
    assert progress["units"][0]["status"] == "needs_attention"
    assert progress["units"][0]["attempt_count"] == 1

    progress = record_work_unit_tool_result(
        plan, progress, tool_name="github_repository_operation",
        tool_call_id="call-duplicate",
        result={"duplicate": True, "executed": False}, failed=False,
    )
    assert progress["units"][0]["status"] == "needs_attention"
    assert progress["units"][0]["attempt_count"] == 1
    assert progress["units"][0]["last_outcome"] == "duplicate_suppressed"

    progress = record_work_unit_tool_result(
        plan, progress, tool_name="github_repository_operation",
        tool_call_id="call-retry", result={"status": "inspected"}, failed=False,
    )
    assert progress["units"][0]["status"] == "awaiting_verification"
    assert progress["units"][0]["attempt_count"] == 2
    assert len(progress["units"][0]["events"]) == 3


def test_work_unit_progress_distinguishes_delegation_from_completion():
    from app.agent_planning import (
        build_work_unit_progress,
        record_work_unit_tool_result,
        finalize_work_unit_progress,
    )

    plan = {
        "work_units": [{"unit_id": "work-01", "objective": "Delegate specialist research."}],
        "capability_routing": {"work_units": [{
            "work_unit_id": "work-01",
            "recommended_tools": [{"tool_name": "delegate_to_existing_specialist", "rank": 1}],
        }]}
    }
    progress = record_work_unit_tool_result(
        plan,
        build_work_unit_progress(plan),
        tool_name="delegate_to_existing_specialist",
        tool_call_id="call-delegate",
        result={"status": "assigned", "agent_id": "child-1"},
        failed=False,
    )
    assert progress["units"][0]["status"] == "delegated"
    assert progress["units"][0]["delegated_agent_id"] == "child-1"

    verified = finalize_work_unit_progress(progress, verification_status="verified")
    assert verified["verification_status"] == "verified"
    assert verified["units"][0]["status"] == "delegated"



def test_work_unit_failures_receive_safe_recovery_guidance_without_raw_error_storage():
    from app.agent_planning import (
        build_work_unit_progress,
        record_work_unit_tool_result,
        render_work_unit_progress,
    )

    cases = [
        ({"status_code": 403, "error": "forbidden token=PRIVATE_VALUE"}, "authorization_required"),
        ({"status_code": 429, "message": "too many requests"}, "rate_limited"),
        ({"status_code": 504, "error": "upstream timeout"}, "outcome_uncertain"),
        ({"status_code": 409, "error": "version conflict"}, "state_conflict"),
        ({"status_code": 422, "error": "invalid request"}, "invalid_request"),
        ({"status_code": 404, "error": "resource not found"}, "resource_missing"),
        ({"status_code": 503, "error": "service unavailable"}, "transient_service"),
        ({"error": "provider failed unexpectedly"}, "tool_failure"),
    ]
    plan = {
        "work_units": [{"unit_id": "work-01", "objective": "Update the service."}],
        "capability_routing": {"work_units": [{
            "work_unit_id": "work-01",
            "recommended_tools": [{"tool_name": "update_service", "rank": 1}],
        }]},
    }

    for index, (failure, expected_category) in enumerate(cases):
        progress = record_work_unit_tool_result(
            plan,
            build_work_unit_progress(plan),
            tool_name="update_service",
            tool_call_id=f"call-failure-{index}",
            result=failure,
            failed=True,
        )
        unit = progress["units"][0]
        assert unit["status"] == "needs_attention"
        assert unit["failure_category"] == expected_category
        assert unit["recovery_guidance"]
        assert "PRIVATE_VALUE" not in str(progress)
        assert "PRIVATE_VALUE" not in render_work_unit_progress(progress)
        assert "no automatic retry" in render_work_unit_progress(progress).casefold()


def test_new_tool_action_invalidates_previous_task_verification_marker():
    from app.agent_planning import (
        build_work_unit_progress,
        finalize_work_unit_progress,
        record_work_unit_tool_result,
    )

    plan = {
        "work_units": [{"unit_id": "work-01", "objective": "Inspect the service."}],
        "capability_routing": {"work_units": [{
            "work_unit_id": "work-01",
            "recommended_tools": [{"tool_name": "inspect_service", "rank": 1}],
        }]},
    }
    progress = build_work_unit_progress(plan)
    verified = finalize_work_unit_progress(progress, verification_status="verified")
    updated = record_work_unit_tool_result(
        plan,
        verified,
        tool_name="inspect_service",
        tool_call_id="call-after-verification",
        result={"status": "inspected"},
        failed=False,
    )
    assert updated["verification_status"] == "pending"



def test_delegation_acceptance_updates_matching_work_units_and_survives_resume():
    from app.agent_planning import (
        apply_delegation_acceptance_to_work_unit_progress,
        build_work_unit_progress,
        render_work_unit_progress,
    )

    plan = {
        "work_units": [
            {
                "unit_id": "work-01",
                "objective": "Produce the market evidence.",
                "delegated_children": [
                    {
                        "agent_id": "research-a",
                        "agent_name": "Research A",
                        "execution_status": "completed",
                        "review_status": "met",
                        "criteria_count": 2,
                        "met_criteria_count": 2,
                        "evidence": "PRIVATE_REVIEW_DETAIL",
                    },
                    {
                        "agent_id": "research-b",
                        "agent_name": "Research B",
                        "execution_status": "completed",
                        "review_status": "met",
                        "criteria_count": 1,
                        "met_criteria_count": 1,
                    },
                ],
            },
            {
                "unit_id": "work-02",
                "objective": "Build and test the prototype.",
                "delegated_children": [{
                    "agent_id": "builder",
                    "agent_name": "Builder",
                    "execution_status": "partial",
                    "review_status": "not_met",
                    "criteria_count": 2,
                    "met_criteria_count": 1,
                }],
            },
            {
                "unit_id": "work-03",
                "objective": "Prepare deployment configuration.",
                "delegated_children": [{
                    "agent_id": "deployer",
                    "agent_name": "Deployer",
                    "execution_status": "running",
                    "review_status": "not_assessed",
                    "criteria_count": 0,
                    "met_criteria_count": 0,
                }],
            },
            {
                "unit_id": "work-04",
                "objective": "Document the operating model.",
                "delegated_children": [{
                    "agent_id": "writer",
                    "agent_name": "Writer",
                    "execution_status": "completed",
                    "review_status": "not_assessed",
                    "criteria_count": 0,
                    "met_criteria_count": 0,
                }],
            },
        ],
    }

    initial = build_work_unit_progress(plan)
    reviewed = apply_delegation_acceptance_to_work_unit_progress(plan, initial)
    by_id = {unit["work_unit_id"]: unit for unit in reviewed["units"]}

    assert by_id["work-01"]["status"] == "verified"
    assert by_id["work-01"]["delegation_review"]["accepted_child_count"] == 2
    assert by_id["work-01"]["delegation_review"]["criteria_count"] == 3
    assert by_id["work-01"]["delegation_review"]["met_criteria_count"] == 3
    assert by_id["work-02"]["status"] == "needs_attention"
    assert by_id["work-03"]["status"] == "delegated"
    assert by_id["work-04"]["status"] == "awaiting_verification"
    assert reviewed["verification_status"] == "pending"
    assert "PRIVATE_REVIEW_DETAIL" not in str(reviewed)

    event_count = len(by_id["work-01"]["events"])
    repeated = apply_delegation_acceptance_to_work_unit_progress(plan, reviewed)
    repeated_by_id = {unit["work_unit_id"]: unit for unit in repeated["units"]}
    assert len(repeated_by_id["work-01"]["events"]) == event_count

    resumed = build_work_unit_progress(plan, reviewed)
    resumed_by_id = {unit["work_unit_id"]: unit for unit in resumed["units"]}
    assert resumed_by_id["work-01"]["status"] == "verified"
    assert resumed_by_id["work-01"]["delegation_review"]["accepted_child_count"] == 2
    rendered = render_work_unit_progress(resumed)
    assert "delegation acceptance review: verified" in rendered.casefold()
    assert "PRIVATE_REVIEW_DETAIL" not in rendered


def test_delegation_acceptance_never_verifies_without_explicit_met_criteria():
    from app.agent_planning import (
        apply_delegation_acceptance_to_work_unit_progress,
        build_work_unit_progress,
    )

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "objective": "Deliver the assigned feature.",
            "delegated_children": [{
                "agent_id": "specialist",
                "execution_status": "completed",
                "review_status": "met",
                "criteria_count": 2,
                "met_criteria_count": 1,
            }],
        }],
    }
    progress = apply_delegation_acceptance_to_work_unit_progress(
        plan, build_work_unit_progress(plan)
    )
    assert progress["units"][0]["status"] == "awaiting_verification"
    assert progress["units"][0]["delegation_review"]["accepted_child_count"] == 0
    assert progress["verification_status"] == "pending"



def test_work_unit_ledger_records_bounded_specialist_revision_and_re_review():
    from app.agent_planning import (
        apply_delegation_acceptance_to_work_unit_progress,
        build_work_unit_progress,
        render_work_unit_progress,
    )

    plan = {
        "work_units": [
            {
                "unit_id": "work-01",
                "objective": "Deliver the revised market analysis.",
                "delegated_children": [{
                    "agent_id": "research-specialist",
                    "agent_name": "Research specialist",
                    "execution_status": "completed",
                    "review_status": "met",
                    "criteria_count": 3,
                    "met_criteria_count": 3,
                    "revision_attempts": 1,
                    "revision_status": "completed",
                    "revision_criteria_count": 2,
                    "re_review_status": "met",
                }],
            },
            {
                "unit_id": "work-02",
                "objective": "Complete the infrastructure handoff.",
                "delegated_children": [{
                    "agent_id": "infra-specialist",
                    "agent_name": "Infrastructure specialist",
                    "execution_status": "partial",
                    "review_status": "not_met",
                    "criteria_count": 2,
                    "met_criteria_count": 1,
                    "revision_attempts": 1,
                    "revision_status": "partial",
                    "revision_criteria_count": 1,
                    "re_review_status": "not_run",
                }],
            },
        ],
    }

    progress = apply_delegation_acceptance_to_work_unit_progress(
        plan, build_work_unit_progress(plan)
    )
    by_id = {unit["work_unit_id"]: unit for unit in progress["units"]}
    accepted = by_id["work-01"]["delegation_review"]
    attention = by_id["work-02"]["delegation_review"]

    assert by_id["work-01"]["status"] == "verified"
    assert accepted["revision_attempts"] == 1
    assert accepted["revised_child_count"] == 1
    assert accepted["revision_criteria_count"] == 2
    assert accepted["children"][0]["revision_status"] == "completed"
    assert accepted["children"][0]["re_review_status"] == "met"

    assert by_id["work-02"]["status"] == "needs_attention"
    assert attention["revision_attempts"] == 1
    assert attention["children"][0]["revision_status"] == "partial"
    assert attention["children"][0]["re_review_status"] == "not_run"
    assert progress["verification_status"] == "pending"

    rendered = render_work_unit_progress(progress)
    assert "bounded revision(s)" in rendered
    assert "re-review=met" in rendered
    assert "re-review=not_run" in rendered

    resumed = build_work_unit_progress(plan, progress)
    resumed_by_id = {unit["work_unit_id"]: unit for unit in resumed["units"]}
    assert resumed_by_id["work-01"]["delegation_review"]["revision_attempts"] == 1
    assert resumed_by_id["work-02"]["delegation_review"]["children"][0]["revision_status"] == "partial"



def test_work_unit_ledger_persists_and_renders_criterion_level_revision_audit():
    from app.agent_planning import (
        apply_delegation_acceptance_to_work_unit_progress,
        build_work_unit_progress,
        render_work_unit_progress,
    )

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "objective": "Deliver the validated research brief.",
            "delegated_children": [{
                "agent_id": "research-specialist",
                "agent_name": "Research specialist",
                "execution_status": "completed",
                "review_status": "met",
                "criteria_count": 2,
                "met_criteria_count": 2,
                "revision_attempts": 1,
                "revision_status": "completed",
                "revision_criteria_count": 1,
                "re_review_status": "met",
                "revision_audit": [{
                    "criterion": "Provide three current sources.",
                    "before_status": "not_met",
                    "after_status": "met",
                    "changed": True,
                }, {
                    "criterion": "Explain the market assumptions.",
                    "before_status": "unverifiable",
                    "after_status": "unverifiable",
                    "changed": False,
                }],
                "changed_criteria_count": 1,
                "private_deliverable": "PRIVATE_DELIVERABLE",
                "evidence_payload": "PRIVATE_EVIDENCE",
            }],
        }],
    }
    progress = apply_delegation_acceptance_to_work_unit_progress(
        plan, build_work_unit_progress(plan)
    )
    unit = progress["units"][0]
    review = unit["delegation_review"]
    child = review["children"][0]

    assert unit["status"] == "verified"
    assert review["changed_criteria_count"] == 1
    assert child["revision_audit"] == [
        {
            "criterion": "Provide three current sources.",
            "before_status": "not_met",
            "after_status": "met",
            "changed": True,
        },
        {
            "criterion": "Explain the market assumptions.",
            "before_status": "unverifiable",
            "after_status": "unverifiable",
            "changed": False,
        },
    ]
    assert "PRIVATE_DELIVERABLE" not in str(progress)
    assert "PRIVATE_EVIDENCE" not in str(progress)

    rendered = render_work_unit_progress(progress)
    assert "Provide three current sources. [not_met -> met]" in rendered
    assert "Explain the market assumptions. [unverifiable -> unverifiable]" in rendered

    resumed = build_work_unit_progress(plan, progress)
    resumed_child = resumed["units"][0]["delegation_review"]["children"][0]
    assert resumed_child["revision_audit"] == child["revision_audit"]
    assert resumed["units"][0]["delegation_review"]["changed_criteria_count"] == 1



def test_live_connected_operation_descriptions_route_new_capabilities_without_static_groups():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "sequence": 1,
            "objective": "Evaluate the investment and marketing options.",
            "capability_domains": ["finance", "marketing"],
        }]
    }
    live_tool = "mcp_acme_financial_growth_suite"
    routes = build_execution_capability_routes(
        plan,
        {"browser_open_public_page", live_tool},
        capability_group_catalog={
            "Research, public browsing and service discovery": {"browser_open_public_page"},
        },
        capability_domain_tool_group_hints={
            "research": ["Research, public browsing and service discovery"],
        },
        connected_tool_names={live_tool},
        available_tool_descriptions={
            live_tool: (
                "Analyze financial statements, investment portfolios, valuations, "
                "marketing campaign performance, and customer acquisition economics."
            ),
        },
    )["work_units"][0]

    assert routes["status"] == "mapped"
    assert routes["mapped_domains"] == ["finance", "marketing"]
    assert routes["missing_domains"] == []
    assert set(routes["direct_tool_matches_by_domain"]) == {"finance", "marketing"}
    assert all(
        item[0]["tool_name"] == live_tool
        for item in routes["direct_tool_matches_by_domain"].values()
    )
    assert any(
        group["name"] == "Live connected-operation description matches"
        and live_tool in group["tool_names"]
        for group in routes["mapped_tool_groups"]
    )
    assert "not authorization" in routes["next_action"]


def test_live_operation_capability_routing_requires_agent_visible_connected_tools():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "sequence": 1,
            "objective": "Run a financial forecast.",
            "capability_domains": ["finance"],
        }]
    }
    visible_but_unconnected = "mcp_private_finance_tool"
    connected_but_unrelated = "mcp_project_directory"
    route = build_execution_capability_routes(
        plan,
        {"browser_open_public_page", connected_but_unrelated},
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
        connected_tool_names={connected_but_unrelated},
        available_tool_descriptions={
            visible_but_unconnected: "Analyze portfolios and investment valuation.",
            connected_but_unrelated: "List project folders and read documentation files.",
        },
    )["work_units"][0]

    assert route["status"] == "inspect_connected_operations"
    assert route["mapped_domains"] == []
    assert route["missing_domains"] == ["finance"]
    assert route["direct_tool_matches_by_domain"] == {}

    # MCP is a transport/protocol marker, not evidence that this operation
    # manages integrations. Only its actual operation description is scored.
    integration_route = build_execution_capability_routes(
        {
            "work_units": [{
                "unit_id": "work-02",
                "sequence": 2,
                "objective": "Connect another integration.",
                "capability_domains": ["integrations"],
            }]
        },
        {"mcp_calendar_list_events"},
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
        connected_tool_names={"mcp_calendar_list_events"},
        available_tool_descriptions={
            "mcp_calendar_list_events": "List calendar events for the current user."
        },
    )["work_units"][0]
    assert integration_route["mapped_domains"] == []
    assert integration_route["missing_domains"] == ["integrations"]


def test_live_connected_operation_routes_cover_creation_infrastructure_data_and_support():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "sequence": 1,
            "objective": "Generate launch videos, deploy cloud services, analyze data, and handle customer support.",
            "capability_domains": ["creation", "infrastructure", "data", "customer_support"],
        }]
    }
    operation_descriptions = {
        "mcp_media_studio": "Generate and edit images, videos, animations, and motion graphics.",
        "mcp_cloud_platform": "Provision cloud infrastructure, deploy containers with Kubernetes and Docker, and manage servers.",
        "mcp_analytics": "Run SQL queries, build data pipelines, analyze datasets, and publish dashboards.",
        "mcp_helpdesk": "Manage customer support tickets, helpdesk queues, and service desk conversations.",
    }
    routes = build_execution_capability_routes(
        plan,
        set(operation_descriptions),
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
        connected_tool_names=set(operation_descriptions),
        available_tool_descriptions=operation_descriptions,
    )["work_units"][0]

    assert routes["status"] == "mapped"
    assert routes["mapped_domains"] == ["creation", "infrastructure", "data", "customer_support"]
    assert routes["missing_domains"] == []
    assert set(routes["direct_tool_matches_by_domain"]) == {
        "creation", "infrastructure", "data", "customer_support",
    }

def test_generic_work_unit_uses_original_unknown_task_to_rank_connected_tool():
    from app.agent_planning import build_execution_capability_routes
    from app.universal_agent import classify_capability_domains

    task = (
        "Transcribe the handwritten letters in my family archive and return a "
        "searchable index of names, dates, and places."
    )
    assert classify_capability_domains(task) == []

    connected_tool = "mcp_archive_transcription"
    route = build_execution_capability_routes(
        {
            "work_units": [{
                "unit_id": "work-01",
                "sequence": 1,
                "objective": "Execute the smallest authorized sequence and verify the result.",
                "capability_domains": [],
                "output_deliverables": "Completed result with verified evidence.",
            }]
        },
        {connected_tool, "discover_mcp_servers", "discover_public_apis"},
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
        connected_tool_names={connected_tool},
        available_tool_descriptions={
            connected_tool: (
                "Transcribe scanned handwritten family letters into searchable text "
                "with page-level source provenance."
            )
        },
        task_text=task,
    )["work_units"][0]

    assert route["status"] == "no_domain_specific_route"
    assert route["missing_domains"] == []
    assert route["recommended_tools"][0]["tool_name"] == connected_tool
    assert route["recommended_tools"][0]["connected_operation"] is True
    assert "archive" in route["recommended_tools"][0]["reason"]
    assert "handwritten" in route["recommended_tools"][0]["reason"]


def test_unclassified_long_tail_work_still_exposes_proactive_capability_discovery():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "sequence": 1,
            "objective": "Transcribe handwritten family letters and create a searchable script index.",
            "capability_domains": [],
        }]
    }
    connected_tool = "mcp_archive_transcription"
    available = {
        "discover_mcp_servers",
        "discover_public_apis",
        connected_tool,
    }
    routes = build_execution_capability_routes(
        plan,
        available,
        capability_group_catalog={},
        capability_domain_tool_group_hints={},
        connected_tool_names={connected_tool},
        available_tool_descriptions={
            connected_tool: (
                "Search scanned handwritten family letters, transcribe them, "
                "and build searchable indexes."
            )
        },
    )

    unit = routes["work_units"][0]
    assert unit["status"] == "no_domain_specific_route"
    assert unit["missing_domains"] == []
    assert unit["recommended_tools"][0]["tool_name"] == connected_tool
    assert unit["recommended_tools"][0]["connected_operation"] is True
    assert {
        item["tool_name"] for item in unit["capability_discovery_tools"]
    } == {"discover_mcp_servers", "discover_public_apis"}
    assert all(
        item["connection_requires_candidate"]
        for item in unit["capability_discovery_tools"]
    )
    assert "proactively inspect" in unit["next_action"]


def test_connected_operations_are_routed_alongside_builtin_domain_tools():
    from app.agent_planning import build_execution_capability_routes

    plan = {
        "work_units": [{
            "unit_id": "work-01",
            "sequence": 1,
            "objective": "Evaluate an investment and compare it with current stock market data.",
            "capability_domains": ["finance"],
        }]
    }
    builtin_tool = "analyze_investment_case"
    connected_tool = "mcp_market_data_quotes"
    route = build_execution_capability_routes(
        plan,
        {builtin_tool, connected_tool},
        capability_group_catalog={
            "Financial research and scenario modelling": {builtin_tool},
        },
        capability_domain_tool_group_hints={
            "finance": ["Financial research and scenario modelling"],
        },
        connected_tool_names={connected_tool},
        available_tool_descriptions={
            builtin_tool: "Calculate NPV, IRR, payback, and investment scenarios.",
            connected_tool: (
                "Retrieve current stock prices, financial statements, and investment "
                "portfolio market data from the connected market-data service."
            ),
        },
    )["work_units"][0]

    assert route["status"] == "mapped"
    assert route["mapped_domains"] == ["finance"]
    assert route["missing_domains"] == []
    assert route["direct_tool_matches_by_domain"]["finance"][0]["tool_name"] == connected_tool
    assert any(
        group["name"] == "Financial research and scenario modelling"
        and builtin_tool in group["tool_names"]
        for group in route["mapped_tool_groups"]
    )
    assert any(
        group["name"] == "Live connected-operation description matches"
        and connected_tool in group["tool_names"]
        for group in route["mapped_tool_groups"]
    )
    assert "inspect each exact schema" in route["next_action"]


def test_kernel_fallback_routes_task_specific_domains_to_its_execution_work_unit():
    from app.agent_planning import build_task_plan_record

    task = (
        "Build a website and multiplayer game, connect an email plugin integration, "
        "create launch videos, and evaluate the investment."
    )
    plan = build_fallback_task_plan(task)
    record = build_task_plan_record(plan, source="kernel_fallback")

    assert record is not None
    execution_units = [
        unit for unit in record["work_units"]
        if "Execute the smallest authorized sequence" in unit["objective"]
    ]
    assert len(execution_units) == 1
    domains = set(execution_units[0]["capability_domains"])
    assert {"engineering", "games", "integrations", "communications", "creation", "finance"} <= domains
    assert "games" not in record["work_units"][0]["capability_domains"]



def test_income_goal_fallback_plan_has_income_specific_acceptance_criteria():
    plan = build_fallback_task_plan("Let's make money")

    assert _task_plan_has_required_sections(plan)
    assert "income objective" in plan.lower()
    assert "actionable income opportunities" in plan.lower()
    assert "film, book, or other title" in plan.lower()
    assert "time-to-payment" in plan.lower()
    assert "amounts earned, approved, and actually received" in plan.lower()
    assert "Do not spend, purchase, invest, trade" in plan



def test_kernel_adds_income_acceptance_criteria_to_a_valid_but_generic_model_plan():
    from app.agent_planning import (
        INCOME_TASK_REQUIRED_ACCEPTANCE_CRITERIA,
        enforce_income_task_acceptance_criteria,
        extract_acceptance_criteria,
    )

    generic = build_fallback_task_plan("Write a short project proposal.")
    generic = generic.replace(
        "Acceptance criteria:\n"
        "- Produce every explicit deliverable in the requested format and satisfy every stated constraint.\n"
        "- Report unsupported items and evidence gaps rather than fabricating results or claiming incomplete work is complete.",
        "Acceptance criteria:\n"
        "- Produce a short project proposal.\n"
        "- List the assumptions used in the proposal.",
    )
    assert "- Produce a short project proposal." in generic
    assert "- List the assumptions used in the proposal." in generic
    assert _task_plan_has_required_sections(generic)
    enriched = enforce_income_task_acceptance_criteria("Let's make money", generic)

    assert _task_plan_has_required_sections(enriched)
    assert "Write a short project proposal" in enriched
    extracted = extract_acceptance_criteria(enriched)
    assert "Produce a short project proposal." in extracted
    assert "List the assumptions used in the proposal." in extracted
    assert all(item in extracted for item in INCOME_TASK_REQUIRED_ACCEPTANCE_CRITERIA)


def test_kernel_does_not_add_income_acceptance_criteria_to_unrelated_work():
    from app.agent_planning import enforce_income_task_acceptance_criteria

    generic = build_fallback_task_plan(
        "Build a website and multiplayer game, connect an email plugin integration, "
        "create launch videos, and evaluate the investment."
    )
    assert enforce_income_task_acceptance_criteria(
        "Build a website and multiplayer game, connect an email plugin integration, "
        "create launch videos, and evaluate the investment.",
        generic,
    ) == generic
