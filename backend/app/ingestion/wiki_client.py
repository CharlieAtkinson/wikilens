import asyncio
import re
from typing import ClassVar
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup, Tag

from app.core.config import get_settings
from app.models.ingestion import ParsedArticle, SectionBlock


class WikipediaNotFoundError(Exception):
    """Raised when a requested Wikipedia article does not exist."""


class WikipediaDisambiguationError(Exception):
    """Raised when a requested Wikipedia title resolves to a disambiguation page."""

    def __init__(self, topic: str, options: list[str]) -> None:
        self.topic = topic
        self.options = options
        super().__init__(f"'{topic}' is a disambiguation page.")


class MediaWikiClient:
    API_URL = "https://en.wikipedia.org/w/api.php"
    SKIP_SECTIONS: ClassVar[set[str]] = {
        "See also",
        "References",
        "External links",
        "Further reading",
        "Notes",
        "Bibliography",
    }

    def __init__(self) -> None:
        self.settings = get_settings()

    async def _request_json(
        self,
        client: httpx.AsyncClient,
        params: dict[str, str | int],
    ) -> object:
        resp: httpx.Response | None = None
        for attempt in range(3):
            await asyncio.sleep(0.3)
            resp = await client.get(self.API_URL, params=params)
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", 2 * (attempt + 1)))
                await asyncio.sleep(min(retry_after, 10))
                continue
            resp.raise_for_status()
            return resp.json()
        assert resp is not None
        resp.raise_for_status()
        return {}

    async def _resolve_opensearch_title(
        self,
        client: httpx.AsyncClient,
        raw_topic: str,
    ) -> str | None:
        """Resolves typos or partial titles to the closest Wikipedia article via OpenSearch."""
        params: dict[str, str | int] = {
            "action": "opensearch",
            "search": raw_topic.strip(),
            "limit": 3,
            "namespace": 0,
            "redirects": "resolve",
            "format": "json",
        }
        data = await self._request_json(client, params)
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list) and data[1]:
            resolved = str(data[1][0]).strip()
            return resolved or None
        return None

    async def fetch_article(self, topic: str) -> ParsedArticle:
        cleaned_topic = topic.strip()
        if not cleaned_topic:
            raise WikipediaNotFoundError("Wikipedia article '' not found.")

        headers = {
            "User-Agent": self.settings.wikipedia_user_agent,
            "Api-User-Agent": self.settings.wikipedia_user_agent,
            "Accept-Encoding": "gzip, deflate",
        }

        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            data = await self._fetch_parse_payload(client, cleaned_topic)

            if self._is_missing_title(data):
                fallback_title = await self._resolve_opensearch_title(client, cleaned_topic)
                if fallback_title and fallback_title.lower() != cleaned_topic.lower():
                    data = await self._fetch_parse_payload(client, fallback_title)

        if "error" in data:
            error_info = data["error"]
            code = error_info.get("code", "") if isinstance(error_info, dict) else ""
            if code == "missingtitle":
                raise WikipediaNotFoundError(f"Wikipedia article '{topic}' not found.")
            raise RuntimeError(f"MediaWiki API error: {error_info}")

        parse_data = data["parse"]
        assert isinstance(parse_data, dict)

        title = str(parse_data["title"])
        page_id = int(parse_data.get("pageid", 0))
        revision_id = int(parse_data["revid"])
        raw_html = str(parse_data["text"])

        categories = [
            str(cat.get("category", ""))
            for cat in parse_data.get("categories", [])
            if isinstance(cat, dict)
        ]
        is_disambig = any("disambiguation" in c.lower() for c in categories)

        linked_titles = [
            str(link.get("title", ""))
            for link in parse_data.get("links", [])
            if isinstance(link, dict)
            and link.get("ns") == 0
            and link.get("exists")
            and ":" not in str(link.get("title", ""))
        ]

        if is_disambig:
            raise WikipediaDisambiguationError(topic=title, options=linked_titles[:10])

        sections = self.parse_html_sections(article_title=title, html=raw_html)
        encoded_title = quote(title.replace(" ", "_"))
        url = f"https://en.wikipedia.org/wiki/{encoded_title}"

        return ParsedArticle(
            page_id=page_id,
            title=title,
            revision_id=revision_id,
            url=url,
            sections=sections,
            linked_titles=linked_titles,
        )

    async def _fetch_parse_payload(
        self,
        client: httpx.AsyncClient,
        page_title: str,
    ) -> dict[str, object]:
        params: dict[str, str | int] = {
            "action": "parse",
            "page": page_title,
            "redirects": 1,
            "prop": "text|revid|links|categories",
            "format": "json",
            "formatversion": 2,
        }
        raw = await self._request_json(client, params)
        assert isinstance(raw, dict)
        return raw

    @staticmethod
    def _is_missing_title(data: dict[str, object]) -> bool:
        error_info = data.get("error")
        return isinstance(error_info, dict) and error_info.get("code") == "missingtitle"

    def _extract_infobox_facts(self, root: Tag) -> SectionBlock | None:
        """Extracts key-value metadata rows from Wikipedia infobox tables before cleanup."""
        infobox = root.select_one("table.infobox, div.infobox")
        if infobox is None:
            return None

        for ref in infobox.select("sup.reference, style, script"):
            ref.decompose()

        facts: list[str] = []
        seen_keys: set[str] = set()

        for tr in infobox.find_all("tr"):
            header = tr.find("th")
            data_cell = tr.find("td")
            if header is None or data_cell is None:
                continue

            key = self._clean_text(header.get_text(" ", strip=True)).rstrip(":")
            val = self._clean_text(data_cell.get_text(" ", strip=True))
            if not key or not val or len(key) > 60 or len(val) > 300:
                continue

            norm_key = key.lower()
            if norm_key not in seen_keys:
                seen_keys.add(norm_key)
                facts.append(f"- **{key}:** {val}")

        if not facts:
            return None

        article_title = self._clean_text(
            (infobox.find("caption") or infobox.find("th")).get_text(" ", strip=True)  # type: ignore[union-attr]
        ) if (infobox.find("caption") or infobox.find("th")) else "Article"

        return SectionBlock(
            heading_path=[article_title, "Key Facts (Infobox)"],
            content="\n".join(facts[:30]),
        )

    def parse_html_sections(self, article_title: str, html: str) -> list[SectionBlock]:
        soup = BeautifulSoup(html, "html.parser")
        root = soup.find("div", class_="mw-parser-output") or soup

        infobox_section = self._extract_infobox_facts(root) if isinstance(root, Tag) else None
        if infobox_section is not None:
            infobox_section.heading_path = [article_title, "Key Facts (Infobox)"]

        # Strip non-content boilerplate elements
        for selector in [
            "style",
            "script",
            "sup.reference",
            "span.mw-editsection",
            "div.navbox",
            "div.reflist",
            "div.hatnote",
            "table.ambox",
            "div.infobox",
            "table.infobox",
            "div.toc",
        ]:
            for tag in root.select(selector):
                tag.decompose()

        sections: list[SectionBlock] = []
        heading_stack: list[tuple[int, str]] = [(1, article_title)]
        current_lines: list[str] = []
        skip_depth: int | None = None

        def flush_section() -> None:
            text = "\n\n".join(line for line in current_lines if line.strip()).strip()
            if text:
                sections.append(
                    SectionBlock(
                        heading_path=[h[1] for h in heading_stack],
                        content=text,
                    )
                )
            current_lines.clear()

        for child in root.children:
            if not isinstance(child, Tag):
                continue

            heading_tag: Tag | None = None
            if child.name in {"h2", "h3", "h4"}:
                heading_tag = child
            elif child.name == "div" and "mw-heading" in (child.get("class") or []):
                found = child.find(["h2", "h3", "h4"])
                if isinstance(found, Tag):
                    heading_tag = found

            if heading_tag is not None:
                level = int(heading_tag.name[1])
                heading_text = self._clean_text(heading_tag.get_text(" ", strip=True))

                if skip_depth is not None and level <= skip_depth:
                    skip_depth = None

                if heading_text in self.SKIP_SECTIONS:
                    flush_section()
                    skip_depth = level
                    continue

                if skip_depth is not None:
                    continue

                flush_section()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, heading_text))
                continue

            if skip_depth is not None:
                continue

            if child.name in {"p", "ul", "ol", "blockquote"}:
                cleaned = self._clean_text(child.get_text(" ", strip=True))
                if cleaned:
                    current_lines.append(cleaned)
            elif child.name == "table" and "wikitable" in (child.get("class") or []):
                table_md = self._table_to_markdown(child)
                if table_md:
                    current_lines.append(table_md)

        flush_section()

        if infobox_section is not None:
            sections.insert(1 if sections else 0, infobox_section)

        return sections

    def _table_to_markdown(self, table: Tag) -> str:
        rows: list[list[str]] = []
        for tr in table.find_all("tr"):
            cells = [
                self._clean_text(cell.get_text(" ", strip=True))
                for cell in tr.find_all(["th", "td"])
            ]
            if any(cells):
                rows.append(cells)

        if len(rows) < 2:
            return ""

        col_count = max(len(r) for r in rows)
        normalized = [r + [""] * (col_count - len(r)) for r in rows]
        header = "| " + " | ".join(normalized[0]) + " |"
        separator = "| " + " | ".join(["---"] * col_count) + " |"
        body = ["| " + " | ".join(r) + " |" for r in normalized[1:25]]
        return "\n".join([header, separator, *body])

    @staticmethod
    def _clean_text(text: str) -> str:
        text = re.sub(r"\[\d+\]", "", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()