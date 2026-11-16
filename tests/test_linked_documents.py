from datetime import date
from unittest.mock import Mock
import pytest
from pension_ask_us.ingestion.cleaner import HtmlCleaner, canonical_url
from pension_ask_us.ingestion.chunker import TextChunker
from pension_ask_us.ingestion.pipeline import IngestionPipeline
from pension_ask_us.schemas import Chunk, DocumentLink, RetrievedChunk, DocumentTable
from pension_ask_us.retrieval.evidence import assemble, choose_tables, select_member_rate
from pension_ask_us.exceptions import IngestionFailedError, ArticleFetchError

FAQ = "https://faq.nhsbsa.nhs.uk/knowledgebase/article/test"
RATE = "https://www.nhsbsa.nhs.uk/member-hub/rates"
HTML = """<html><h1>Contribution information</h1><nav><a href='/unrelated'>Menu</a></nav><article>
<h2>Member contributions</h2><p>Your contributions depend on your pensionable pay. <a href='https://www.nhsbsa.nhs.uk/member-hub/rates#table'>View contribution rates</a></p>
<h2>Your contributions from 1 April 2026</h2><table><tr><th>Pensionable pay from 1 April 2026</th><th>Contribution rate</th></tr>
<tr><td>Up to £13,259</td><td>5.2%</td></tr><tr><td>£13,260 to £28,854</td><td>6.5%</td></tr><tr><td>£28,855 and above</td><td>8.3%</td></tr></table>
<h2>Previous contributions from 1 April 2025</h2><table><tr><th>Pensionable pay from 1 April 2025</th><th>Contribution rate</th></tr><tr><td>Up to £27,797</td><td>6.5%</td></tr></table></article></html>"""

def test_link_destinations_and_section_context_survive_extraction():
    article = HtmlCleaner().clean(FAQ, HTML)
    assert [(l.url,l.label) for l in article.links] == [(RATE,"View contribution rates")]
    assert article.links[0].section == "Member contributions"
    assert article.content_hash and article.fetched_at

def test_table_chunks_keep_headers_rows_and_dates_together():
    article = HtmlCleaner().clean(FAQ, HTML)
    chunks = TextChunker(chunk_size=250, chunk_overlap=0).chunk(article)
    tables = [c for c in chunks if c.kind == "table"]
    assert {c.table.effective_from for c in tables} == {"2026-04-01", "2025-04-01"}
    for c in tables:
        assert c.table.headers[0] in c.text
        assert c.table.effective_from in c.text
        assert all(cell in c.text for row in c.table.rows for cell in row)
    assert len({c.id for c in chunks}) == len(chunks)

def evidence():
    article = HtmlCleaner().clean(RATE, HTML)
    return [RetrievedChunk(chunk=c, score=0.8) for c in TextChunker().chunk(article)]

def test_current_and_historical_tables_are_not_mixed():
    assert choose_tables(evidence(), "my contribution", date(2026,11,16))[0].effective_from == "2026-04-01"
    assert choose_tables(evidence(), "my contribution in 2025", date(2026,11,16))[0].effective_from == "2025-04-01"
    assert choose_tables(evidence(), "my contribution in 2023", date(2026,11,16)) == []

@pytest.mark.parametrize("pay,expected", [(13259,"5.2%"),(13260,"6.5%"),(28854,"6.5%"),(28855,"8.3%")])
def test_salary_band_boundaries(pay,expected):
    table = choose_tables(evidence(), "contribution", date(2026,11,16))
    assert select_member_rate(f"My annual pensionable pay is £{pay}",table) == expected

def test_monthly_salary_is_not_assumed_annual():
    assert select_member_rate("I earn £2000 monthly", choose_tables(evidence(), "2026")) is None

def test_linked_rate_table_is_used_even_if_not_in_vector_top_k():
    faq = Chunk(id="faq",url=FAQ,title="Contributions",text="Your pension contributions depend on pay.",
        links=[DocumentLink(url=RATE,label="View contribution rates")])
    rate_chunks = [r.chunk for r in evidence()]
    store = Mock(article_chunks=lambda url: [faq] if url == FAQ else rate_chunks if url == RATE else [])
    selected = assemble("How much do I contribute in 2026?", [RetrievedChunk(chunk=faq,score=0.9)], store)
    assert {r.chunk.url for r in selected} == {FAQ,RATE}
    assert {r.chunk.table.effective_from for r in selected if r.chunk.table} == {"2026-04-01"}

def test_crawler_follows_approved_link_and_reports_skipped_documents(tmp_path):
    root = HTML.replace('</article>', '<a href="https://evil.example/steal">Outside</a><a href="https://www.nhsbsa.nhs.uk/sites/file.pdf">PDF</a></article>')
    fetcher = Mock(fetch=lambda url: root if url==FAQ else HTML, can_fetch=lambda url: True)
    store = Mock()
    pipeline = IngestionPipeline(Mock(urls=lambda:[FAQ]), fetcher, HtmlCleaner(), TextChunker(),
        Mock(embed=lambda texts:[[1,0] for _ in texts]), store, max_depth=1, report_path=tmp_path/'report.json')
    result = pipeline.run()
    assert result.articles_ingested == 2
    assert result.coverage["published"] is True
    reasons = {p["reason"] for p in result.coverage["pages"]}
    assert "outside_scope" in reasons and "unsupported_document_type" in reasons
    store.reset.assert_not_called()
    assert (tmp_path/'report.json').exists()

def test_required_source_failure_keeps_published_store():
    fetcher = Mock(fetch=Mock(side_effect=ArticleFetchError("failed")), can_fetch=lambda url:True)
    store=Mock()
    pipeline=IngestionPipeline(Mock(urls=lambda:[FAQ]),fetcher,HtmlCleaner(),TextChunker(),Mock(),store)
    with pytest.raises(IngestionFailedError): pipeline.run()
    store.replace.assert_not_called()
    assert not pipeline.coverage["published"]

def test_url_canonicalization_removes_fragment_without_expanding_scope():
    assert canonical_url(RATE+'/#section') == RATE
    with pytest.raises(ValueError): canonical_url('https://user:password@www.nhsbsa.nhs.uk/x')


def test_member_rate_table_is_not_used_for_employer_question():
    assert choose_tables(evidence(), "How much does my employer contribute?", date(2026,11,16)) == []


def test_salary_selection_requires_one_explicit_annual_pensionable_amount():
    tables=choose_tables(evidence(), "2026")
    assert select_member_rate("My take-home pay is £30000", tables) is None
    assert select_member_rate("My annual pensionable pay changed from £20000 to £30000", tables) is None


def test_member_table_explanation_cannot_introduce_employer_policy_claim():
    from pension_ask_us.generation.generator import scope_answer
    text = "Your rate depends on pensionable pay. Employer rates depend on employer policy."
    assert scope_answer(text, "How much do I contribute?", evidence()) == "Your rate depends on pensionable pay."
    assert "employer policy" in scope_answer(text, "What does my employer contribute?", evidence())
