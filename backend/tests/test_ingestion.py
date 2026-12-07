from app.ingestion.chunker import HierarchicalChunker
from app.ingestion.wiki_client import MediaWikiClient
from app.models.ingestion import ParsedArticle, SectionBlock


def test_html_section_and_table_parsing() -> None:
    sample_html = """
    <div class="mw-parser-output">
      <p>Apollo 11 was the first crewed lunar landing.<sup class="reference">[1]</sup></p>
      <h2>Crew<span class="mw-editsection">[edit]</span></h2>
      <table class="wikitable">
        <tr><th>Position</th><th>Astronaut</th></tr>
        <tr><td>Commander</td><td>Neil Armstrong</td></tr>
      </table>
      <h2>References</h2>
      <p>Should be skipped.</p>
    </div>
    """
    client = MediaWikiClient()
    sections = client.parse_html_sections(article_title="Apollo 11", html=sample_html)

    assert len(sections) == 2
    assert sections[0].heading_path == ["Apollo 11"]
    assert "crewed lunar landing." in sections[0].content
    assert sections[1].heading_path == ["Apollo 11", "Crew"]
    assert "| Commander | Neil Armstrong |" in sections[1].content


def test_parent_child_chunker_preserves_breadcrumbs() -> None:
    article = ParsedArticle(
        title="Apollo 11",
        page_id=1,
        revision_id=999,
        url="https://en.wikipedia.org/wiki/Apollo_11",
        sections=[
            SectionBlock(
                heading_path=["Mission", "Lunar descent"],
                content="Eagle separated from Columbia. " * 120,
            )
        ],
    )
    chunker = HierarchicalChunker()
    parents, children = chunker.chunk_article(article)

    assert len(parents) >= 1
    assert len(children) > len(parents)
    assert children[0].contextualized_text.startswith(
        "[Article: Apollo 11 | Section: Mission > Lunar descent]"
    )