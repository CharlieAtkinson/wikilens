import hashlib

import tiktoken

from app.core.config import get_settings
from app.models.ingestion import ChildChunk, ParentChunk, ParsedArticle


class HierarchicalChunker:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.tokenizer = tiktoken.get_encoding("cl100k_base")

    def chunk_article(self, article: ParsedArticle) -> tuple[list[ParentChunk], list[ChildChunk]]:
        parents: list[ParentChunk] = []
        children: list[ChildChunk] = []

        for sec_idx, section in enumerate(article.sections):
            section_label = " > ".join(section.heading_path)
            parent_windows = self._split_by_tokens(
                section.content,
                max_tokens=self.settings.parent_chunk_tokens,
                overlap_tokens=60,
            )

            for p_idx, parent_text in enumerate(parent_windows):
                parent_id = self._make_id(
                    f"{article.title}:{article.revision_id}:{sec_idx}:{p_idx}"
                )
                parents.append(
                    ParentChunk(
                        parent_id=parent_id,
                        article_title=article.title,
                        revision_id=article.revision_id,
                        url=article.url,
                        heading_path=section.heading_path,
                        text=parent_text,
                    )
                )

                child_windows = self._split_by_tokens(
                    parent_text,
                    max_tokens=self.settings.child_chunk_tokens,
                    overlap_tokens=self.settings.child_chunk_overlap,
                )
                for c_idx, child_text in enumerate(child_windows):
                    chunk_id = self._make_id(f"{parent_id}:child:{c_idx}")
                    contextualized = (
                        f"[Article: {article.title} | Section: {section_label}]\n{child_text}"
                    )
                    children.append(
                        ChildChunk(
                            chunk_id=chunk_id,
                            parent_id=parent_id,
                            article_title=article.title,
                            revision_id=article.revision_id,
                            url=article.url,
                            heading_path=section.heading_path,
                            raw_text=child_text,
                            contextualized_text=contextualized,
                        )
                    )

        return parents, children

    def _split_by_tokens(self, text: str, max_tokens: int, overlap_tokens: int) -> list[str]:
        tokens = self.tokenizer.encode(text)
        if len(tokens) <= max_tokens:
            return [text]

        chunks: list[str] = []
        step = max(1, max_tokens - overlap_tokens)
        for start in range(0, len(tokens), step):
            window = tokens[start : start + max_tokens]
            chunks.append(self.tokenizer.decode(window).strip())
            if start + max_tokens >= len(tokens):
                break
        return chunks

    @staticmethod
    def _make_id(seed: str) -> str:
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]