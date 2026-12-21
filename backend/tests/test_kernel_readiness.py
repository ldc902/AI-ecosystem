from app.kernel_readiness import build_kernel_readiness_report


def _report(**overrides):
    values = {
        "database_ok": True,
        "current_revisions": ["0064_income_ledger_destination_status"],
        "head_revisions": ["0064_income_ledger_destination_status"],
        "enabled_agents": 3,
        "configured_model_providers": 1,
        "connected_tools": 2,
        "private_repositories": 3,
        "shared_repositories": 1,
        "workflow_mode": "supervised",
        "auto_spawn_enabled": True,
    }
    values.update(overrides)
    return build_kernel_readiness_report(**values)


def test_kernel_readiness_requires_the_current_migration_head():
    # The API skips subsystem queries while the schema is stale and therefore
    # reports those checks as not_checked rather than presenting stale counts.
    report = _report(
        current_revisions=["0063_previous_revision"],
        enabled_agents=None,
        configured_model_providers=None,
        connected_tools=None,
        private_repositories=None,
        shared_repositories=None,
        workflow_mode=None,
        auto_spawn_enabled=None,
    )

    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["schema"]["status"] == "out_of_date"
    assert report["checks"]["agent_kernel"]["status"] == "not_checked"
    assert report["checks"]["model_providers"]["status"] == "not_checked"
    assert report["checks"]["tools_repository"]["status"] == "not_checked"
    assert any("migrations" in warning for warning in report["warnings"])


def test_kernel_can_be_operationally_healthy_before_agents_are_configured():
    report = _report(enabled_agents=0, configured_model_providers=0, connected_tools=0)

    assert report["status"] == "ready"
    assert report["execution_ready"] is False
    assert report["checks"]["agent_kernel"]["status"] == "needs_configuration"
    assert report["checks"]["model_providers"]["status"] == "needs_configuration"
    assert report["checks"]["tools_repository"]["required_for_basic_execution"] is False


def test_kernel_readiness_reports_all_core_subsystems_without_leaking_data():
    report = _report()

    assert report["status"] == "ready"
    assert report["execution_ready"] is True
    assert report["checks"]["schema"]["status"] == "current"
    assert report["checks"]["agent_kernel"]["enabled_agents"] == 3
    assert report["checks"]["model_providers"]["configured_model_providers"] == 1
    assert report["checks"]["tools_repository"]["connected_integrations"] == 2
    assert report["checks"]["data_repositories"] == {
        "agent_private_repositories": 3,
        "shared_repositories": 1,
    }
    assert report["checks"]["workflow"] == {
        "mode": "supervised",
        "automatic_child_agent_creation_enabled": True,
    }
    serialized = str(report).lower()
    assert "api_key" not in serialized
    assert "system_prompt" not in serialized
    assert "credential" not in serialized


def test_readiness_normalizes_unknown_workflow_modes_and_reports_missing_private_repos():
    report = _report(
        workflow_mode="unexpected-mode",
        private_repositories=1,
    )

    assert report["checks"]["workflow"]["mode"] == "unknown"
    assert any("agent-private repositories" in warning for warning in report["warnings"])


def test_empty_migration_heads_never_mark_the_kernel_ready():
    report = _report(current_revisions=[], head_revisions=[])

    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["schema"]["status"] == "out_of_date"


def test_multiple_migration_heads_are_compared_as_a_normalized_set():
    report = _report(
        current_revisions=["head-b", "head-a", "head-a"],
        head_revisions=["head-a", "head-b"],
    )

    assert report["status"] == "ready"
    assert report["checks"]["schema"] == {
        "status": "current",
        "current_revisions": ["head-a", "head-b"],
        "head_revisions": ["head-a", "head-b"],
    }


def test_database_failure_is_not_reported_as_ready():
    report = _report(database_ok=False)

    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["database"]["status"] == "unavailable"
