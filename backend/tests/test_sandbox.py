import asyncio
import importlib.util
import json
import os
from pathlib import Path

import pytest

from app.products import product_check_matches_task
from app.sandbox import (
    SUPPORTED_GIT_ACTIONS,
    git_operation_matches_task,
    git_stage_all_matches_task,
    run_product_git_operation,
    run_product_powershell,
    run_product_sandbox,
    powershell_operation_matches_task,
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
    assert product_check_matches_task("Verify the generated report document.")
    assert product_check_matches_task("Validate the exported CSV dataset.")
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
        "__ai_ecosystem_task.ps1",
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

    script_path = tmp_path / "__ai_ecosystem_task.ps1"
    script_path.write_text("Write-Output 'PowerShell is ready'", encoding="utf-8")
    assert runner._command({"action": "powershell_run", "script": "Write-Output 'ok'"}, tmp_path) == [
        "/usr/bin/pwsh", "-NoLogo", "-NoProfile", "-NonInteractive",
        "-File", str(script_path),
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


def test_sandbox_runner_writes_product_files(tmp_path):
    files = {
        "main.py": "print('ok')",
        "src/util.py": "VALUE = 42",
    }

    runner._write_product_files(tmp_path, files)

    assert (tmp_path / "main.py").read_text(encoding="utf-8") == files["main.py"]
    assert (tmp_path / "src" / "util.py").read_text(encoding="utf-8") == files["src/util.py"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits are not portable to Windows")
def test_sandbox_runner_restricts_product_file_permissions(tmp_path):
    runner._write_product_files(
        tmp_path,
        {"main.py": "print('ok')", "src/util.py": "VALUE = 42"},
    )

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


def test_powerShell_intent_is_limited_to_direct_script_or_software_tasks():
    assert powershell_operation_matches_task("Use PowerShell to inspect the project files.")
    assert powershell_operation_matches_task("Run this .ps1 maintenance script.")
    assert powershell_operation_matches_task("Implement a new API endpoint in this software project.")
    assert not powershell_operation_matches_task("Explain what PowerShell is.")
    assert not powershell_operation_matches_task("Do not run PowerShell or execute scripts.")
    assert not powershell_operation_matches_task("Do not run this .ps1 maintenance script.")
    assert not powershell_operation_matches_task("Fix the project, but do not use PowerShell.")
    assert not powershell_operation_matches_task("Research the history of PowerShell.")


def test_powerShell_backend_submits_script_and_saves_validated_workspace_files(tmp_path, monkeypatch):
    async def scenario():
        inbox = tmp_path / "inbox"
        outbox = tmp_path / "outbox"
        inbox.mkdir()
        outbox.mkdir()
        monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.sandbox.settings.sandbox_jobs_path", str(tmp_path))
        monkeypatch.setattr("app.sandbox.settings.sandbox_timeout_seconds", 35)

        original_files = {"README.md": "# PowerShell workspace\\n"}
        updated_files = {
            "README.md": "# PowerShell workspace\\n",
            "scripts/created-by-agent.txt": "Created through PowerShell 7.\\n",
        }
        script = "New-Item -ItemType Directory -Force scripts | Out-Null"
        async def fake_worker():
            for _ in range(100):
                jobs = list(inbox.glob("*.json"))
                if jobs:
                    request = json.loads(jobs[0].read_text(encoding="utf-8"))
                    assert request["action"] == "powershell_run"
                    assert request["files"] == original_files
                    assert request["script"] == script
                    assert request["timeout_seconds"] <= 35
                    (outbox / (request["id"] + ".json")).write_text(
                        json.dumps({
                            "job_id": request["id"],
                            "action": request["action"],
                            "status": "passed",
                            "exit_code": 0,
                            "stdout": "Created through PowerShell 7.",
                            "stderr": "",
                            "duration_ms": 12,
                            "files": updated_files,
                        }),
                        encoding="utf-8",
                    )
                    return
                await asyncio.sleep(0.02)
            raise AssertionError("Backend did not enqueue the PowerShell job.")

        worker = asyncio.create_task(fake_worker())
        result = await run_product_powershell(original_files, script, timeout_seconds=30)
        await worker
        assert result["status"] == "passed"
        assert result["action"] == "powershell_run"
        assert result["files"] == updated_files
        assert result["stdout"] == "Created through PowerShell 7."
        assert list(inbox.iterdir()) == []
        assert list(outbox.iterdir()) == []

    asyncio.run(scenario())


def test_powerShell_script_size_is_bounded(monkeypatch):
    monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", True)
    with pytest.raises(ValueError, match="32 KB"):
        asyncio.run(run_product_powershell({"README.md": "# Test"}, "x" * 32_001))


def test_sandbox_is_disabled_outside_the_containerized_runtime(monkeypatch):
    monkeypatch.setattr("app.sandbox.settings.sandbox_enabled", False)

    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(
            run_product_sandbox({"main.py": "print('hello')"}, "python_compile")
        )



def test_compose_sandbox_is_networkless_and_drops_host_privileges():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    sandbox_section = compose.split("  sandbox:\n", 1)[1].split("\n  browser-proxy:\n", 1)[0]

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



def test_git_operation_intent_automates_routine_local_work_only_for_coding_tasks():
    coding_task = "Implement a search feature in this backend application and verify it with tests."
    for action in ("git_init", "git_branch_create", "git_branch_switch", "git_add", "git_commit"):
        assert git_operation_matches_task(coding_task, action), action

    assert not git_operation_matches_task(
        coding_task + " Do not create a new branch; stay on the current branch.",
        "git_branch_create",
    )
    assert not git_operation_matches_task(
        coding_task + " Leave all changes uncommitted.",
        "git_commit",
    )
    assert not git_operation_matches_task(
        coding_task + " Do not stage any files.",
        "git_add",
    )
    assert not git_operation_matches_task(
        "Explain how to build a website with Git.",
        "git_commit",
    )


def test_git_advanced_history_operations_require_direct_authorisation():
    coding_task = "Implement a search feature in this backend application."
    advanced = (
        "git_merge", "git_rebase", "git_cherry_pick", "git_revert",
        "git_stash_push", "git_stash_apply", "git_tag_create",
    )
    for action in advanced:
        assert not git_operation_matches_task(coding_task, action), action

    assert git_operation_matches_task("Please merge the feature branch.", "git_merge")
    assert git_operation_matches_task("Please rebase feature/search onto main.", "git_rebase")
    assert git_operation_matches_task(
        "Please cherry-pick commit abcdef0123456789.", "git_cherry_pick"
    )
    assert git_operation_matches_task(
        "Please revert commit abcdef0123456789.", "git_revert"
    )
    assert git_operation_matches_task("Please stash the current changes.", "git_stash_push")
    assert git_operation_matches_task("Please apply the stash.", "git_stash_apply")
    assert git_operation_matches_task("Please stage all files in the product.", "git_add")
    assert git_operation_matches_task("Please create tag v1.2.0.", "git_tag_create")
    assert git_operation_matches_task(
        "Please rebase feature/search onto main.", "git_rebase_continue"
    )
    assert git_operation_matches_task(
        "Please cherry-pick commit abcdef0123456789.", "git_cherry_pick_continue"
    )
    assert git_operation_matches_task(
        "Please revert commit abcdef0123456789.", "git_revert_continue"
    )
    assert not git_operation_matches_task(
        "Do not rebase feature/search onto main.", "git_rebase"
    )


def test_git_read_only_inspection_is_available_automatically():
    for action in (
        "git_status", "git_branches", "git_log", "git_diff",
        "git_show", "git_tags", "git_stash_list",
    ):
        assert git_operation_matches_task("Implement a feature.", action), action


def test_git_stage_all_requires_an_explicit_user_request():
    assert git_stage_all_matches_task("Please stage all files in this workspace.")
    assert git_stage_all_matches_task("Add all changed files to Git.")
    assert not git_stage_all_matches_task(
        "Implement a feature and commit the changes after tests."
    )
    assert not git_stage_all_matches_task("Stage only src/main.py.")


def test_git_runner_has_a_fixed_allowlist_and_secret_scanning(tmp_path):
    assert runner.GIT_ACTIONS == SUPPORTED_GIT_ACTIONS
    assert runner.GIT_ACTIONS == {
        "git_init", "git_status", "git_branches", "git_branch_create",
        "git_branch_switch", "git_add", "git_unstage", "git_commit",
        "git_log", "git_diff", "git_show", "git_merge", "git_merge_abort",
        "git_rebase", "git_rebase_continue", "git_rebase_abort",
        "git_cherry_pick", "git_cherry_pick_continue", "git_cherry_pick_abort",
        "git_revert", "git_revert_continue", "git_revert_abort",
        "git_stash_push", "git_stash_list", "git_stash_apply",
        "git_tags", "git_tag_create",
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


def test_git_revision_and_stash_inputs_reject_option_injection():
    assert runner._validate_revision_input("a" * 40) == "a" * 40
    assert runner._validate_revision_input("HEAD", allow_head=True) == "HEAD"
    assert runner._validate_revision_input("HEAD~2", allow_head=True) == "HEAD~2"
    assert runner._validate_stash_reference("stash@{0}") == "stash@{0}"

    for revision in ("--help", "HEAD; rm -rf /", "../HEAD", "main", "HEAD~0"):
        with pytest.raises(ValueError):
            runner._validate_revision_input(revision, allow_head=True)
    for stash_ref in ("--help", "stash@{0}; echo bad", "stash@{-1}", "stash@{abc}"):
        with pytest.raises(ValueError):
            runner._validate_stash_reference(stash_ref)


def test_git_runner_collects_only_bounded_text_files(tmp_path):
    (tmp_path / "README.md").write_bytes(b"# Repo\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_bytes(b"print('ok')\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_bytes(b"internal git metadata")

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



def test_html_check_passes_when_local_pages_and_assets_exist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(
        """<!doctype html>
<html><head><title>Home</title>
<link rel="stylesheet" href="assets/site.css">
<script src="assets/app.js"></script></head>
<body><img src="assets/logo.svg" alt="Brand">
<a href="about.html">About</a></body></html>""",
        encoding="utf-8",
    )
    (tmp_path / "about.html").write_text(
        "<!doctype html><html><head><title>About</title></head><body></body></html>",
        encoding="utf-8",
    )
    for asset in ("site.css", "app.js", "logo.svg"):
        (tmp_path / "assets" / asset).write_text("/* local asset */", encoding="utf-8")

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "passed"
    assert result["exit_code"] == 0
    assert "Checked 2 HTML document(s)" in result["stdout"]
    assert "4 local reference(s)" in result["stdout"]
    assert result["stderr"] == ""


def test_html_check_reports_duplicate_ids_missing_assets_and_accessibility_warnings(tmp_path):
    (tmp_path / "index.html").write_text(
        """<html><body>
<div id="repeated"></div><section id="repeated"></section>
<img src="assets/missing.svg">
<script src="app.js"></script>
</body></html>""",
        encoding="utf-8",
    )

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "failed"
    assert result["exit_code"] == 1
    assert "duplicate element id 'repeated'" in result["stderr"]
    assert "missing local src target 'assets/missing.svg'" in result["stderr"]
    assert "missing a document <title>" in result["stderr"]
    assert "image(s) missing an alt attribute" in result["stderr"]
    assert "missing <!doctype html>" in result["stderr"]


def test_html_check_rejects_local_reference_that_escapes_workspace(tmp_path):
    (tmp_path / "index.html").write_text(
        '<!doctype html><html><head><title>Safe</title></head><body><script src="../../outside.js"></script></body></html>',
        encoding="utf-8",
    )

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "escapes the product workspace" in result["stderr"]


def test_html_check_supports_one_document_and_rejects_invalid_paths(tmp_path):
    (tmp_path / "index.html").write_text(
        "<!doctype html><html><head><title>Home</title></head></html>",
        encoding="utf-8",
    )
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "page.htm").write_text(
        "<!doctype html><html><head><title>Nested</title></head></html>",
        encoding="utf-8",
    )

    selected = runner._html_check_job(tmp_path, "nested/page.htm")
    assert selected["status"] == "passed"
    assert "Checked 1 HTML document(s)" in selected["stdout"]

    with pytest.raises(ValueError, match="at least one"):
        runner._html_check_job(tmp_path / "missing")
    with pytest.raises(ValueError, match="\\.html or \\.htm"):
        runner._html_check_job(tmp_path, "README.md")


def test_html_check_is_a_supported_backend_sandbox_action():
    from app.sandbox import SUPPORTED_ACTIONS

    assert "html_check" in SUPPORTED_ACTIONS



def test_html_check_validates_local_download_links_and_reports_missing_files(tmp_path):
    (tmp_path / "index.html").write_text(
        """<!doctype html><html><head><title>Downloads</title></head><body>
<a href="guide.pdf">Download guide</a>
<a href="missing-report.pdf">Missing report</a>
</body></html>""",
        encoding="utf-8",
    )
    (tmp_path / "guide.pdf").write_bytes(b"%PDF-1.4")

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "missing local href target 'missing-report.pdf'" in result["stderr"]
    assert "missing local href target 'guide.pdf'" not in result["stderr"]


def test_html_check_validates_same_page_and_cross_page_anchor_fragments(tmp_path):
    (tmp_path / "index.html").write_text(
        """<!doctype html><html><head><title>Home</title></head><body>
<section id="intro"></section>
<a href="#intro">Same page</a>
<a href="#not-present">Broken same-page link</a>
<a href="about.html#details">Cross-page link</a>
<a href="about.html#missing">Broken cross-page link</a>
</body></html>""",
        encoding="utf-8",
    )
    (tmp_path / "about.html").write_text(
        """<!doctype html><html><head><title>About</title></head><body>
<a name="details"></a>
</body></html>""",
        encoding="utf-8",
    )

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "missing local fragment target #not-present" in result["stderr"]
    assert "about.html' is missing fragment target #missing" in result["stderr"]
    assert "about.html' is missing fragment target #details" not in result["stderr"]


def test_html_check_validates_query_plus_fragment_against_current_page(tmp_path):
    (tmp_path / "index.html").write_text(
        """<!doctype html><html><head><title>Home</title></head><body>
<section id="results"></section>
<a href="?sort=recent#results">Results</a>
<a href="?sort=recent#absent">Missing</a>
</body></html>""",
        encoding="utf-8",
    )

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "missing local fragment target #absent" in result["stderr"]
    assert "missing local fragment target #results" not in result["stderr"]



def test_html_check_follows_local_css_imports_and_asset_references(tmp_path):
    (tmp_path / "assets" / "nested").mkdir(parents=True)
    (tmp_path / "images").mkdir()
    (tmp_path / "index.html").write_text(
        """<!doctype html><html><head><title>Site</title>
<link rel="stylesheet" href="assets/site.css">
</head><body></body></html>""",
        encoding="utf-8",
    )
    (tmp_path / "assets" / "site.css").write_text(
        """/* url("missing-comment.png") */
@import "nested/theme.css";
.hero { background: url("../images/hero.webp"); }
.logo { mask: url("../missing-logo.svg"); }
.remote { background: url("https://cdn.example.test/site.png"); }
.inline { background: url("data:image/svg+xml,%3Csvg%3E"); }
""",
        encoding="utf-8",
    )
    (tmp_path / "assets" / "nested" / "theme.css").write_text(
        """@import url("colors.css");
@font-face { src: url("../../../outside-font.woff2"); }
""",
        encoding="utf-8",
    )
    (tmp_path / "assets" / "nested" / "colors.css").write_text(
        """.texture { background: url("../../images/texture.png"); }
@import "../site.css";
""",
        encoding="utf-8",
    )
    (tmp_path / "images" / "hero.webp").write_bytes(b"image")
    (tmp_path / "images" / "texture.png").write_bytes(b"image")

    result = runner._html_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "missing local CSS target '../missing-logo.svg'" in result["stderr"]
    assert "local CSS reference escapes the product workspace" in result["stderr"]
    assert "missing-comment.png" not in result["stderr"]
    assert "cdn.example.test" not in result["stderr"]
    assert "data:image" not in result["stderr"]
    assert "missing local CSS target '../images/hero.webp'" not in result["stderr"]
    assert "missing local CSS target '../../images/texture.png'" not in result["stderr"]



def test_node_dependency_check_resolves_static_dynamic_and_commonjs_local_imports(tmp_path):
    (tmp_path / "src" / "utils").mkdir(parents=True)
    (tmp_path / "components").mkdir()
    (tmp_path / "src" / "main.ts").write_text(
        """// import './missing-comment.js'
import React from "react";
import type { Theme } from "./theme";
export { format } from "./utils/index.js";
const lazy = import("../components/Lazy");
const config = require("./config");
const example = "require('./missing-string.js')";
""",
        encoding="utf-8",
    )
    (tmp_path / "src" / "theme.ts").write_text("export type Theme = string;", encoding="utf-8")
    (tmp_path / "src" / "utils" / "index.js").write_text("export const format = value => value;", encoding="utf-8")
    (tmp_path / "components" / "Lazy.tsx").write_text("export default function Lazy() { return null; }", encoding="utf-8")
    (tmp_path / "src" / "config.json").write_text('{"mode":"test"}', encoding="utf-8")

    result = runner._node_dependency_check_job(tmp_path)

    assert result["status"] == "passed"
    assert "4 local module reference(s)" in result["stdout"]
    assert "missing-comment.js" not in result["stderr"]
    assert "missing-string.js" not in result["stderr"]


def test_node_dependency_check_reports_missing_modules_and_workspace_escapes(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.js").write_text(
        """import "./missing.js";
const outside = require("../../outside.js");
import React from "react";
import Alias from "@/components/Alias";
""",
        encoding="utf-8",
    )

    result = runner._node_dependency_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "missing local module target './missing.js'" in result["stderr"]
    assert "escapes the product workspace" in result["stderr"]
    assert "react" not in result["stderr"]
    assert "@/components/Alias" not in result["stderr"]


def test_node_dependency_check_supports_selected_files_and_rejects_invalid_paths(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.ts").write_text('import "./module";', encoding="utf-8")
    (tmp_path / "src" / "module.ts").write_text("export const value = 1;", encoding="utf-8")

    result = runner._node_dependency_check_job(tmp_path, "src/main.ts")
    assert result["status"] == "passed"
    assert "1 JavaScript/TypeScript source file(s)" in result["stdout"]

    with pytest.raises(ValueError, match="JavaScript or TypeScript"):
        runner._node_dependency_check_job(tmp_path, "README.md")

    with pytest.raises(ValueError, match="does not exist"):
        runner._node_dependency_check_job(tmp_path, "src/missing.ts")


def test_node_dependency_check_is_a_supported_backend_sandbox_action():
    from app.sandbox import SUPPORTED_ACTIONS

    assert "node_dependency_check" in SUPPORTED_ACTIONS
    assert "node_dependency_check" in runner.ACTIONS



def test_openapi_check_validates_json_openapi_32_and_31_documents(tmp_path):
    document = {
        "openapi": "3.2.1",
        "info": {"title": "Inventory API", "version": "1.0.0"},
        "paths": {
            "/items/{itemId}": {
                "get": {
                    "operationId": "getItem",
                    "parameters": [
                        {"name": "itemId", "in": "path", "required": True, "schema": {"type": "string"}}
                    ],
                    "responses": {"200": {"description": "Item returned"}},
                }
            },
            "/search": {
                "query": {
                    "operationId": "searchItems",
                    "responses": {"200": {"description": "Search results"}},
                }
            },
        },
        "components": {
            "securitySchemes": {
                "BearerAuth": {"type": "http", "scheme": "bearer"}
            }
        },
    }
    (tmp_path / "openapi.json").write_text(json.dumps(document), encoding="utf-8")

    result = runner._openapi_check_job(tmp_path, "openapi.json")

    assert result["status"] == "passed"
    assert "2 operation(s)" in result["stdout"]
    assert "0 error(s)" in result["stdout"]

    document["openapi"] = "3.1.2"
    document["paths"] = {"/items": {"get": {"responses": {"200": {"description": "OK"}}}}}
    (tmp_path / "openapi-31.json").write_text(json.dumps(document), encoding="utf-8")
    assert runner._openapi_check_job(tmp_path, "openapi-31.json")["status"] == "passed"


def test_openapi_check_validates_yaml_and_local_external_references(tmp_path):
    (tmp_path / "schemas").mkdir()
    (tmp_path / "schemas" / "common.yaml").write_text(
        """components:
  schemas:
    Item:
      type: object
      properties:
        name:
          type: string
""",
        encoding="utf-8",
    )
    (tmp_path / "openapi.yaml").write_text(
        """openapi: 3.2.1
info:
  title: Catalog API
  version: 2.0.0
paths:
  /items:
    get:
      operationId: listItems
      responses:
        '200':
          description: Items
          content:
            application/json:
              schema:
                $ref: './schemas/common.yaml#/components/schemas/Item'
components:
  schemas:
    LocalItem:
      type: object
""",
        encoding="utf-8",
    )

    result = runner._openapi_check_job(tmp_path, "openapi.yaml")

    assert result["status"] == "passed"
    assert "1 $ref value(s)" in result["stdout"]


def test_openapi_check_reports_structural_errors_and_duplicate_operation_ids(tmp_path):
    document = {
        "openapi": "3.1.0",
        "info": {"title": "", "version": "1"},
        "paths": {
            "items": {
                "get": {"operationId": "invalidPath", "responses": {}}
            },
            "/items": {
                "post": {
                    "operationId": "same",
                    "parameters": [{"name": "itemId", "in": "path", "schema": {"type": "string"}}],
                    "responses": {"200": {}},
                }
            },
            "/items/alternate": {
                "get": {"operationId": "same", "responses": {"200": {"description": "OK"}}}
            },
            "/empty-responses": {
                "get": {"responses": {}}
            },
        },
    }
    (tmp_path / "invalid.json").write_text(json.dumps(document), encoding="utf-8")

    result = runner._openapi_check_job(tmp_path, "invalid.json")

    assert result["status"] == "failed"
    assert "info.title must be a non-empty string" in result["stderr"]
    assert "must start with '/'" in result["stderr"]
    assert "duplicate operationId 'same'" in result["stderr"]
    assert "must define a non-empty responses object" in result["stderr"]
    assert "must set required: true" in result["stderr"]


def test_openapi_check_reports_broken_refs_and_workspace_escapes(tmp_path):
    document = {
        "openapi": "3.0.4",
        "info": {"title": "API", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Missing"}
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {"schemas": {"Other": {"type": "string"}}},
        "x-broken-file-ref": {"$ref": "./missing-schema.yaml#/Item"},
        "x-outside-ref": {"$ref": "../../outside.yaml#/Item"},
    }
    (tmp_path / "openapi.json").write_text(json.dumps(document), encoding="utf-8")

    result = runner._openapi_check_job(tmp_path, "openapi.json")

    assert result["status"] == "failed"
    assert "missing JSON Pointer target #/components/schemas/Missing" in result["stderr"]
    assert "missing local $ref target './missing-schema.yaml'" in result["stderr"]
    assert "local $ref escapes the product workspace" in result["stderr"]


def test_openapi_check_rejects_duplicate_yaml_keys_and_invalid_document_paths(tmp_path):
    (tmp_path / "duplicate.yaml").write_text(
        """openapi: 3.1.0
openapi: 3.2.1
info:
  title: Duplicate
  version: 1
paths: {}
""",
        encoding="utf-8",
    )
    parse_result = runner._openapi_check_job(tmp_path, "duplicate.yaml")
    assert parse_result["status"] == "failed"
    assert "duplicate YAML mapping key 'openapi'" in parse_result["stderr"]

    with pytest.raises(ValueError, match="relative .json"):
        runner._openapi_check_job(tmp_path)

    with pytest.raises(ValueError, match="JSON or YAML"):
        runner._openapi_check_job(tmp_path, "README.md")

    with pytest.raises(ValueError, match="does not exist"):
        runner._openapi_check_job(tmp_path, "missing.json")


def test_openapi_check_is_a_supported_backend_sandbox_action():
    from app.sandbox import SUPPORTED_ACTIONS

    assert "openapi_check" in SUPPORTED_ACTIONS
    assert "openapi_check" in runner.ACTIONS



def test_document_check_validates_markdown_csv_json_yaml_xml_toml_and_ini(tmp_path):
    (tmp_path / "README.md").write_text(
        "# Deliverable\n\nA useful document.\n\n~~~python\nprint('ok')\n~~~\n",
        encoding="utf-8",
    )
    (tmp_path / "items.csv").write_text(
        'id,name,note\n1,Widget,"contains, comma"\n2,Gadget,plain\n',
        encoding="utf-8",
    )
    (tmp_path / "settings.json").write_text('{"enabled": true, "count": 2}', encoding="utf-8")
    (tmp_path / "settings.yaml").write_text(
        "enabled: true\ncount: 2\n",
        encoding="utf-8",
    )
    (tmp_path / "document.xml").write_text(
        '<?xml version="1.0"?><root><item id="1"/></root>',
        encoding="utf-8",
    )
    (tmp_path / "settings.toml").write_text(
        '[app]\nenabled = true\ncount = 2\n',
        encoding="utf-8",
    )
    (tmp_path / "settings.ini").write_text(
        "[app]\nenabled = true\ncount = 2\n",
        encoding="utf-8",
    )

    result = runner._document_check_job(tmp_path)

    assert result["status"] == "passed"
    assert "7 document(s)" in result["stdout"]
    assert "2 CSV/TSV data row(s)" in result["stdout"]


def test_document_check_reports_markdown_fence_and_heading_problems(tmp_path):
    (tmp_path / "guide.md").write_text(
        "# Guide\n\n### Skipped section\n\n~~~python\nprint('unfinished')\n",
        encoding="utf-8",
    )

    result = runner._document_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "unclosed Markdown code fence" in result["stderr"]
    assert "heading level jumps from H1 to H3" in result["stderr"]


def test_document_check_reports_csv_header_and_row_shape_problems(tmp_path):
    (tmp_path / "data.csv").write_text(
        "id,name,NAME\n1,Widget\n2,Gadget,extra,value\n",
        encoding="utf-8",
    )

    result = runner._document_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "duplicate header column 'NAME'" in result["stderr"]
    assert "expected 3 field(s), found 2" in result["stderr"]
    assert "expected 3 field(s), found 4" in result["stderr"]


def test_document_check_rejects_duplicate_json_yaml_keys_and_unsafe_xml(tmp_path):
    (tmp_path / "duplicate.json").write_text(
        '{"name": "first", "name": "second"}',
        encoding="utf-8",
    )
    (tmp_path / "duplicate.yaml").write_text(
        "name: first\nname: second\n",
        encoding="utf-8",
    )
    (tmp_path / "unsafe.xml").write_text(
        '<!DOCTYPE root [<!ENTITY x "expanded">]><root>&x;</root>',
        encoding="utf-8",
    )

    result = runner._document_check_job(tmp_path)

    assert result["status"] == "failed"
    assert "duplicate JSON object key 'name'" in result["stderr"]
    assert "duplicate YAML mapping key 'name'" in result["stderr"]
    assert "DTD and entity declarations are not allowed" in result["stderr"]


def test_document_check_supports_selected_files_and_rejects_invalid_paths(tmp_path):
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "summary.md").write_text("# Summary\n\nDone.\n", encoding="utf-8")
    (tmp_path / "other.txt").write_text("Another document.\n", encoding="utf-8")

    selected = runner._document_check_job(tmp_path, "reports/summary.md")
    assert selected["status"] == "passed"
    assert "Checked 1 document(s)" in selected["stdout"]

    with pytest.raises(ValueError, match="supported text-document extension"):
        runner._document_check_job(tmp_path, "README.pdf")
    with pytest.raises(ValueError, match="does not exist"):
        runner._document_check_job(tmp_path, "missing.md")
    with pytest.raises(ValueError, match="at least one"):
        runner._document_check_job(tmp_path / "empty")


def test_document_check_is_a_supported_backend_and_runner_sandbox_action():
    from app.sandbox import SUPPORTED_ACTIONS

    assert "document_check" in SUPPORTED_ACTIONS
    assert "document_check" in runner.ACTIONS



def test_api_smoke_test_runs_a_local_python_api_and_checks_json_and_headers(tmp_path):
    (tmp_path / "app.py").write_text(
        """import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def _reply(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._reply({"ok": True, "service": "catalog"})
        return self._reply({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        return self._reply({"received": payload, "saved": True}, 201)

HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
""",
        encoding="utf-8",
    )
    (tmp_path / "openapi.json").write_text(
        json.dumps({
            "openapi": "3.1.0",
            "info": {"title": "Catalog API", "version": "1.0"},
            "paths": {
                "/health": {"get": {"responses": {"200": {
                    "description": "Healthy",
                    "content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/Health"}
                    }},
                }}}},
                "/items": {"post": {
                    "requestBody": {"$ref": "#/components/requestBodies/CreateItem"},
                    "responses": {"201": {"$ref": "#/components/responses/Created"}},
                }},
                "/missing": {"get": {"responses": {"404": {"description": "Missing"}}}},
            },
            "components": {
                "schemas": {
                    "Health": {
                        "type": "object",
                        "required": ["ok", "service"],
                        "properties": {"ok": {"type": "boolean"}, "service": {"type": "string"}},
                    },
                    "Item": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {"name": {"type": "string"}},
                    },
                    "CreatedItem": {
                        "type": "object",
                        "required": ["received", "saved"],
                        "properties": {
                            "received": {"$ref": "#/components/schemas/Item"},
                            "saved": {"type": "boolean"},
                        },
                    },
                },
                "requestBodies": {
                    "CreateItem": {
                        "required": True,
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Item"}
                        }},
                    }
                },
                "responses": {
                    "Created": {
                        "description": "Created",
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/CreatedItem"}
                        }},
                    }
                },
            },
        }),
        encoding="utf-8",
    )
    (tmp_path / "api-tests.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "openapi_document": "openapi.json",
            "startup_timeout_seconds": 5,
            "cases": [
                {
                    "name": "health",
                    "method": "GET",
                    "path": "/health",
                    "expected_status": 200,
                    "expected_json": {"ok": True, "service": "catalog"},
                    "expected_headers": {"Content-Type": "application/json"},
                },
                {
                    "name": "create item",
                    "method": "POST",
                    "path": "/items",
                    "json": {"name": "Widget"},
                    "expected_status": 201,
                    "expected_json": {"received": {"name": "Widget"}, "saved": True},
                },
                {
                    "name": "missing route",
                    "method": "GET",
                    "path": "/missing",
                    "expected_status": 404,
                    "expected_text_contains": "not found",
                },
            ],
        }),
        encoding="utf-8",
    )

    result = asyncio.run(runner._api_smoke_test_job(tmp_path, "api-tests.json"))

    assert result["status"] == "passed"
    assert "3 local API case(s): 3 passed, 0 error(s)" in result["stdout"]
    assert result["duration_ms"] >= 0


def test_api_smoke_test_reports_contract_mismatches_without_hiding_other_cases(tmp_path):
    (tmp_path / "app.py").write_text(
        """import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "ready"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
""",
        encoding="utf-8",
    )
    (tmp_path / "api-tests.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "cases": [
                {"name": "wrong status", "path": "/health", "expected_status": 201},
                {
                    "name": "wrong JSON",
                    "path": "/health",
                    "expected_status": 200,
                    "expected_json": {"status": "missing"},
                },
            ],
        }),
        encoding="utf-8",
    )

    result = asyncio.run(runner._api_smoke_test_job(tmp_path, "api-tests.json"))

    assert result["status"] == "failed"
    assert "wrong status: expected HTTP 201, received 200" in result["stderr"]
    assert "wrong JSON: JSON response did not match expected_json" in result["stderr"]


def test_api_smoke_test_rejects_external_paths_and_invalid_manifests(tmp_path):
    (tmp_path / "app.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "bad.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "cases": [{"path": "//example.com/health"}],
        }),
        encoding="utf-8",
    )
    external = asyncio.run(runner._api_smoke_test_job(tmp_path, "bad.json"))
    assert external["status"] == "rejected"
    assert "stay on the local API" in external["stderr"]

    (tmp_path / "remote.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "cases": [{"path": "//example.com/health"}],
        }),
        encoding="utf-8",
    )
    remote = asyncio.run(runner._api_smoke_test_job(tmp_path, "remote.json"))
    assert remote["status"] == "rejected"

    with pytest.raises(ValueError):
        asyncio.run(runner._api_smoke_test_job(tmp_path, "../outside.json"))


def test_api_smoke_test_is_registered_in_backend_and_runner():
    from app.sandbox import SUPPORTED_ACTIONS

    assert "api_smoke_test" in SUPPORTED_ACTIONS
    assert "api_smoke_test" in runner.ACTIONS



def test_api_smoke_test_cross_checks_openapi_paths_methods_and_status_codes(tmp_path):
    (tmp_path / "app.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "openapi.json").write_text(
        json.dumps({
            "openapi": "3.1.0",
            "info": {"title": "Catalog API", "version": "1.0"},
            "paths": {
                "/health": {
                    "get": {
                        "responses": {
                            "200": {"description": "Healthy"},
                        }
                    }
                }
            },
        }),
        encoding="utf-8",
    )
    (tmp_path / "api-tests.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "openapi_document": "openapi.json",
            "cases": [
                {
                    "name": "undocumented method",
                    "method": "DELETE",
                    "path": "/health",
                    "expected_status": 204,
                },
                {
                    "name": "undocumented path",
                    "method": "GET",
                    "path": "/items",
                    "expected_status": 200,
                },
                {
                    "name": "undocumented success status",
                    "method": "GET",
                    "path": "/health",
                    "expected_status": 201,
                },
            ],
        }),
        encoding="utf-8",
    )

    result = asyncio.run(runner._api_smoke_test_job(tmp_path, "api-tests.json"))

    assert result["status"] == "failed"
    assert "undocumented method: HTTP DELETE is not declared" in result["stderr"]
    assert "undocumented path: path '/items' is not declared" in result["stderr"]
    assert "undocumented success status: expected HTTP 201 is not declared" in result["stderr"]




def test_api_smoke_test_validates_request_and_response_json_schemas(tmp_path):
    (tmp_path / "app.py").write_text(
        """import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        json.loads(self.rfile.read(length))
        body = json.dumps({"id": "not-an-integer"}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
""",
        encoding="utf-8",
    )
    (tmp_path / "openapi.json").write_text(
        json.dumps({
            "openapi": "3.1.0",
            "info": {"title": "Catalog API", "version": "1.0"},
            "paths": {
                "/items": {
                    "post": {
                        "requestBody": {"$ref": "#/components/requestBodies/CreateItem"},
                        "responses": {"201": {"$ref": "#/components/responses/Created"}},
                    }
                }
            },
            "components": {
                "schemas": {
                    "CreateItem": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {"name": {"type": "string"}},
                    },
                    "CreatedItem": {
                        "type": "object",
                        "required": ["id"],
                        "properties": {"id": {"type": "integer"}},
                    },
                },
                "requestBodies": {
                    "CreateItem": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/CreateItem"}
                            }
                        },
                    }
                },
                "responses": {
                    "Created": {
                        "description": "Created",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/CreatedItem"}
                            }
                        },
                    }
                },
            },
        }),
        encoding="utf-8",
    )
    (tmp_path / "api-tests.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "openapi_document": "openapi.json",
            "startup_timeout_seconds": 5,
            "cases": [{
                "name": "bad create item",
                "method": "POST",
                "path": "/items",
                "json": {"name": 17},
                "expected_status": 201,
            }],
        }),
        encoding="utf-8",
    )

    result = asyncio.run(runner._api_smoke_test_job(tmp_path, "api-tests.json"))

    assert result["status"] == "failed"
    assert "bad create item request body at $.name" in result["stderr"]
    assert "bad create item response body at $.id" in result["stderr"]
    assert "OpenAPI schema validations: 1 request and 1 response" in result["stdout"]


def test_api_smoke_test_rejects_remote_schema_references_before_starting_api(tmp_path):
    (tmp_path / "app.py").write_text("raise RuntimeError('must not start')\n", encoding="utf-8")
    (tmp_path / "openapi.json").write_text(
        json.dumps({
            "openapi": "3.1.0",
            "info": {"title": "Remote Ref API", "version": "1.0"},
            "paths": {
                "/items": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "OK",
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": "https://schemas.invalid/item.json"}
                                    }
                                },
                            }
                        }
                    }
                }
            },
        }),
        encoding="utf-8",
    )
    (tmp_path / "api-tests.json").write_text(
        json.dumps({
            "runtime": "python",
            "entrypoint": "app.py",
            "openapi_document": "openapi.json",
            "cases": [{"name": "remote schema", "path": "/items", "expected_status": 200}],
        }),
        encoding="utf-8",
    )

    result = asyncio.run(runner._api_smoke_test_job(tmp_path, "api-tests.json"))

    assert result["status"] == "failed"
    assert "external $ref values are disabled" in result["stderr"]
    assert "must not start" not in result["stderr"]


def test_api_smoke_test_applies_openapi_30_nullable_schema_semantics():
    document = {
        "openapi": "3.0.3",
        "info": {"title": "Nullable API", "version": "1.0"},
        "paths": {},
    }
    document["components"] = {
        "schemas": {
            "NullableText": {"type": "string", "nullable": True},
        }
    }
    schema = {"type": "string", "nullable": True}
    referenced_schema = {"$ref": "#/components/schemas/NullableText"}

    assert runner._api_validate_schema_value(document, schema, None, "nullable field") == []
    assert runner._api_validate_schema_value(document, schema, 42, "nullable field")
    assert runner._api_validate_schema_value(
        document, referenced_schema, None, "referenced nullable field"
    ) == []
    assert runner._api_validate_schema_value(
        document, referenced_schema, 42, "referenced nullable field"
    )



def test_api_schema_validator_resolves_local_component_references_without_network():
    document = {
        "openapi": "3.1.0",
        "info": {"title": "Registry API", "version": "1.0"},
        "components": {
            "schemas": {
                "Envelope": {
                    "type": "object",
                    "required": ["item"],
                    "properties": {"item": {"$ref": "#/components/schemas/Item"}},
                },
                "Item": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {"id": {"type": "integer"}},
                },
            }
        },
    }

    assert runner._api_validate_schema_value(
        document,
        {"$ref": "#/components/schemas/Envelope"},
        {"item": {"id": 7}},
        "valid local ref",
    ) == []
    assert runner._api_validate_schema_value(
        document,
        {"$ref": "#/components/schemas/Envelope"},
        {"item": {"id": "wrong"}},
        "invalid local ref",
    )


