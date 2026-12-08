from __future__ import annotations

import re

_PRONOUN_PATTERN = re.compile(
    r"\b(it|its|they|them|their|theirs|this|that|these|those|he|him|his|she|her|hers)\b",
    re.IGNORECASE,
)


def build_retrieval_query(raw_query: str, active_topic: str | None) -> str:
    """Contextualize short or pronoun-heavy queries using the active indexed topic."""
    cleaned_query = raw_query.strip()
    if not active_topic:
        return cleaned_query

    topic = active_topic.strip()
    if not topic or topic.lower() in cleaned_query.lower():
        return cleaned_query

    is_short = len(cleaned_query.split()) <= 6
    has_pronoun = bool(_PRONOUN_PATTERN.search(cleaned_query))

    if is_short or has_pronoun:
        return f"Regarding {topic}: {cleaned_query}"
    return cleaned_query