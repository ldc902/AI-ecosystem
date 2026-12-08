import asyncio
import importlib.util
import json
import os
from pathlib import Path

import pytest

from app.products import product_check_matches_task
from app.sandbox import (
    git_operation_matches_task,
    run_product_git_operation,
    run_product_sandbox,
)


ROOT = Path(__file__).resolve().parents[2]
RUNNER_PATH = ROOT / "sandbox" / "runner.py"
SPEC = importlib.util.spec_from_file_location("ecosystem_sandbox_runner", RUNNER_PATH)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_product_check_intent_requires_action_and_software_context():
    assert product_check_matches_task("Create a website for a local bakery.")
    assert product_check_matches_task("Make a simple website for a local bakery.")
    assert product_check_matches_task("Build and test the mobile app.")
    assert product_check_matches_task("Compile the Python project.")
    assert product_check_matches_task("Run the JavaScript game.")
    assert not product_check_matches_task("Research web design trends.")
    assert not product_check_matches_task("Summarize this article.")
    assert not product_check_matches_task("Do not run the project.")
    assert not product_check_matches_task("Test this new coffee recipe.")


def test_sandbox_runner_rejects_paths_that_could_escape_or_expose_secrets():
    for raw_path in (
        "../outside.py",
        "src/../../outside.py",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "src\\main.py",
        ".env",
        "config/.env.production",
        ".git/config",
        "node_modules/pkg/index.js",
        "secrets.json",
        "credentials.json",
    ):
        with pytest.raises(ValueError):
            runner._safe_relative_path(raw_path)


def test_sandbox_runner_uses_only_fixed_commands(tmp_path):
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "main.js").write_text("console.log('hello')", encoding="utf-8")

    assert runner._command({"action": "python_compile"}, tmp_path) == [
        "/usr/local/bin/python", "-m", "compileall", "-q", "."
    ]
    assert runner._command({"action": "python_tests"}, tmp_path) == [
        "/usr/local/bin/python", "-m", "pytest", "-q", "-p", "no:cacheprovider"
    ]
    assert runner._command({"action": "python_run", "path": "main.py"}, tmp_path) == [
        "/usr/local/bin/python", str(tmp_path / "main.py")
    ]
    assert runner._command({"action": "node_check", "path": "main.js"}, tmp_path) == [
        "/usr/bin/node", "--check", str(tmp_path / "main.js")
    ]
    assert runner._command({"action": "node_run", "path": "main.js"}, tmp_path) == [
        "/usr/bin/node", str(tmp_path / "main.js")
    ]

    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"build": "node build.js"}}),
        encoding="utf-8",
    )
    assert runner._command({"action": "npm_build"}, tmp_path) == [
        "/usr/bin/npm", "run", "build", "--offline"
    ]

    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": "node test.js"}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="build script"):
        runner._command({"action": "npm_build"}, tmp_path)

    with pytest.raises(ValueError, match="Unsupported"):
        runner._command({"action": "bash", "path": "main.py"}, tmp_path)
    with pytest.raises(ValueError, match="requires a .py"):
        runner._command({"action": "python_run", "path": "main.js"}, tmp_path)
    with pytest.raises(ValueError, match="does not exist"):
        runner._command({"action": "node_run", "path": "missing.js"}, tmp_path)


def test_sandbox_runner_writes_product_files_with_restricted_permissions(tmp_path):
    uid = os.getuid()
    gid = os.getgid()
    files = {
        "main.py": "print('ok')",
        "src/util.py": "VALUE = 42",
    }

    runner._write_product_files(tmp_path, files, uid, gid)

    assert (tmp_path / "main.py").read_text(encoding="utf-8") == files["main.py"]
    assert (tmp_path / "src" / "util.py").read_text(encoding="utf-8") == files["src/util.py"]
    assert (tmp_path / "main.py").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "src").stat().st_mode & 0o777 == 0o700


def test_backend_submits_a_bounded_job_and_receives_its_result(tmp_path, monkeypatch):
    async def scenario():
        inbox = tmp_path / "inbox"
        outbox = tmp_path / "outbox"
        inbox.mkdir()
        outbox.mkdir()

        monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.sandbox.settings.sandbox_jobs_path", str(tmp_path))
        monkeypatch.setattr("app.sandbox.settings.sandbox_timeout_seconds", 1)

        async def fake_worker():
            for _ in range(100):
                jobs = list(inbox.glob("*.json"))
                if jobs:
                    request = json.loads(jobs[0].read_text(encoding="utf-8"))
                    (outbox / (request["id"] + ".json")).write_text(
                        json.dumps({
                            "job_id": request["id"],
                            "action": request["action"],
                            "status": "passed",
                            "exit_code": 0,
                            "stdout": "compiled",
                            "stderr": "",
                            "duration_ms": 12,
                        }),
                        encoding="utf-8",
                    )
                    return
                await asyncio.sleep(0.02)
            raise AssertionError("Backend did not enqueue a sandbox job.")

        worker = asyncio.create_task(fake_worker())
        result = await run_product_sandbox(
            {"main.py": "print('hello')"},
            "python_compile",
        )
        await worker
        assert result["status"] == "passed"
        assert result["stdout"] == "compiled"
        assert result["action"] == "python_compile"
        assert list(inbox.iterdir()) == []
        assert list(outbox.iterdir()) == []

    asyncio.run(scenario())


def test_sandbox_is_disabled_outside_the_containerized_runtime(monkeypatch):
    monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", False)

    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(
            run_product_sandbox({"main.py": "print('hello')"}, "python_compile")
        )



def test_compose_sandbox_is_networkless_and_drops_host_privileges():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    sandbox_section = compose.split("  sandbox:\n", 1)[1].split("\n  backend:\n", 1)[0]

    assert "network_mode: none" in sandbox_section
    assert "read_only: true" in sandbox_section
    assert "no-new-privileges:true" in sandbox_section
    assert "cap_drop:" in sandbox_section and "- ALL" in sandbox_section
    assert "cap_add:" in sandbox_section
    assert "SETUID" in sandbox_section
    assert "SETGID" in sandbox_section
    assert "CHOWN" not in sandbox_section
    assert "DAC_OVERRIDE" not in sandbox_section
    assert "sandbox_jobs:/jobs" in sandbox_section
    assert "mem_limit:" in sandbox_section
    assert "pids_limit:" in sandbox_section



@pytest.mark.parametrize(
    "mutation",
    ["wrong_job", "wrong_action", "unsupported_status", "oversized_log"],
)
def test_backend_rejects_untrusted_sandbox_result_metadata(tmp_path, monkeypatch, mutation):
    async def scenario():
        inbox = tmp_path / "inbox"
        outbox = tmp_path / "outbox"
        inbox.mkdir()
        outbox.mkdir()
        monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.sandbox.settings.sandbox_jobs_path", str(tmp_path))
        monkeypatch.setattr("app.sandbox.settings.sandbox_timeout_seconds", 1)

        async def fake_worker():
            for _ in range(100):
                jobs = list(inbox.glob("*.json"))
                if jobs:
                    request = json.loads(jobs[0].read_text(encoding="utf-8"))
                    result = {
                        "job_id": request["id"],
                        "action": request["action"],
                        "status": "passed",
                        "exit_code": 0,
                        "stdout": "ok",
                        "stderr": "",
                        "duration_ms": 1,
                    }
                    if mutation == "wrong_job":
                        result["job_id"] = "wrong-id"
                    elif mutation == "wrong_action":
                        result["action"] = "python_run"
                    elif mutation == "unsupported_status":
                        result["status"] = "unknown"
                    elif mutation == "oversized_log":
                        result["stdout"] = "x" * 48_001
                    (outbox / (request["id"] + ".json")).write_text(
                        json.dumps(result),
                        encoding="utf-8",
                    )
                    return
                await asyncio.sleep(0.02)
            raise AssertionError("Backend did not enqueue a sandbox job.")

        worker = asyncio.create_task(fake_worker())
        with pytest.raises(RuntimeError):
            await run_product_sandbox(
                {"main.py": "print('hello')"},
                "python_compile",
            )
        await worker
        assert list(inbox.iterdir()) == []
        assert list(outbox.iterdir()) == []

    asyncio.run(scenario())



def test_git_operation_intent_requires_the_requested_state_change():
    assert git_operation_matches_task("Initialize a Git repository for this product.", "git_init")
    assert git_operation_matches_task("Please create a feature branch named feat/login.", "git_branch_create")
    assert git_operation_matches_task("Stage the changed files and commit the changes.", "git_add")
    assert git_operation_matches_task("Commit the staged changes with a clear message.", "git_commit")
    assert git_operation_matches_task("Merge the feature branch into the current branch.", "git_merge")
    assert not git_operation_matches_task("Do not create a new branch yet.", "git_branch_create")
    assert not git_operation_matches_task("Do not commit these changes.", "git_commit")
    assert not git_operation_matches_task("Explain how Git merge works.", "git_merge")
    assert git_operation_matches_task("Please inspect the Git status.", "git_status")
    assert git_operation_matches_task("Review the latest Git diff.", "git_diff")


def test_git_runner_has_a_fixed_allowlist_and_secret_scanning(tmp_path):
    assert runner.GIT_ACTIONS == {
        "git_init", "git_status", "git_branches", "git_branch_create",
        "git_branch_switch", "git_add", "git_unstage", "git_commit",
        "git_log", "git_diff", "git_merge", "git_merge_abort",
    }
    safe_file = tmp_path / "README.md"
    safe_file.write_text("# Project\n", encoding="utf-8")
    assert runner._git_secret_paths_or_contents(tmp_path, ["README.md"]) == []

    unsafe_file = tmp_path / "config.txt"
    unsafe_file.write_text("github_pat_" + ("A" * 28), encoding="utf-8")
    assert runner._git_secret_paths_or_contents(tmp_path, ["config.txt"]) == ["config.txt"]

    for blocked in (".env", ".git/config", "secrets.json", "private/id_rsa"):
        with pytest.raises(ValueError):
            runner._safe_relative_path(blocked)


def test_git_runner_collects_only_bounded_text_files(tmp_path):
    (tmp_path / "README.md").write_text("# Repo\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("internal git metadata", encoding="utf-8")

    files = runner._collect_git_files(tmp_path)
    assert files == {
        "README.md": "# Repo\n",
        "src/main.py": "print('ok')\n",
    }


def test_backend_submits_a_bounded_persistent_git_job(tmp_path, monkeypatch):
    async def scenario():
        inbox = tmp_path / "inbox"
        outbox = tmp_path / "outbox"
        repositories = tmp_path / "repositories"
        inbox.mkdir()
        outbox.mkdir()
        repositories.mkdir()

        monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.sandbox.settings.sandbox_jobs_path", str(tmp_path))
        monkeypatch.setattr("app.sandbox.settings.sandbox_timeout_seconds", 1)

        product_id = "12345678-1234-5678-1234-567812345678"
        original_files = {"README.md": "# Git test\n", "app.py": "print('hello')\n"}

        async def fake_worker():
            for _ in range(100):
                jobs = list(inbox.glob("*.json"))
                if jobs:
                    request = json.loads(jobs[0].read_text(encoding="utf-8"))
                    assert request["repository_id"] == product_id
                    assert request["action"] == "git_status"
                    assert request["files"] == original_files
                    assert request["arguments"]["branch"] == "main"
                    (outbox / (request["id"] + ".json")).write_text(
                        json.dumps({
                            "job_id": request["id"],
                            "action": request["action"],
                            "status": "passed",
                            "exit_code": 0,
                            "stdout": "On branch main\nnothing to commit, working tree clean",
                            "stderr": "",
                            "branch": "main",
                            "duration_ms": 10,
                            "files": original_files,
                        }),
                        encoding="utf-8",
                    )
                    return
                await asyncio.sleep(0.02)
            raise AssertionError("Backend did not enqueue the Git job.")

        worker = asyncio.create_task(fake_worker())
        result = await run_product_git_operation(
            original_files,
            product_id,
            "git_status",
            {"branch": "main"},
        )
        await worker
        assert result["status"] == "passed"
        assert result["branch"] == "main"
        assert result["files"] == original_files
        assert list(inbox.iterdir()) == []
        assert list(outbox.iterdir()) == []

    asyncio.run(scenario())


def test_git_sandbox_is_disabled_outside_the_containerized_runtime(monkeypatch):
    monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", False)
    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(
            run_product_git_operation(
                {"README.md": "# Git"},
                "12345678-1234-5678-1234-567812345678",
                "git_init",
            )
        )
