import asyncio
import importlib.util
import json
import socket
from pathlib import Path

import pytest

from app.browser import (
    browser_audit_url,
    browser_operation_matches_task,
    open_public_browser_page,
    validate_browser_steps,
    validate_public_https_url,
)


ROOT = Path(__file__).resolve().parents[2]
EXECUTE_PATH = ROOT / "browser" / "execute.py"
SPEC = importlib.util.spec_from_file_location("ecosystem_browser_execute", EXECUTE_PATH)
assert SPEC is not None and SPEC.loader is not None
browser_execute = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(browser_execute)

PROXY_PATH = ROOT / "browser-proxy" / "worker.py"
PROXY_SPEC = importlib.util.spec_from_file_location("ecosystem_browser_proxy", PROXY_PATH)
assert PROXY_SPEC is not None and PROXY_SPEC.loader is not None
browser_proxy = importlib.util.module_from_spec(PROXY_SPEC)
PROXY_SPEC.loader.exec_module(browser_proxy)


def _public_dns(*args, **kwargs):
    return [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
    ]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "ftp://example.com/file",
        "https://localhost/",
        "https://service.local/",
        "https://127.0.0.1/",
        "https://10.0.0.5/",
        "https://192.168.1.1/",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/",
        "https://[fd00::1]/",
        "https://user:password@example.com/",
        "https://example.com:8443/",
        "https://example.com:80/",
    ],
)
def test_browser_rejects_non_public_or_unsafe_urls(url):
    with pytest.raises(ValueError):
        asyncio.run(validate_public_https_url(url))
    with pytest.raises(ValueError):
        browser_execute._parse_public_url(url)


def test_browser_accepts_only_standard_https_and_strips_fragments(monkeypatch):
    monkeypatch.setattr("app.browser.socket.getaddrinfo", _public_dns)
    url = asyncio.run(
        validate_public_https_url("https://Example.com/docs/start?q=agent#section")
    )
    assert url == "https://example.com/docs/start?q=agent"


def test_browser_rejects_mixed_public_and_private_dns_answers(monkeypatch):
    def mixed_dns(*args, **kwargs):
        return _public_dns() + [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.2.3.4", 443)),
        ]

    monkeypatch.setattr("app.browser.socket.getaddrinfo", mixed_dns)
    with pytest.raises(ValueError, match="private or non-public"):
        asyncio.run(validate_public_https_url("https://mixed.example/"))


def test_browser_allows_public_ip_literals_without_dns_lookup(monkeypatch):
    def unexpected_dns(*args, **kwargs):
        raise AssertionError("IP-literal validation must not perform DNS lookup.")

    monkeypatch.setattr("app.browser.socket.getaddrinfo", unexpected_dns)
    assert asyncio.run(validate_public_https_url("https://8.8.8.8/")) == "https://8.8.8.8/"


def test_browser_audit_url_redacts_query_strings_and_fragments():
    assert browser_audit_url(
        "https://example.com/private/path?access_token=secret#section"
    ) == "https://example.com/private/path"


def test_browser_intent_requires_a_public_page_read_request():
    assert browser_operation_matches_task("Please open the website and read its documentation.")
    assert browser_operation_matches_task("Visit this URL and inspect the page.")
    assert browser_operation_matches_task("Browse the public site and review the article.")
    assert browser_operation_matches_task("Click the Documentation link on the website and read the page.")
    assert browser_operation_matches_task("Click the Show details button on this public website.")
    assert browser_operation_matches_task("Use the browser to fill the public search field and inspect results.")
    assert not browser_operation_matches_task("Create a new website for my business.")
    assert not browser_operation_matches_task("Explain how browser automation works.")
    assert not browser_operation_matches_task("How does a web browser navigate pages?")
    assert not browser_operation_matches_task("What is computer use automation?")
    assert not browser_operation_matches_task("Do not browse the website; use only local files.")


def test_browser_steps_allow_only_bounded_read_only_ui_actions():
    steps = validate_browser_steps([
        {"action": "click_link", "text": "API Reference"},
        {"action": "click_button", "text": "Show details"},
        {"action": "fill_field", "label": "Search", "value": "authentication"},
        {"action": "scroll", "direction": "down", "pages": 2},
        {"action": "wait", "milliseconds": 500},
    ])
    assert [item["action"] for item in steps] == [
        "click_link", "click_button", "fill_field", "scroll", "wait"
    ]


@pytest.mark.parametrize(
    "steps",
    [
        [{"action": "submit_form"}],
        [{"action": "click_button", "text": "x" * 161}],
        [{"action": "run_script", "script": "fetch('/delete')"}],
        [{"action": "fill_field", "label": "Search", "value": "x" * 501}],
        [{"action": "scroll", "direction": "sideways", "pages": 1}],
        [{"action": "wait", "milliseconds": 10_000}],
        [{"action": "click_link", "text": "Next"}] * 7,
    ],
)
def test_browser_steps_reject_submission_scripts_and_out_of_bounds_actions(steps):
    with pytest.raises(ValueError):
        validate_browser_steps(steps)


def test_browser_worker_accepts_only_safe_standalone_buttons():
    assert browser_execute.validate_button_metadata({
        "tag": "button", "type": "button", "disabled": False,
        "visible": True, "inside_form": False,
    }) is None
    for metadata in (
        {"tag": "button", "type": "submit", "disabled": False, "visible": True, "inside_form": False},
        {"tag": "button", "type": "button", "disabled": False, "visible": True, "inside_form": True},
        {"tag": "button", "type": "button", "disabled": True, "visible": True, "inside_form": False},
        {"tag": "button", "type": "button", "disabled": False, "visible": False, "inside_form": False},
        {"tag": "div", "type": "button", "disabled": False, "visible": True, "inside_form": False},
    ):
        with pytest.raises(ValueError):
            browser_execute.validate_button_metadata(metadata)


def test_browser_worker_accepts_click_button_step_with_the_same_limits():
    assert browser_execute._validate_steps([
        {"action": "click_button", "text": "Expand section"}
    ]) == [{"action": "click_button", "text": "Expand section"}]
    with pytest.raises(ValueError):
        browser_execute._validate_steps([{"action": "click_button", "text": "x" * 161}])


def test_proxy_accepts_public_https_connect_authorities():
    assert browser_proxy.parse_connect_authority("example.com:443") == ("example.com", 443)
    assert browser_proxy.parse_connect_authority("[2606:4700:4700::1111]:443") == (
        "2606:4700:4700::1111", 443
    )


@pytest.mark.parametrize(
    "authority",
    [
        "localhost:443",
        "service.local:443",
        "127.0.0.1:443",
        "10.0.0.1:443",
        "169.254.169.254:443",
        "[::1]:443",
        "[fd00::1]:443",
        "example.com:80",
        "example.com:8443",
        "user@example.com:443",
        "example.com",
    ],
)
def test_proxy_rejects_private_or_non_https_connect_authorities(authority):
    with pytest.raises(ValueError):
        browser_proxy.parse_connect_authority(authority)


def test_proxy_resolves_and_pins_only_public_addresses(monkeypatch):
    monkeypatch.setattr(browser_proxy.socket, "getaddrinfo", _public_dns)
    addresses = asyncio.run(browser_proxy.resolve_public_addresses("example.com"))
    assert [item.compressed for item in addresses] == ["93.184.216.34"]

    def mixed_dns(*args, **kwargs):
        return _public_dns() + [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.4", 443)),
        ]

    monkeypatch.setattr(browser_proxy.socket, "getaddrinfo", mixed_dns)
    with pytest.raises(ValueError, match="private or non-public"):
        asyncio.run(browser_proxy.resolve_public_addresses("mixed.example"))


def test_browser_worker_uses_the_same_public_url_policy():
    for url in (
        "http://example.com",
        "https://127.0.0.1/",
        "https://169.254.169.254/",
        "https://admin.local/",
        "https://user:pass@example.com/",
        "https://example.com:9443/",
    ):
        with pytest.raises(ValueError):
            browser_execute._parse_public_url(url)


def test_backend_submits_bounded_browser_job_and_validates_result(tmp_path, monkeypatch):
    async def scenario():
        inbox = tmp_path / "inbox"
        outbox = tmp_path / "outbox"
        inbox.mkdir()
        outbox.mkdir()
        monkeypatch.setattr("app.browser.settings.browser_enabled", True)
        monkeypatch.setattr("app.browser.settings.browser_jobs_path", str(tmp_path))
        monkeypatch.setattr("app.browser.settings.browser_timeout_seconds", 25)
        monkeypatch.setattr("app.browser.socket.getaddrinfo", _public_dns)

        async def fake_worker():
            for _ in range(100):
                jobs = list(inbox.glob("*.json"))
                if jobs:
                    request = json.loads(jobs[0].read_text(encoding="utf-8"))
                    assert request["action"] == "open_public_page"
                    assert request["url"] == "https://example.com/docs"
                    assert request["timeout_seconds"] <= 25
                    assert request["max_text_chars"] == 5000
                    assert request["steps"] == [
                        {"action": "click_button", "text": "Show details"},
                        {"action": "scroll", "direction": "down", "pages": 1},
                    ]
                    (outbox / (request["id"] + ".json")).write_text(
                        json.dumps({
                            "job_id": request["id"],
                            "action": "open_public_page",
                            "status": "passed",
                            "title": "Example documentation",
                            "final_url": "https://example.com/docs",
                            "http_status": 200,
                            "text": "Rendered page text",
                            "links": [
                                {"text": "Next", "url": "https://example.com/docs/next"},
                                {"text": "Unsafe", "url": "https://127.0.0.1/admin"},
                            ],
                            "steps": [
                                {"action": "click_button", "status": "performed", "detail": "Clicked Show details."},
                                {"action": "scroll", "status": "performed", "detail": "Scrolled down."},
                            ],
                            "controls": [{"label": "Search", "type": "search", "tag": "input", "placeholder": "Search docs"}],
                            "duration_ms": 123,
                        }),
                        encoding="utf-8",
                    )
                    return
                await asyncio.sleep(0.02)
            raise AssertionError("Backend did not enqueue the browser job.")

        worker = asyncio.create_task(fake_worker())
        result = await open_public_browser_page(
            "https://example.com/docs",
            timeout_seconds=99,
            max_text_chars=5000,
            steps=[
                {"action": "click_button", "text": "Show details"},
                {"action": "scroll", "direction": "down", "pages": 1},
            ],
        )
        await worker
        assert result["status"] == "passed"
        assert result["title"] == "Example documentation"
        assert result["text"] == "Rendered page text"
        assert result["links"] == [
            {"text": "Next", "url": "https://example.com/docs/next"}
        ]
        assert [item["action"] for item in result["steps"]] == ["click_button", "scroll"]
        assert result["steps"][0]["status"] == "performed"
        assert result["controls"] == [
            {"label": "Search", "type": "search", "tag": "input", "placeholder": "Search docs"}
        ]
        assert list(inbox.iterdir()) == []
        assert list(outbox.iterdir()) == []

    asyncio.run(scenario())


def test_backend_rejects_browser_results_that_redirect_to_private_ips(tmp_path, monkeypatch):
    async def scenario():
        inbox = tmp_path / "inbox"
        outbox = tmp_path / "outbox"
        inbox.mkdir()
        outbox.mkdir()
        monkeypatch.setattr("app.browser.settings.browser_enabled", True)
        monkeypatch.setattr("app.browser.settings.browser_jobs_path", str(tmp_path))
        monkeypatch.setattr("app.browser.settings.browser_timeout_seconds", 25)
        monkeypatch.setattr("app.browser.socket.getaddrinfo", _public_dns)

        async def fake_worker():
            for _ in range(100):
                jobs = list(inbox.glob("*.json"))
                if jobs:
                    request = json.loads(jobs[0].read_text(encoding="utf-8"))
                    (outbox / (request["id"] + ".json")).write_text(
                        json.dumps({
                            "job_id": request["id"],
                            "action": "open_public_page",
                            "status": "passed",
                            "title": "Unsafe redirect",
                            "final_url": "https://127.0.0.1/admin",
                            "text": "blocked",
                            "links": [],
                        }),
                        encoding="utf-8",
                    )
                    return
                await asyncio.sleep(0.02)
            raise AssertionError("Backend did not enqueue the browser job.")

        worker = asyncio.create_task(fake_worker())
        with pytest.raises(ValueError):
            await open_public_browser_page("https://example.com/")
        await worker

    asyncio.run(scenario())


def test_browser_worker_queue_is_group_writable_but_child_is_not_in_that_group():
    source = (ROOT / "browser" / "worker.py").read_text(encoding="utf-8")
    assert "os.chown(JOBS, 0, 10001)" in source
    assert "JOBS.chmod(0o770)" in source
    assert "os.chown(directory, 0, 10001)" in source
    assert "directory.chmod(0o770)" in source
    assert "os.setgroups([])" in source
    assert "os.setgid(BROWSER_GID)" in source
    assert "os.setuid(BROWSER_UID)" in source


def test_browser_container_is_restricted_and_separate_from_code_sandbox():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    browser_section = compose.split("  browser:", 1)[1].split("  backend:", 1)[0]
    proxy_section = compose.split("  browser-proxy:", 1)[1].split("  browser:", 1)[0]
    sandbox_section = compose.split("  sandbox:", 1)[1].split("  browser-proxy:", 1)[0]

    assert "read_only: true" in browser_section
    assert 'user: "0:10001"' in browser_section
    assert "no-new-privileges:true" in browser_section
    assert "cap_drop:" in browser_section and "- ALL" in browser_section
    assert "CHOWN" in browser_section
    assert "SETUID" in browser_section and "SETGID" in browser_section
    assert "mem_limit: 1536m" in browser_section
    assert "pids_limit: 128" in browser_section
    assert "browser_jobs:/jobs" in browser_section
    assert "browser_private" in browser_section
    assert "browser-proxy:" in browser_section
    assert "read_only: true" in proxy_section
    assert 'user: "10001:10001"' in proxy_section
    assert "cap_drop:" in proxy_section and "- ALL" in proxy_section
    assert "browser_private:" in compose and "internal: true" in compose
    assert "browser_egress:" in compose
    assert "network_mode: none" in sandbox_section
    assert "browser_jobs:/jobs" not in sandbox_section
