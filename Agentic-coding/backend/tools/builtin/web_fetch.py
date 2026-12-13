"""Advanced web fetch tool with smart content extraction.

Uses trafilatura to extract clean, readable content from HTML pages.
Handles non-HTML responses (JSON, plain text) gracefully.
"""

import json
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from utils.text import truncate_text

# Model used for token counting in truncation (falls back to cl100k_base)
_DEFAULT_MODEL = "gpt-4o"

# User agent that looks like a normal browser
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# Max bytes to download before giving up (10 MB)
_MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024


class WebFetchParams(BaseModel):
    url: str = Field(..., description="URL to fetch (must be http:// or https://)")
    timeout: int = Field(
        30,
        ge=5,
        le=120,
        description="Request timeout in seconds (default: 30)",
    )
    format: str = Field(
        "markdown",
        description=(
            "Output format: 'markdown' (clean markdown), "
            "'text' (plain text), 'raw' (raw HTML/body)"
        ),
    )
    max_tokens: int = Field(
        25000,
        ge=500,
        le=100000,
        description="Maximum tokens in the returned content (default: 25000)",
    )


class WebFetchTool(Tool):
    name = "web_fetch"
    description = (
        "Fetch and extract content from a URL. "
        "Intelligently extracts the main content from web pages, "
        "stripping navigation, ads, scripts, and boilerplate. "
        "Returns clean markdown or plain text. "
        "Handles JSON, plain text, and HTML responses."
    )
    kind = ToolKind.NETWORK
    schema = WebFetchParams

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = WebFetchParams(**invocation.params)
        parsed = urlparse(params.url)

        if not parsed.scheme or parsed.scheme not in ("http", "https"):
            return ToolResult.error_result(
                f"Invalid URL scheme: {parsed.scheme!r}. Must be http:// or https://"
            )

        # --- Fetch ---
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(params.timeout),
                follow_redirects=True,
                headers={"User-Agent": _USER_AGENT},
            ) as client:
                response = await client.get(params.url)
                response.raise_for_status()
                raw_bytes = response.content
        except httpx.HTTPStatusError as e:
            return ToolResult.error_result(
                f"HTTP {e.response.status_code}: {e.response.reason_phrase}"
            )
        except httpx.TimeoutException:
            return ToolResult.error_result(
                f"Request timed out after {params.timeout}s"
            )
        except Exception as e:
            return ToolResult.error_result(f"Request failed: {e}")

        # Size guard
        if len(raw_bytes) > _MAX_DOWNLOAD_BYTES:
            return ToolResult.error_result(
                f"Response too large ({len(raw_bytes) / 1024 / 1024:.1f} MB). "
                "Limit is 10 MB."
            )

        content_type = response.headers.get("content-type", "").lower()
        metadata: dict = {
            "status_code": response.status_code,
            "content_type": content_type,
            "final_url": str(response.url),
            "content_length": len(raw_bytes),
        }

        # --- Dispatch by content type ---
        if "json" in content_type:
            return self._handle_json(raw_bytes, metadata)

        if "html" in content_type or params.format == "raw":
            return self._handle_html(
                raw_bytes, metadata, params.format, params.max_tokens
            )

        # Plain text or unknown — just decode and return
        return self._handle_text(raw_bytes, content_type, metadata, params.max_tokens)

    # ------------------------------------------------------------------ #
    #  Content handlers
    # ------------------------------------------------------------------ #

    def _handle_json(
        self, raw_bytes: bytes, metadata: dict
    ) -> ToolResult:
        try:
            data = json.loads(raw_bytes)
            # Pretty-print for readability, truncate if huge
            text = json.dumps(data, indent=2, ensure_ascii=False)
            if len(text) > 100_000:
                text = text[:100_000] + "\n... [JSON truncated]"
            return ToolResult.success_result(text, metadata=metadata)
        except json.JSONDecodeError as e:
            return ToolResult.error_result(f"Invalid JSON response: {e}")

    def _handle_html(
        self,
        raw_bytes: bytes,
        metadata: dict,
        output_format: str,
        max_tokens: int,
    ) -> ToolResult:
        html = raw_bytes.decode("utf-8", errors="replace")

        # "raw" → skip extraction, just return the HTML
        if output_format == "raw":
            text = truncate_text(html, _DEFAULT_MODEL, max_tokens=max_tokens)
            return ToolResult.success_result(text, metadata=metadata)

        # Use trafilatura for intelligent extraction
        try:
            import trafilatura
        except ImportError:
            # Fallback: strip tags with a simple approach
            return self._fallback_html_strip(html, metadata, max_tokens)

        extract_kwargs: dict = {"include_comments": False, "include_tables": True}

        if output_format == "markdown":
            extracted = trafilatura.extract(
                html,
                output_format="markdown",
                **extract_kwargs,
            )
        else:
            extracted = trafilatura.extract(
                html,
                output_format="txt",
                **extract_kwargs,
            )

        if not extracted or not extracted.strip():
            # trafilatura found nothing useful — fall back to raw text
            return self._fallback_html_strip(html, metadata, max_tokens)

        text = truncate_text(extracted, _DEFAULT_MODEL, max_tokens=max_tokens)
        return ToolResult.success_result(text, metadata=metadata)

    def _handle_text(
        self,
        raw_bytes: bytes,
        content_type: str,
        metadata: dict,
        max_tokens: int,
    ) -> ToolResult:
        text = raw_bytes.decode("utf-8", errors="replace")
        text = truncate_text(text, _DEFAULT_MODEL, max_tokens=max_tokens)
        return ToolResult.success_result(text, metadata=metadata)

    def _fallback_html_strip(
        self, html: str, metadata: dict, max_tokens: int
    ) -> ToolResult:
        """Simple fallback when trafilatura is unavailable or finds nothing."""
        import re

        # Remove script/style/nav/footer/header blocks
        html = re.sub(
            r"<(script|style|nav|footer|header|aside)[^>]*>.*?</\1>",
            "",
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        # Strip remaining tags
        text = re.sub(r"<[^>]+>", " ", html)
        # Collapse whitespace
        text = re.sub(r"\s{2,}", "\n", text)
        text = text.strip()

        if not text:
            return ToolResult.success_result(
                "[No extractable text content found]",
                metadata=metadata,
            )

        text = truncate_text(text, _DEFAULT_MODEL, max_tokens=max_tokens)
        return ToolResult.success_result(text, metadata=metadata)
