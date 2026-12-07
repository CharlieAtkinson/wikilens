from unittest.mock import AsyncMock

from app.generation.service import ABSTENTION_MESSAGE, RAGService
from app.generation.verifier import CitationVerifier
from app.models.chat import RetrievalDiagnostics, RetrievedParent


def test_citation_verifier_flags_supported_and_hallucinated_tags() -> None:
    candidates = [
        RetrievedParent(
            parent_id="p1",
            article_title="Apollo 11",
            url="https://en.wikipedia.org/wiki/Apollo_11",
            heading_path=["Descent"],
            text="Program alarm 1202 occurred because the rendezvous radar overloaded the computer.",
            rerank_score=0.92,
        )
    ]
    verifier = CitationVerifier()
    answer = (
        "Program alarm 1202 happened when the rendezvous radar overloaded the computer [C1]. "
        "The crew also ate pizza on the moon [C9]."
    )

    citations = verifier.verify(answer, candidates)
    assert len(citations) == 2
    assert citations[0].tag == "C1"
    assert citations[0].verified is True
    assert citations[1].tag == "C9"
    assert citations[1].verified is False


async def test_rag_service_abstains_without_calling_llm() -> None:
    mock_retriever = AsyncMock()
    mock_retriever.retrieve_and_rerank.return_value = RetrievalDiagnostics(
        retrieval_ms=15.0,
        rerank_ms=20.0,
        abstained=True,
        top_rerank_score=0.11,
        candidates=[],
    )
    mock_cohere = AsyncMock()

    service = RAGService(retriever=mock_retriever, cohere_client=mock_cohere)
    resp = await service.answer_question("What serial number was the camera battery?")

    assert resp.abstained is True
    assert resp.answer == ABSTENTION_MESSAGE
    mock_cohere.chat.assert_not_called()