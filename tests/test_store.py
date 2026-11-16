"""Real Chroma storage tests, isolated from the user's index."""
import pytest
pytest.importorskip("chromadb")
from pension_ask_us.vector_store.store import ChromaVectorStore
from pension_ask_us.schemas import Chunk
from pension_ask_us.exceptions import VectorStoreError

def chunk(identifier):
    return Chunk(id=identifier, url="https://example.test/" + identifier, title=identifier, text=identifier)

def test_publication_persists_and_retains_previous_collection(tmp_path):
    store = ChromaVectorStore(tmp_path, "test_articles")
    store.add([chunk("old")], [[1., 0.]])
    store.replace([chunk("new")], [[0., 1.]])
    assert store.query([0., 1.], 20)[0].chunk.id == "new"
    reopened = ChromaVectorStore(tmp_path, "test_articles")
    assert reopened.query([0., 1.], 20)[0].chunk.id == "new"
    assert store._client.get_collection("test_articles").count() == 1

def test_failed_staging_retains_published_index(tmp_path):
    store = ChromaVectorStore(tmp_path, "test_articles")
    store.add([chunk("old")], [[1., 0.]])
    with pytest.raises(VectorStoreError):
        store.replace([chunk("duplicate"), chunk("duplicate")], [[0., 1.], [0., 1.]])
    assert store.query([1., 0.], 1)[0].chunk.id == "old"
    assert not store._pointer.exists()


def test_article_expansion_returns_only_winner_in_document_order(tmp_path):
    store = ChromaVectorStore(tmp_path, "test_articles")
    first = Chunk(id="first", url="https://winner", title="Winner", text="member", position=0)
    second = Chunk(id="second", url="https://winner", title="Winner", text="employer", position=1)
    store.add([second, chunk("other"), first], [[1., 0.], [0., 1.], [1., 0.]])
    assert [c.id for c in store.article_chunks("https://winner")] == ["first", "second"]


def test_link_and_table_metadata_round_trip(tmp_path):
    from pension_ask_us.schemas import DocumentLink, DocumentTable
    store = ChromaVectorStore(tmp_path, "test_articles")
    c = chunk("structured")
    c.links = [DocumentLink(url="https://example.test/rates",label="Rates",section="Member")]
    c.kind = "table"
    c.table = DocumentTable(title="Rates", headers=["Pay", "Rate"], rows=[["£1", "5%"]], effective_from="2026-04-01", source_url=c.url)
    store.replace([c], [[1., 0.]])
    loaded = store.article_chunks(c.url)[0]
    assert loaded.links == c.links and loaded.table == c.table
