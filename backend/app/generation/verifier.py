import re

from app.models.chat import CitationDetail, RetrievedParent

_STOPWORDS = {
    "the", "and", "for", "that", "with", "was", "were", "are", "from",
    "this", "have", "had", "has", "not", "but", "what", "when", "where",
    "which", "their", "there", "about", "into", "during", "after", "before",
}


def _content_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"\b[a-z0-9]{3,}\b", text.lower()))
    return tokens - _STOPWORDS


class CitationVerifier:
    def verify(
        self,
        answer: str,
        candidates: list[RetrievedParent],
        min_support_ratio: float = 0.25,
    ) -> list[CitationDetail]:
        sentences = re.split(r"(?<=[.!?])\s+", answer.strip())
        cited_support: dict[int, list[float]] = {}

        for sentence in sentences:
            tags = [int(m) for m in re.findall(r"\[C(\d+)\]", sentence)]
            if not tags:
                continue

            clean_sentence = re.sub(r"\[C\d+\]", "", sentence).strip()
            sent_tokens = _content_tokens(clean_sentence)

            for idx in tags:
                if 1 <= idx <= len(candidates):
                    source_tokens = _content_tokens(candidates[idx - 1].text)
                    if not sent_tokens:
                        ratio = 1.0
                    else:
                        ratio = len(sent_tokens & source_tokens) / len(sent_tokens)
                    cited_support.setdefault(idx, []).append(ratio)
                else:
                    # Out-of-bounds hallucinated tag like [C99]
                    cited_support.setdefault(idx, []).append(0.0)

        results: list[CitationDetail] = []
        for idx, ratios in sorted(cited_support.items()):
            avg_ratio = round(sum(ratios) / len(ratios), 3)
            if 1 <= idx <= len(candidates):
                chunk = candidates[idx - 1]
                results.append(
                    CitationDetail(
                        tag=f"C{idx}",
                        parent_id=chunk.parent_id,
                        article_title=chunk.article_title,
                        section=" > ".join(chunk.heading_path),
                        url=chunk.url,
                        rerank_score=chunk.rerank_score,
                        verified=avg_ratio >= min_support_ratio,
                        support_ratio=avg_ratio,
                    )
                )
            else:
                results.append(
                    CitationDetail(
                        tag=f"C{idx}",
                        parent_id="invalid",
                        article_title="Unknown",
                        section="Invalid Citation",
                        url="",
                        rerank_score=0.0,
                        verified=False,
                        support_ratio=0.0,
                    )
                )

        return results