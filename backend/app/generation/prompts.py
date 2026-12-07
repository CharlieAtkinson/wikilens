from app.models.chat import RetrievedParent

SYSTEM_PROMPT = """You are WikiLens, a strictly grounded Wikipedia research assistant.
Answer the user's question using ONLY the provided context passages below.

Rules:
1. Every factual claim MUST be followed by an inline citation matching the passage ID, e.g. [C1] or [C2][C3].
2. Do NOT use outside knowledge, assumptions, or extrapolate beyond what is explicitly written in the passages.
3. If the passages do not contain enough information to answer the question completely, state clearly what is missing rather than guessing.
4. Keep answers concise, clear, and well-structured."""


def build_context_prompt(question: str, candidates: list[RetrievedParent]) -> str:
    blocks: list[str] = []
    for idx, chunk in enumerate(candidates, start=1):
        section = " > ".join(chunk.heading_path)
        blocks.append(
            f"[C{idx}] Article: {chunk.article_title} | Section: {section}\n{chunk.text}"
        )

    joined_context = "\n\n---\n\n".join(blocks)
    return f"Context Passages:\n\n{joined_context}\n\nQuestion: {question}"