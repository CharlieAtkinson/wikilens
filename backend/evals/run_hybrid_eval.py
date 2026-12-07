import asyncio
import json
import time
from pathlib import Path

from qdrant_client import AsyncQdrantClient

from app.ingestion.chunker import HierarchicalChunker
from app.ingestion.wiki_client import MediaWikiClient
from app.retrieval.qdrant_store import HybridVectorStore
from app.retrieval.reranker import TwoStageRetriever


async def evaluate_hybrid() -> None:
    eval_dir = Path(__file__).parent
    dataset = json.loads((eval_dir / "golden_dataset.json").read_text(encoding="utf-8"))
    baseline_path = eval_dir / "baseline_v0.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else {}

    client = MediaWikiClient()
    chunker = HierarchicalChunker()
    qdrant = AsyncQdrantClient(location=":memory:")
    store = HybridVectorStore(qdrant_client=qdrant)
    retriever = TwoStageRetriever(store=store)

    topics = sorted({row["topic"] for row in dataset})
    print(f"Indexing {len(topics)} benchmark topics into Qdrant Hybrid Store...")
    for topic in topics:
        article = await client.fetch_article(topic)
        parents, children = chunker.chunk_article(article)
        indexed = await store.index_chunks(parents, children)
        print(f"  - {article.title}: indexed {indexed} child chunks")

    answerable = [row for row in dataset if row["is_answerable"]]
    unanswerable = [row for row in dataset if not row["is_answerable"]]

    hits = 0
    reciprocal_ranks: list[float] = []
    latencies_ms: list[float] = []

    for row in answerable:
        t0 = time.perf_counter()
        diag = await retriever.retrieve_and_rerank(
            query=row["question"],
            topic_filter=row["topic"],
        )
        latencies_ms.append((time.perf_counter() - t0) * 1000)

        expected_kw = row["expected_section_keyword"].lower()
        expected_art = row["expected_article"].lower()

        rank_found = 0
        for idx, parent in enumerate(diag.candidates, start=1):
            heading_str = " > ".join(parent.heading_path).lower()
            if parent.article_title.lower() == expected_art and expected_kw in heading_str:
                rank_found = idx
                break

        if rank_found > 0:
            hits += 1
            reciprocal_ranks.append(1.0 / rank_found)
        else:
            reciprocal_ranks.append(0.0)

    # Evaluate Abstinence Gate on unanswerable adversarial queries
    correct_refusals = 0
    for row in unanswerable:
        diag = await retriever.retrieve_and_rerank(
            query=row["question"],
            topic_filter=row["topic"],
        )
        if diag.abstained:
            correct_refusals += 1

    latencies_ms.sort()
    p95_idx = min(len(latencies_ms) - 1, int(len(latencies_ms) * 0.95))

    hit_rate = round(hits / max(1, len(answerable)), 4)
    mrr = round(sum(reciprocal_ranks) / max(1, len(reciprocal_ranks)), 4)
    refusal_acc = round(correct_refusals / max(1, len(unanswerable)), 4)

    metrics = {
        "version": "hybrid_v1_qdrant_rrf_cohere_rerank",
        "num_answerable_queries": len(answerable),
        "num_unanswerable_queries": len(unanswerable),
        "hit_rate_at_5": hit_rate,
        "mrr_at_5": mrr,
        "refusal_accuracy": refusal_acc,
        "p95_retrieval_plus_rerank_ms": round(latencies_ms[p95_idx], 2),
        "lift_vs_baseline": {
            "hit_rate_delta": round(hit_rate - baseline.get("hit_rate_at_5", 0.0), 4),
            "mrr_delta": round(mrr - baseline.get("mrr_at_5", 0.0), 4),
        },
    }

    output_path = eval_dir / "hybrid_v1.json"
    output_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print("\nHybrid + Rerank Evaluation Results:")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    asyncio.run(evaluate_hybrid())