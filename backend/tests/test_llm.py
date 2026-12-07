from app.llm import _safe_error, _user_content


def test_provider_error_redacts_common_api_key_formats():
    message = "Request failed for sk-abcdefghijklmnopqrstuvwxyz and key=AIza123456789012345678901234"
    safe = _safe_error(RuntimeError(message))
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in safe
    assert "AIza123456789012345678901234" not in safe
    assert "[REDACTED]" in safe


def test_collaboration_context_is_bounded():
    prompt = "Summarize this."
    context = [("Researcher", "x" * 60_000), ("Reviewer", "should not be included")]
    content = _user_content(prompt, context)
    assert len(content) < 49_000
    assert "truncated" in content
