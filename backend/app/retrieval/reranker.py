import time

import cohere

from app.core.config import get_settings
from app.models.chat import RetrievalDiagnostics, RetrievedParent
from app.retrieval.qdrant_store import HybridVectorStore


class TwoStageRetriever:
    def __init__(
        self,
        store: HybridVectorStore | None = None,
        cohere_client: cohere.AsyncClientV2 | None = None,
    ) -> None:
        self.settings = get_settings()
        self.store = store or HybridVectorStore()
        self.cohere = cohere_client or cohere.AsyncClientV2(api_key=self.settings.cohere_api_key)

    async def retrieve_and_rerank(
        self,
        query: str,
        topic_filter: str | None = None,
    ) -> RetrievalDiagnostics:
        t0 = time.perf_counter()
        candidates = await self.store.hybrid_search(
            query=query,
            topic_filter=topic_filter,
            limit=20,
        )
        retrieval_ms = (time.perf_counter() - t0) * 1000

        if not candidates:
            return RetrievalDiagnostics(
                retrieval_ms=round(retrieval_ms, 2),
                rerank_ms=0.0,
                abstained=True,
                top_rerank_score=0.0,
                candidates=[],
            )

        t1 = time.perf_counter()
        docs = [
            f"Article: {c.article_title} | Section: {' > '.join(c.heading_path)}\n{c.text}"
            for c in candidates
        ]
        rerank_resp = await self.cohere.rerank(
            model=self.settings.cohere_rerank_model,
            query=query,
            documents=docs,
            top_n=min(self.settings.rerank_top_n, len(candidates)),
        )
        rerank_ms = (time.perf_counter() - t1) * 1000

        reranked: list[RetrievedParent] = []
        for item in rerank_resp.results:
            matched = candidates[item.index]
            reranked.append(
                matched.model_copy(update={"rerank_score": round(float(item.relevance_score), 4)})
            )

        top_score = reranked[0].rerank_score if reranked else 0.0
        abstained = top_score < self.settings.rerank_min_score

        return RetrievalDiagnostics(
            retrieval_ms=round(retrieval_ms, 2),
            rerank_ms=round(rerank_ms, 2),
            abstained=abstained,
            top_rerank_score=top_score,
            candidates=reranked,
        )