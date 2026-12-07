from pydantic import BaseModel, Field


class SectionBlock(BaseModel):
    heading_path: list[str] = Field(
        default_factory=list,
        description="Hierarchy of headings, e.g. ['History', 'Early developments']",
    )
    content: str


class ParsedArticle(BaseModel):
    title: str
    page_id: int
    revision_id: int
    url: str
    sections: list[SectionBlock]
    linked_titles: list[str] = Field(default_factory=list)


class ParentChunk(BaseModel):
    parent_id: str
    article_title: str
    revision_id: int
    url: str
    heading_path: list[str]
    text: str


class ChildChunk(BaseModel):
    chunk_id: str
    parent_id: str
    article_title: str
    revision_id: int
    url: str
    heading_path: list[str]
    raw_text: str
    contextualized_text: str  # Includes [Article | Section] header for embedding


class IngestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=150, examples=["Apollo 11"])
    include_linked_articles: int = Field(default=0, ge=0, le=3)


class IngestResponse(BaseModel):
    topic: str
    revision_id: int
    cached: bool
    parent_chunks_count: int
    child_chunks_count: int
    linked_articles_ingested: list[str]