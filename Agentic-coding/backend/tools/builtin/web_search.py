"""Advanced web search tool.

Uses DDGS (DuckDuckGo) for search. Supports:
- Configurable region, time range, and result count
- Optional deep-fetch: extracts clean content from top result(s)
- Better result formatting with deduplication
"""

from urllib.parse import urlparse, urldefrag

import httpx
import trafilatura
from ddgs import DDGS
from pydantic import BaseModel, Field

from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from utils.text import truncate_text

# Model used for token counting in truncation
_DEFAULT_MODEL = "gpt-4o"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# Valid DDGS time limit values
_TIME_LIMIT_MAP = {
    "d": "d",  # day
    "w": "w",  # week
    "m": "m",  # month
    "y": "y",  # year
    None: None,  # no limit
}

# Max content to fetch per deep-fetched URL
_DEEP_FETCH_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
_DEEP_FETCH_MAX_TOKENS = 8000  # tokens per fetched page


class WebSearchParams(BaseModel):
    query: str = Field(..., description="Search query")
    max_results: int = Field(
        10,
        ge=1,
        le=20,
        description="Maximum number of results to return (default: 10)",
    )
    region: str = Field(
        "us-en",
        description=(
            "Region code for search results (e.g. 'us-en', 'uk-en', 'in-en', "
            "'de-de', 'fr-fr', 'jp-jp'). Default: 'us-en'"
        ),
    )
    time_range: str | None = Field(
        None,
        description=(
            "Filter results by time: 'd' (day), 'w' (week), 'm' (month), "
            "'y' (year). Default: no time filter"
        ),
    )
    deep_fetch: bool = Field(
        False,
        description=(
            "If True, also fetch and extract clean content from the top result. "
            "Adds latency but gives full article text, not just a snippet."
        ),
    )
    deep_fetch_count: int = Field(
        1,
        ge=1,
        le=3,
        description=(
            "How many top results to deep-fetch (1-3, only used if deep_fetch=True). "
            "Default: 1"
        ),
    )


class WebSearchTool(Tool):
    name = "web_search"
    description = (
        "Search the web for information using DuckDuckGo. "
        "Returns results with titles, URLs and snippets. "
        "Optionally deep-fetches top results to extract full article content."
    )
    kind = ToolKind.NETWORK
    schema = WebSearchParams

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = WebSearchParams(**invocation.params)

        # --- Search (with retry for rate limits) ---
        import time as _time

        results: list[dict] = []
        last_error: str = ""
        for attempt in range(3):
            try:
                with DDGS() as ddgs:
                    results = list(
                        ddgs.text(
                            params.query,
                            region=params.region,
                            safesearch="off",
                            timelimit=_TIME_LIMIT_MAP.get(params.time_range),
                            page=1,
                            backend="auto",
                        )
                    )
                break
            except Exception as e:
                last_error = str(e)
                if attempt < 2:
                    _time.sleep(1.5 * (attempt + 1))  # 1.5s, 3s backoff

        if not results:
            if last_error:
                return ToolResult.error_result(f"Search failed after retries: {last_error}")
            return ToolResult.success_result(
                f"No results found for: {params.query}",
                metadata={"results": 0},
            )

        # Deduplicate by URL, then apply max_results limit
        results = self._deduplicate(results)
        results = results[: params.max_results]

        # --- Build output ---
        output_lines: list[str] = []
        header = f"Search results for: {params.query}"
        if params.time_range:
            header += f"  (time range: {params.time_range})"
        output_lines.append(header)
        output_lines.append("=" * min(len(header), 60))
        output_lines.append("")

        for i, r in enumerate(results, start=1):
            title = r.get("title", "(no title)")
            url = r.get("href", "")
            snippet = r.get("body", "")
            # Clean snippet (remove HTML entities if any)
            snippet = snippet.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")

            output_lines.append(f"{i}. {title}")
            output_lines.append(f"   {url}")
            if snippet:
                output_lines.append(f"   {snippet}")
            output_lines.append("")

        metadata: dict = {
            "results": len(results),
            "query": params.query,
        }

        # --- Optional deep fetch ---
        if params.deep_fetch:
            fetch_targets = results[: params.deep_fetch_count]
            for j, target in enumerate(fetch_targets):
                url = target.get("href", "")
                title = target.get("title", "(untitled)")
                content = await self._fetch_page(url)
                if content:
                    output_lines.append("-" * 50)
                    output_lines.append(f"DEEP FETCH [{j + 1}]: {title}")
                    output_lines.append(f"URL: {url}")
                    output_lines.append("-" * 50)
                    output_lines.append("")
                    output_lines.append(content)
                    output_lines.append("")
                    metadata.setdefault("deep_fetched", []).append(url)
                else:
                    output_lines.append(
                        f"[Deep fetch failed for: {url}]"
                    )
                    output_lines.append("")

        final_output = "\n".join(output_lines)

        return ToolResult.success_result(
            final_output,
            metadata=metadata,
        )

    # ------------------------------------------------------------------ #
    #  Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _deduplicate(results: list[dict]) -> list[dict]:
        """Remove duplicate results by URL (ignoring fragments/tracking params)."""
        seen: set[str] = set()
        unique: list[dict] = []
        for r in results:
            url = r.get("href", "")
            # Normalize: strip fragment, lowercase host
            defrag, _ = urldefrag(url)
            parsed = urlparse(defrag)
            key = f"{parsed.scheme}://{parsed.netloc.lower()}{parsed.path}"
            if key not in seen:
                seen.add(key)
                unique.append(r)
        return unique

    @staticmethod
    async def _fetch_page(url: str) -> str | None:
        """Fetch a URL and extract clean content using trafilatura."""
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(15),
                follow_redirects=True,
                headers={"User-Agent": _USER_AGENT},
            ) as client:
                response = await client.get(url)
                response.raise_for_status()

                if len(response.content) > _DEEP_FETCH_MAX_BYTES:
                    return "[Content too large to extract]"

                content_type = response.headers.get("content-type", "").lower()
                if "html" not in content_type and "text" not in content_type:
                    return None  # Not a page we can extract from

                html = response.text
                extracted = trafilatura.extract(
                    html,
                    output_format="markdown",
                    include_comments=False,
                    include_tables=True,
                )

                if not extracted or not extracted.strip():
                    return None

                return truncate_text(extracted, _DEFAULT_MODEL, max_tokens=_DEEP_FETCH_MAX_TOKENS)

        except Exception:
            return None
