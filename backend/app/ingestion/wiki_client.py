from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"


class ArticleNotFoundError(Exception):
    """Raised when a Wikipedia article cannot be found even after OpenSearch fallback."""


@dataclass
class WikiArticle:
    title: str
    page_id: int
    revision_id: int
    url: str
    html: str
    linked_titles: list[str] = field(default_factory=list)


class WikipediaClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient | None = None,
        max_retries: int = 3,
    ) -> None:
        settings = get_settings()
        self.user_agent = settings.wikipedia_user_agent
        self.max_retries = max_retries
        self._external_client = http_client

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }

    async def _get_json(
        self,
        client: httpx.AsyncClient,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await client.get(
                    WIKIPEDIA_API_URL,
                    params=params,
                    headers=self._headers(),
                    timeout=20.0,
                )
                if response.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"Retryable status {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                return response.json()  # type: ignore[no-any-return]
            except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"MediaWiki API request failed after retries: {last_exc}")

    async def _resolve_opensearch_title(
        self,
        client: httpx.AsyncClient,
        raw_title: str,
    ) -> str | None:
        """Uses MediaWiki OpenSearch to resolve typos or partial titles to the closest match."""
        params: dict[str, Any] = {
            "action": "opensearch",
            "search": raw_title.strip(),
            "limit": 3,
            "namespace": 0,
            "redirects": "resolve",
            "format": "json",
        }
        data = await self._get_json(client, params)
        # OpenSearch response format: [query, [titles], [descriptions], [urls]]
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list) and data[1]:
            resolved = str(data[1][0]).strip()
            logger.info(
                "wikipedia.opensearch_resolved",
                original_query=raw_title,
                resolved_title=resolved,
            )
            return resolved
        return None

    async def _parse_article(
        self,
        client: httpx.AsyncClient,
        title: str,
    ) -> dict[str, Any] | None:
        params: dict[str, Any] = {
            "action": "parse",
            "page": title.strip(),
            "prop": "text|revid|links|displaytitle",
            "redirects": 1,
            "format": "json",
            "formatversion": 2,
        }
        data = await self._get_json(client, params)
        if "error" in data:
            if data["error"].get("code") == "missingtitle":
                return None
            raise RuntimeError(f"MediaWiki parse error: {data['error']}")
        return data.get("parse")

    @staticmethod
    def _extract_linked_titles(parse_data: dict[str, Any], limit: int = 10) -> list[str]:
        """Extracts prominent main-namespace internal links from the lead section."""
        html = parse_data.get("text", "")
        soup = BeautifulSoup(html, "lxml")
        seen: set[str] = set()
        titles: list[str] = []

        for p in soup.find_all("p", limit=4):
            for a in p.find_all("a", href=True):
                href = str(a["href"])
                if not href.startswith("/wiki/") or ":" in href:
                    continue
                link_title = str(a.get("title") or "").strip()
                if link_title and link_title not in seen:
                    seen.add(link_title)
                    titles.append(link_title)
                    if len(titles) >= limit:
                        return titles
        return titles

    async def fetch_article(self, title: str, max_links: int = 5) -> WikiArticle:
        """Fetches parsed Wikipedia HTML, falling back to OpenSearch if exact title is missing."""
        cleaned_title = title.strip()
        if not cleaned_title:
            raise ArticleNotFoundError("Article title cannot be empty.")

        async def _run(client: httpx.AsyncClient) -> WikiArticle:
            parse_data = await self._parse_article(client, cleaned_title)

            if parse_data is None:
                fallback_title = await self._resolve_opensearch_title(client, cleaned_title)
                if fallback_title and fallback_title.lower() != cleaned_title.lower():
                    parse_data = await self._parse_article(client, fallback_title)

            if parse_data is None:
                raise ArticleNotFoundError(f"Wikipedia article '{cleaned_title}' not found.")

            canonical_title = str(parse_data["title"])
            page_id = int(parse_data["pageid"])
            revision_id = int(parse_data["revid"])
            html = str(parse_data["text"])
            slug = canonical_title.replace(" ", "_")
            url = f"https://en.wikipedia.org/wiki/{slug}"
            linked = self._extract_linked_titles(parse_data, limit=max_links)

            return WikiArticle(
                title=canonical_title,
                page_id=page_id,
                revision_id=revision_id,
                url=url,
                html=html,
                linked_titles=linked,
            )

        if self._external_client is not None:
            return await _run(self._external_client)

        async with httpx.AsyncClient() as client:
            return await _run(client)