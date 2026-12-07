from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx


TAVILY_SEARCH_URL = "https://api.tavily.com/search"
MAX_QUERY_CHARS = 1800
MAX_RESULTS = 5
MAX_SOURCE_CHARS = 9000


@dataclass(frozen=True)
class WebSource:
    source_id: str
    title: str
    url: str
    content: str
    published_date: str | None = None
    relevance_score: float | None = None


@dataclass(frozen=True)
class WebResearchResult:
    query: str
    sources: list[WebSource]
    error: str | None = None
    credits_used: int | None = None


class TavilyWebSearch:
    """Small, bounded adapter for Tavily search with page-content extraction."""

    def __init__(
        self,
        api_key: str | None,
        max_results: int = MAX_RESULTS,
        timeout_seconds: float = 30,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = api_key.strip() if api_key and api_key.strip() else None
        self.max_results = max(1, min(max_results, 8))
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def search(self, query: str, source_prefix: str = "Agent") -> WebResearchResult:
        normalized_query = " ".join(str(query).split())[:MAX_QUERY_CHARS]
        if not self.api_key:
            return WebResearchResult(
                query=normalized_query,
                sources=[],
                error="Web search is not configured. Add TAVILY_API_KEY to the backend environment.",
            )
        if not normalized_query:
            return WebResearchResult(query="", sources=[], error="The web search query was empty.")

        payload = {
            "query": normalized_query,
            "search_depth": "basic",
            "chunks_per_source": 3,
            "max_results": self.max_results,
            "topic": "general",
            "include_answer": False,
            "include_raw_content": "markdown",
            "include_published_date": True,
            "include_usage": True,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self.transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    TAVILY_SEARCH_URL,
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                message = "The web search provider rejected its API key."
            elif status == 429:
                message = "The web search provider rate limit was reached."
            elif status in {432, 433, 434}:
                message = "The web search provider's plan or usage limit was reached."
            elif status >= 500:
                message = "The web search provider is temporarily unavailable."
            else:
                message = f"The web search provider returned HTTP {status}."
            return WebResearchResult(query=normalized_query, sources=[], error=message)
        except (httpx.HTTPError, ValueError):
            return WebResearchResult(
                query=normalized_query,
                sources=[],
                error="The web search request failed or returned an invalid response.",
            )

        results = data.get("results", []) if isinstance(data, dict) else []
        prefix = "".join(char.lower() if char.isalnum() else "-" for char in source_prefix)
        prefix = "-".join(part for part in prefix.split("-") if part)[:32] or "agent"
        sources: list[WebSource] = []

        if isinstance(results, list):
            for item in results:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                try:
                    parsed_url = urlsplit(url)
                except ValueError:
                    continue
                if (
                    parsed_url.scheme not in {"http", "https"}
                    or not parsed_url.hostname
                    or parsed_url.username
                    or parsed_url.password
                ):
                    continue

                content = str(item.get("raw_content") or item.get("content") or "").strip()
                if not content:
                    continue

                index = len(sources) + 1
                sources.append(
                    WebSource(
                        source_id=f"{prefix}-S{index}",
                        title=str(item.get("title") or parsed_url.hostname)[:300],
                        url=url[:2000],
                        content=content[:MAX_SOURCE_CHARS],
                        published_date=(
                            str(item.get("published_date"))[:100]
                            if item.get("published_date")
                            else None
                        ),
                        relevance_score=(
                            float(item["score"])
                            if isinstance(item.get("score"), (int, float))
                            else None
                        ),
                    )
                )
                if len(sources) >= self.max_results:
                    break

        usage = data.get("usage") if isinstance(data, dict) else None
        credits = usage.get("credits") if isinstance(usage, dict) else None
        return WebResearchResult(
            query=normalized_query,
            sources=sources,
            error=None if sources else "The search completed but returned no usable page content.",
            credits_used=credits if isinstance(credits, int) else None,
        )
