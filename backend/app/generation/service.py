import json
import time
from collections.abc import AsyncGenerator

import cohere
from cohere.types import (
    SystemChatMessageV2,
    TextAssistantMessageResponseContentItem,
    UserChatMessageV2,
)

from app.core.config import get_settings
from app.generation.prompts import SYSTEM_PROMPT, build_context_prompt
from app.generation.query_context import build_retrieval_query
from app.generation.verifier import CitationVerifier
from app.models.chat import ChatResponse
from app.retrieval.reranker import TwoStageRetriever

ABSTENTION_MESSAGE = (
    "I cannot answer this question based on the currently indexed Wikipedia articles. "
    "The retrieved passages did not meet the minimum relevance confidence threshold."
)


class RAGService:
    def __init__(
        self,
        retriever: TwoStageRetriever | None = None,
        cohere_client: cohere.AsyncClientV2 | None = None,
    ) -> None:
        self.settings = get_settings()
        self.retriever = retriever or TwoStageRetriever()
        self.cohere = cohere_client or cohere.AsyncClientV2(api_key=self.settings.cohere_api_key)
        self.verifier = CitationVerifier()

    async def answer_question(
        self,
        question: str,
        topic_filter: str | None = None,
    ) -> ChatResponse:
        t_start = time.perf_counter()
        retrieval_query = build_retrieval_query(question, topic_filter)
        diagnostics = await self.retriever.retrieve_and_rerank(
            query=retrieval_query,
            topic_filter=topic_filter,
        )

        if diagnostics.abstained or not diagnostics.candidates:
            total_ms = (time.perf_counter() - t_start) * 1000
            return ChatResponse(
                question=question,
                answer=ABSTENTION_MESSAGE,
                abstained=True,
                citations=[],
                generation_ms=0.0,
                total_ms=round(total_ms, 2),
                diagnostics=diagnostics,
            )

        t_gen = time.perf_counter()
        user_prompt = build_context_prompt(question, diagnostics.candidates)
        resp = await self.cohere.chat(
            model=self.settings.cohere_chat_model,
            messages=[
                SystemChatMessageV2(content=SYSTEM_PROMPT),
                UserChatMessageV2(content=user_prompt),
            ],
            temperature=0.1,
        )
        generation_ms = (time.perf_counter() - t_gen) * 1000

        text_parts = [
            item.text
            for item in (resp.message.content or [])
            if isinstance(item, TextAssistantMessageResponseContentItem)
        ]
        answer_text = "".join(text_parts).strip()
        citations = self.verifier.verify(answer_text, diagnostics.candidates)
        total_ms = (time.perf_counter() - t_start) * 1000

        return ChatResponse(
            question=question,
            answer=answer_text,
            abstained=False,
            citations=citations,
            generation_ms=round(generation_ms, 2),
            total_ms=round(total_ms, 2),
            diagnostics=diagnostics,
        )

    async def stream_answer(
        self,
        question: str,
        topic_filter: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """Streams Server-Sent Events (SSE) for the Next.js frontend."""
        t_start = time.perf_counter()
        retrieval_query = build_retrieval_query(question, topic_filter)
        diagnostics = await self.retriever.retrieve_and_rerank(
            query=retrieval_query,
            topic_filter=topic_filter,
        )

        if diagnostics.abstained or not diagnostics.candidates:
            yield f"data: {json.dumps({'type': 'token', 'content': ABSTENTION_MESSAGE})}\n\n"
            payload = {
                "type": "metadata",
                "abstained": True,
                "citations": [],
                "diagnostics": diagnostics.model_dump(),
                "total_ms": round((time.perf_counter() - t_start) * 1000, 2),
            }
            yield f"data: {json.dumps(payload)}\n\n"
            return

        t_gen = time.perf_counter()
        user_prompt = build_context_prompt(question, diagnostics.candidates)
        full_chunks: list[str] = []

        async for event in self.cohere.chat_stream(
            model=self.settings.cohere_chat_model,
            messages=[
                SystemChatMessageV2(content=SYSTEM_PROMPT),
                UserChatMessageV2(content=user_prompt),
            ],
            temperature=0.1,
        ):
            if (
                event.type == "content-delta"
                and event.delta
                and event.delta.message
                and event.delta.message.content
                and event.delta.message.content.text
            ):
                token = event.delta.message.content.text
                full_chunks.append(token)
                yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"

        generation_ms = (time.perf_counter() - t_gen) * 1000
        answer_text = "".join(full_chunks).strip()
        citations = self.verifier.verify(answer_text, diagnostics.candidates)

        metadata = {
            "type": "metadata",
            "abstained": False,
            "citations": [c.model_dump() for c in citations],
            "diagnostics": diagnostics.model_dump(),
            "generation_ms": round(generation_ms, 2),
            "total_ms": round((time.perf_counter() - t_start) * 1000, 2),
        }
        yield f"data: {json.dumps(metadata)}\n\n"