import asyncio
import json

import httpx

from app.web_research import TavilyWebSearch


def test_tavily_search_returns_extracted_source_content_and_metadata():
    captured = {}

    async def handler(request: httpx.Request):
        captured["authorization"] = request.headers.get("Authorization")
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Official report",
                        "url": "https://example.org/report",
                        "content": "Short search snippet",
                        "raw_content": "# Full report\nKey findings from the source.",
                        "published_date": "2026-12-01",
                        "score": 0.91,
                    },
                    {
                        "title": "Unsafe result",
                        "url": "javascript:alert(1)",
                        "raw_content": "This should be ignored.",
                    },
                ],
                "usage": {"credits": 1},
            },
        )

    async def scenario():
        searcher = TavilyWebSearch(
            "tvly-test-key",
            transport=httpx.MockTransport(handler),
        )
        result = await searcher.search(
            "battery recycling research",
            source_prefix="Research Analyst",
        )

        assert searcher.configured
        assert captured["authorization"] == "Bearer tvly-test-key"
        assert captured["payload"]["query"] == "battery recycling research"
        assert captured["payload"]["include_raw_content"] == "markdown"
        assert captured["payload"]["include_answer"] is False
        assert captured["payload"]["include_usage"] is True
        assert len(result.sources) == 1
        assert result.sources[0].source_id == "research-analyst-S1"
        assert result.sources[0].content.startswith("# Full report")
        assert result.sources[0].published_date == "2026-12-01"
        assert result.sources[0].relevance_score == 0.91
        assert result.credits_used == 1

    asyncio.run(scenario())


def test_tavily_search_reports_missing_key_without_network_access():
    async def scenario():
        result = await TavilyWebSearch(None).search("latest AI research")

        assert result.sources == []
        assert "TAVILY_API_KEY" in result.error

    asyncio.run(scenario())


def test_tavily_rate_limit_is_reported_without_exposing_provider_response():
    async def handler(request: httpx.Request):
        return httpx.Response(429, json={"detail": {"error": "sensitive provider detail"}})

    async def scenario():
        result = await TavilyWebSearch(
            "tvly-test-key",
            transport=httpx.MockTransport(handler),
        ).search("latest AI research")

        assert result.sources == []
        assert result.error == "The web search provider rate limit was reached."
        assert "sensitive provider detail" not in result.error

    asyncio.run(scenario())
