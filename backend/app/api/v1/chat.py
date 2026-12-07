from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.generation.service import RAGService
from app.models.chat import ChatRequest, ChatResponse

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("", response_model=ChatResponse)
async def chat_endpoint(payload: ChatRequest) -> ChatResponse:
    service = RAGService()
    return await service.answer_question(
        question=payload.question,
        topic_filter=payload.topic_filter,
    )


@router.post("/stream")
async def chat_stream_endpoint(payload: ChatRequest) -> StreamingResponse:
    service = RAGService()
    return StreamingResponse(
        service.stream_answer(
            question=payload.question,
            topic_filter=payload.topic_filter,
        ),
        media_type="text/event-stream",
    )