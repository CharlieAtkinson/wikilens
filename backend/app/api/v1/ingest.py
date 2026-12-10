import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.ingestion.chunker import HierarchicalChunker
from app.ingestion.wiki_client import (
    MediaWikiClient,
    ParsedArticle,
    WikipediaDisambiguationError,
    WikipediaNotFoundError,
)
from app.models.ingestion import IngestRequest, IngestResponse
from app.retrieval.qdrant_store import HybridVectorStore

router = APIRouter(prefix="/ingest", tags=["Ingestion"])
_REVISION_CACHE: dict[str, IngestResponse] = {}


async def _fetch_linked_articles(
    client: MediaWikiClient,
    titles: list[str],
) -> list[ParsedArticle]:
    """Fetch linked lead articles concurrently while ignoring missing or disambiguation pages."""
    if not titles:
        return []

    results = await asyncio.gather(
        *(client.fetch_article(title) for title in titles),
        return_exceptions=True,
    )
    articles: list[ParsedArticle] = []
    for res in results:
        if isinstance(res, ParsedArticle):
            articles.append(res)
    return articles


@router.post("", response_model=IngestResponse)
async def ingest_topic(payload: IngestRequest) -> IngestResponse:
    client = MediaWikiClient()
    chunker = HierarchicalChunker()
    store = HybridVectorStore()

    try:
        primary = await client.fetch_article(payload.topic)
    except WikipediaNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WikipediaDisambiguationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "options": exc.options},
        ) from exc

    cache_key = f"{primary.title}:{primary.revision_id}:{payload.include_linked_articles}"
    if cache_key in _REVISION_CACHE:
        return _REVISION_CACHE[cache_key].model_copy(update={"cached": True})

    parents, children = await asyncio.to_thread(chunker.chunk_article, primary)
    linked_ingested: list[str] = []

    linked_titles = primary.linked_titles[: payload.include_linked_articles]
    linked_articles = await _fetch_linked_articles(client, linked_titles)

    for sub_article in linked_articles:
        sub_p, sub_c = await asyncio.to_thread(chunker.chunk_article, sub_article)
        parents.extend(sub_p)
        children.extend(sub_c)
        linked_ingested.append(sub_article.title)

    already_indexed = (
        payload.include_linked_articles == 0
        and await store.has_revision(primary.title, primary.revision_id)
    )
    if not already_indexed:
        await store.index_chunks(parents, children)

    response = IngestResponse(
        topic=primary.title,
        revision_id=primary.revision_id,
        cached=already_indexed,
        parent_chunks_count=len(parents),
        child_chunks_count=len(children),
        linked_articles_ingested=linked_ingested,
    )
    _REVISION_CACHE[cache_key] = response
    return response


@router.post("/stream")
async def ingest_topic_stream(payload: IngestRequest) -> StreamingResponse:
    """Stream real-time ingestion progress milestones over Server-Sent Events (SSE)."""

    def format_sse(
        stage: str,
        progress: int,
        detail: str,
        result: IngestResponse | None = None,
        status_code: int | None = None,
        options: list[str] | None = None,
    ) -> str:
        event: dict[str, Any] = {
            "stage": stage,
            "progress": progress,
            "detail": detail,
        }
        if result is not None:
            event["result"] = result.model_dump()
        if status_code is not None:
            event["status_code"] = status_code
        if options is not None:
            event["options"] = options
        return f"data: {json.dumps(event)}\n\n"

    async def event_generator() -> AsyncGenerator[str, None]:
        client = MediaWikiClient()
        chunker = HierarchicalChunker()
        store = HybridVectorStore()

        try:
            yield format_sse(
                "fetching",
                14,
                f"Fetching '{payload.topic}' from Wikipedia...",
            )
            primary = await client.fetch_article(payload.topic)
        except WikipediaNotFoundError as exc:
            yield format_sse("error", 0, str(exc), status_code=404)
            return
        except WikipediaDisambiguationError as exc:
            yield format_sse(
                "error",
                0,
                str(exc),
                status_code=422,
                options=exc.options,
            )
            return

        cache_key = f"{primary.title}:{primary.revision_id}:{payload.include_linked_articles}"
        if cache_key in _REVISION_CACHE:
            cached_resp = _REVISION_CACHE[cache_key].model_copy(update={"cached": True})
            yield format_sse(
                "complete",
                100,
                f"Loaded '{primary.title}' from memory cache",
                result=cached_resp,
            )
            return

        try:
            yield format_sse(
                "chunking",
                34,
                f"Parsing infobox, tables & sections for '{primary.title}'...",
            )
            parents, children = await asyncio.to_thread(chunker.chunk_article, primary)
            linked_ingested: list[str] = []

            linked_titles = primary.linked_titles[: payload.include_linked_articles]
            if linked_titles:
                yield format_sse(
                    "fetching_linked",
                    52,
                    f"Crawling {len(linked_titles)} linked article(s) in parallel...",
                )
                linked_articles = await _fetch_linked_articles(client, linked_titles)
                for sub_article in linked_articles:
                    sub_p, sub_c = await asyncio.to_thread(chunker.chunk_article, sub_article)
                    parents.extend(sub_p)
                    children.extend(sub_c)
                    linked_ingested.append(sub_article.title)

            already_indexed = (
                payload.include_linked_articles == 0
                and await store.has_revision(primary.title, primary.revision_id)
            )
            if already_indexed:
                response = IngestResponse(
                    topic=primary.title,
                    revision_id=primary.revision_id,
                    cached=True,
                    parent_chunks_count=len(parents),
                    child_chunks_count=len(children),
                    linked_articles_ingested=linked_ingested,
                )
                _REVISION_CACHE[cache_key] = response
                yield format_sse(
                    "complete",
                    100,
                    f"Loaded '{primary.title}' from existing Qdrant index",
                    result=response,
                )
                return

            yield format_sse(
                "embedding",
                74,
                f"Generating Cohere dense & BM25 vectors for {len(children)} chunks...",
            )
            await store.index_chunks(parents, children)

            response = IngestResponse(
                topic=primary.title,
                revision_id=primary.revision_id,
                cached=False,
                parent_chunks_count=len(parents),
                child_chunks_count=len(children),
                linked_articles_ingested=linked_ingested,
            )
            _REVISION_CACHE[cache_key] = response

            yield format_sse(
                "complete",
                100,
                f"Indexed '{primary.title}' ({len(children)} chunks)",
                result=response,
            )
        except Exception as exc:  # noqa: BLE001
            yield format_sse("error", 0, f"Ingestion failed: {exc}", status_code=500)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )