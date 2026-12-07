from pydantic import BaseModel, Field


class RetrievedParent(BaseModel):
    parent_id: str
    article_title: str
    url: str
    heading_path: list[str]
    text: str
    rrf_score: float = 0.0
    rerank_score: float = 0.0


class RetrievalDiagnostics(BaseModel):
    retrieval_ms: float
    rerank_ms: float
    abstained: bool
    top_rerank_score: float
    candidates: list[RetrievedParent] = Field(default_factory=list)


class CitationDetail(BaseModel):
    tag: str
    parent_id: str
    article_title: str
    section: str
    url: str
    rerank_score: float
    verified: bool
    support_ratio: float


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    topic_filter: str | None = Field(
        default=None,
        description="Optional exact Wikipedia article title to scope search",
    )


class ChatResponse(BaseModel):
    question: str
    answer: str
    abstained: bool
    citations: list[CitationDetail]
    generation_ms: float
    total_ms: float
    diagnostics: RetrievalDiagnostics