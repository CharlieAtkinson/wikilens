import asyncio
import uuid

import cohere
from fastembed import SparseTextEmbedding
from qdrant_client import AsyncQdrantClient, models

from app.core.config import get_settings
from app.models.chat import RetrievedParent
from app.models.ingestion import ChildChunk, ParentChunk

_SPARSE_ENCODER: SparseTextEmbedding | None = None


def _get_sparse_encoder() -> SparseTextEmbedding:
    global _SPARSE_ENCODER
    if _SPARSE_ENCODER is None:
        _SPARSE_ENCODER = SparseTextEmbedding(model_name="Qdrant/bm25")
    return _SPARSE_ENCODER


class HybridVectorStore:
    def __init__(
        self,
        qdrant_client: AsyncQdrantClient | None = None,
        cohere_client: cohere.AsyncClientV2 | None = None,
    ) -> None:
        self.settings = get_settings()
        self.collection = self.settings.qdrant_collection

        if qdrant_client is not None:
            self.qdrant = qdrant_client
        elif self.settings.qdrant_url.startswith("http"):
            self.qdrant = AsyncQdrantClient(
                url=self.settings.qdrant_url,
                api_key=self.settings.qdrant_api_key,
            )
        else:
            self.qdrant = AsyncQdrantClient(path=self.settings.qdrant_url)

        self.cohere = cohere_client or cohere.AsyncClientV2(api_key=self.settings.cohere_api_key)
        self.sparse_encoder = _get_sparse_encoder()

    async def has_revision(self, article_title: str, revision_id: int) -> bool:
        """Check whether Qdrant already holds chunks for this exact article revision."""
        if not await self.qdrant.collection_exists(self.collection):
            return False

        points, _ = await self.qdrant.scroll(
            collection_name=self.collection,
            scroll_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="article_title",
                        match=models.MatchValue(value=article_title),
                    ),
                    models.FieldCondition(
                        key="revision_id",
                        match=models.MatchValue(value=revision_id),
                    ),
                ]
            ),
            limit=1,
            with_payload=False,
            with_vectors=False,
        )
        return len(points) > 0

    async def ensure_collection(self, vector_size: int = 1536) -> None:
        exists = await self.qdrant.collection_exists(self.collection)
        if exists:
            return

        await self.qdrant.create_collection(
            collection_name=self.collection,
            vectors_config={
                "dense": models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(
                    modifier=models.Modifier.IDF,
                )
            },
        )
        await self.qdrant.create_payload_index(
            collection_name=self.collection,
            field_name="article_title",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )

    async def index_chunks(
        self, parents: list[ParentChunk], children: list[ChildChunk]
    ) -> int:
        if not children:
            return 0

        parent_lookup = {p.parent_id: p for p in parents}
        texts = [c.contextualized_text for c in children]

        # Batch dense embeddings in groups of 96 to respect Cohere API limits
        dense_vectors: list[list[float]] = []
        batch_size = 96
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await self.cohere.embed(
                texts=batch,
                model=self.settings.cohere_embed_model,
                input_type="search_document",
                embedding_types=["float"],
            )
            assert resp.embeddings.float_ is not None
            dense_vectors.extend(resp.embeddings.float_)

        await self.ensure_collection(vector_size=len(dense_vectors[0]))

        # Run local BM25 sparse encoding off the async event loop
        sparse_embeddings = await asyncio.to_thread(
            lambda: list(self.sparse_encoder.embed(texts))
        )

        points: list[models.PointStruct] = []
        for child, dense_vec, sparse_vec in zip(children, dense_vectors, sparse_embeddings):
            parent = parent_lookup[child.parent_id]
            point_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, child.chunk_id))
            points.append(
                models.PointStruct(
                    id=point_uuid,
                    vector={
                        "dense": dense_vec,
                        "sparse": models.SparseVector(
                            indices=sparse_vec.indices.tolist(),
                            values=sparse_vec.values.tolist(),
                        ),
                    },
                    payload={
                        "chunk_id": child.chunk_id,
                        "parent_id": child.parent_id,
                        "article_title": child.article_title,
                        "revision_id": child.revision_id,
                        "url": child.url,
                        "heading_path": child.heading_path,
                        "parent_text": parent.text,
                    },
                )
            )

        await self.qdrant.upsert(collection_name=self.collection, points=points)
        return len(points)

    async def hybrid_search(
        self,
        query: str,
        topic_filter: str | None = None,
        limit: int = 20,
    ) -> list[RetrievedParent]:
        embed_resp = await self.cohere.embed(
            texts=[query],
            model=self.settings.cohere_embed_model,
            input_type="search_query",
            embedding_types=["float"],
        )
        assert embed_resp.embeddings.float_ is not None
        query_dense = embed_resp.embeddings.float_[0]
        query_sparse_raw = await asyncio.to_thread(
            lambda: next(iter(self.sparse_encoder.query_embed(query)))
        )
        query_sparse = models.SparseVector(
            indices=query_sparse_raw.indices.tolist(),
            values=query_sparse_raw.values.tolist(),
        )

        q_filter = None
        if topic_filter:
            q_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="article_title",
                        match=models.MatchValue(value=topic_filter),
                    )
                ]
            )

        prefetch_limit = self.settings.hybrid_prefetch_limit
        results = await self.qdrant.query_points(
            collection_name=self.collection,
            prefetch=[
                models.Prefetch(
                    query=query_dense,
                    using="dense",
                    filter=q_filter,
                    limit=prefetch_limit,
                ),
                models.Prefetch(
                    query=query_sparse,
                    using="sparse",
                    filter=q_filter,
                    limit=prefetch_limit,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=prefetch_limit * 2,
            with_payload=True,
        )

        # Deduplicate child hits back to unique parent chunks
        seen_parents: set[str] = set()
        unique_parents: list[RetrievedParent] = []
        for point in results.points:
            payload = point.payload or {}
            parent_id = payload.get("parent_id", "")
            if not parent_id or parent_id in seen_parents:
                continue

            seen_parents.add(parent_id)
            unique_parents.append(
                RetrievedParent(
                    parent_id=parent_id,
                    article_title=payload["article_title"],
                    url=payload["url"],
                    heading_path=payload["heading_path"],
                    text=payload["parent_text"],
                    rrf_score=float(point.score or 0.0),
                )
            )
            if len(unique_parents) >= limit:
                break

        return unique_parents