import asyncio
import json
import re
import time
from pathlib import Path

from app.ingestion.chunker import HierarchicalChunker
from app.ingestion.wiki_client import MediaWikiClient
from app.models.ingestion import ChildChunk, ParentChunk


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"\b[a-z0-9]{2,}\b", text.lower()))


class NaiveBaselineRetriever:
    """Simple keyword-overlap baseline over child chunks to establish v0 metrics."""

    def __init__(self, parents: list[ParentChunk], children: list[ChildChunk]) -> None:
        self.parent_map = {p.parent_id: p for p in parents}
        self.children = children

    def retrieve(self, query: str, top_k: int = 5) -> list[ParentChunk]:
        q_tokens = _tokenize(query)
        scored: list[tuple[float, ChildChunk]] = []

        for child in self.children:
            c_tokens = _tokenize(child.contextualized_text)
            if not q_tokens or not c_tokens:
                score = 0.0
            else:
                score = len(q_tokens & c_tokens) / len(q_tokens)
            scored.append((score, child))

        scored.sort(key=lambda item: item[0], reverse=True)

        seen_parents: set[str] = set()
        results: list[ParentChunk] = []
        for _, child in scored:
            if child.parent_id not in seen_parents:
                seen_parents.add(child.parent_id)
                results.append(self.parent_map[child.parent_id])
            if len(results) >= top_k:
                break
        return results


async def evaluate_baseline() -> None:
    eval_dir = Path(__file__).parent
    dataset = json.loads((eval_dir / "golden_dataset.json").read_text(encoding="utf-8"))

    client = MediaWikiClient()
    chunker = HierarchicalChunker()

    topics = sorted({row["topic"] for row in dataset})
    all_parents: list[ParentChunk] = []
    all_children: list[ChildChunk] = []

    print(f"Ingesting {len(topics)} benchmark topics...")
    for topic in topics:
        article = await client.fetch_article(topic)
        parents, children = chunker.chunk_article(article)
        all_parents.extend(parents)
        all_children.extend(children)
        print(f"  - {article.title}: {len(parents)} parents, {len(children)} children")

    retriever = NaiveBaselineRetriever(all_parents, all_children)

    answerable = [row for row in dataset if row["is_answerable"]]
    hits = 0
    reciprocal_ranks: list[float] = []
    latencies_ms: list[float] = []

    for row in answerable:
        start = time.perf_counter()
        top_parents = retriever.retrieve(row["question"], top_k=5)
        elapsed_ms = (time.perf_counter() - start) * 1000
        latencies_ms.append(elapsed_ms)

        expected_kw = row["expected_section_keyword"].lower()
        expected_art = row["expected_article"].lower()

        rank_found = 0
        for idx, parent in enumerate(top_parents, start=1):
            heading_str = " > ".join(parent.heading_path).lower()
            if parent.article_title.lower() == expected_art and expected_kw in heading_str:
                rank_found = idx
                break

        if rank_found > 0:
            hits += 1
            reciprocal_ranks.append(1.0 / rank_found)
        else:
            reciprocal_ranks.append(0.0)

    latencies_ms.sort()
    p95_idx = min(len(latencies_ms) - 1, int(len(latencies_ms) * 0.95))

    metrics = {
        "version": "baseline_v0_naive_overlap",
        "num_answerable_queries": len(answerable),
        "hit_rate_at_5": round(hits / max(1, len(answerable)), 4),
        "mrr_at_5": round(sum(reciprocal_ranks) / max(1, len(reciprocal_ranks)), 4),
        "p95_latency_ms": round(latencies_ms[p95_idx], 2),
    }

    output_path = eval_dir / "baseline_v0.json"
    output_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print("\nBaseline Results:")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    asyncio.run(evaluate_baseline())