from fastapi import APIRouter, HTTPException

from app.ingestion.chunker import HierarchicalChunker
from app.ingestion.wiki_client import (
    MediaWikiClient,
    WikipediaDisambiguationError,
    WikipediaNotFoundError,
)
from app.models.ingestion import IngestRequest, IngestResponse
from app.retrieval.qdrant_store import HybridVectorStore

router = APIRouter(prefix="/ingest", tags=["Ingestion"])
_REVISION_CACHE: dict[str, IngestResponse] = {}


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

    parents, children = chunker.chunk_article(primary)
    linked_ingested: list[str] = []

    for linked_title in primary.linked_titles[: payload.include_linked_articles]:
        try:
            sub_article = await client.fetch_article(linked_title)
            sub_p, sub_c = chunker.chunk_article(sub_article)
            parents.extend(sub_p)
            children.extend(sub_c)
            linked_ingested.append(sub_article.title)
        except (WikipediaNotFoundError, WikipediaDisambiguationError):
            continue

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
    return response