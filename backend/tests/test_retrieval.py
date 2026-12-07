from types import SimpleNamespace
from unittest.mock import AsyncMock

from qdrant_client import AsyncQdrantClient

from app.models.ingestion import ChildChunk, ParentChunk
from app.retrieval.qdrant_store import HybridVectorStore
from app.retrieval.reranker import TwoStageRetriever


async def test_hybrid_search_and_abstinence_gate() -> None:
    qdrant = AsyncQdrantClient(location=":memory:")
    mock_cohere = AsyncMock()

    # Return deterministic 4-dim vectors for two child chunks + query
    mock_cohere.embed.side_effect = [
        SimpleNamespace(embeddings=SimpleNamespace(float_=[[0.9, 0.1, 0.0, 0.0], [0.0, 0.1, 0.9, 0.0]])),
        SimpleNamespace(embeddings=SimpleNamespace(float_=[[0.88, 0.12, 0.0, 0.0]])),
    ]
    # Simulate a low rerank score (0.12 < 0.35) to verify the abstinence gate triggers
    mock_cohere.rerank.return_value = SimpleNamespace(
        results=[SimpleNamespace(index=0, relevance_score=0.12)]
    )

    store = HybridVectorStore(qdrant_client=qdrant, cohere_client=mock_cohere)
    parents = [
        ParentChunk(
            parent_id="p1",
            article_title="Apollo 11",
            revision_id=100,
            url="https://en.wikipedia.org/wiki/Apollo_11",
            heading_path=["Descent"],
            text="Program alarm 1202 occurred during descent.",
        ),
        ParentChunk(
            parent_id="p2",
            article_title="Apollo 11",
            revision_id=100,
            url="https://en.wikipedia.org/wiki/Apollo_11",
            heading_path=["Splashdown"],
            text="Apollo 11 splashed down in the Pacific Ocean.",
        ),
    ]
    children = [
        ChildChunk(
            chunk_id="c1",
            parent_id="p1",
            article_title="Apollo 11",
            revision_id=100,
            url="https://en.wikipedia.org/wiki/Apollo_11",
            heading_path=["Descent"],
            raw_text="Program alarm 1202 occurred.",
            contextualized_text="[Article: Apollo 11 | Section: Descent] Program alarm 1202 occurred.",
        ),
        ChildChunk(
            chunk_id="c2",
            parent_id="p2",
            article_title="Apollo 11",
            revision_id=100,
            url="https://en.wikipedia.org/wiki/Apollo_11",
            heading_path=["Splashdown"],
            raw_text="Splashed down in the Pacific.",
            contextualized_text="[Article: Apollo 11 | Section: Splashdown] Splashed down in the Pacific.",
        ),
    ]

    indexed = await store.index_chunks(parents, children)
    assert indexed == 2

    retriever = TwoStageRetriever(store=store, cohere_client=mock_cohere)
    diagnostics = await retriever.retrieve_and_rerank("What camera battery was used?")

    assert diagnostics.abstained is True
    assert diagnostics.top_rerank_score == 0.12
    assert diagnostics.candidates[0].parent_id == "p1"