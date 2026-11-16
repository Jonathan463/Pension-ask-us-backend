import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
import httpx
from pension_ask_us.generation.generator import ExtractiveGenerator, OllamaGenerator, OpenAIGenerator, SYSTEM_PROMPT
from pension_ask_us.schemas import Chunk, RetrievedChunk
from pension_ask_us.services.ask_service import AskService

def result(identifier, url, score, text, position=0):
    return RetrievedChunk(chunk=Chunk(id=identifier, url=url, title=identifier, text=text, position=position), score=score)

def test_only_highest_article_is_generated_and_returned():
    other = result("other", "https://other", 0.4, "unrelated")
    top = result("top", "https://top", 0.9, "employer contribution", 1)
    employee = result("employee", "https://top", 0.7, "member contribution", 0)
    store = Mock(count=lambda: 3, article_chunks=lambda url: [top.chunk, employee.chunk])
    generator = ExtractiveGenerator()
    service = AskService(Mock(retrieve=lambda q,top_k: [other, top, employee]), generator, store)
    answer = service.ask("question")
    assert len(answer.sources) == 1
    assert answer.top_source.url == "https://top"
    assert answer.top_source.score == 0.9
    assert "member contribution" in answer.answer
    assert "employer contribution" in answer.answer
    assert "unrelated" not in answer.answer
    assert answer.generation_mode == "extractive"

def test_generator_accepts_vetted_multi_document_evidence():
    answer = ExtractiveGenerator().generate("question", [
        result("lower", "https://lower", 0.5, "wrong source"),
        result("top", "https://top", 0.9, "right source")])
    assert "right source" in answer and "wrong source" in answer

def test_no_evidence_does_not_call_model():
    generator = OllamaGenerator()
    with patch("httpx.Client") as client:
        assert generator.generate_result("question", []).mode == "no_evidence"
        client.assert_not_called()

def test_ollama_request_and_model_result():
    generator = OllamaGenerator()
    response = httpx.Response(200, request=httpx.Request("POST", "http://localhost/api/chat"), json={
        "message": {"content": "A detailed explanation."}, "done": True, "done_reason": "stop",
        "prompt_eval_count": 10, "eval_count": 5})
    with patch("httpx.Client") as client:
        client.return_value.__enter__.return_value.post.return_value = response
        answer = generator.generate_result("question", [result("top", "https://top", 0.9, "evidence")])
        payload = client.return_value.__enter__.return_value.post.call_args.kwargs["json"]
    assert answer.mode == "model"
    assert answer.answer == "A detailed explanation."
    assert payload["model"] == "qwen3:1.7b"
    assert payload["think"] is False
    assert payload["stream"] is False
    assert "evidence" in json.loads(payload["messages"][1]["content"])["evidence"]
    assert "employer rate" in SYSTEM_PROMPT

def test_local_failure_returns_single_article_with_fallback_status():
    generator = OllamaGenerator()
    with patch("httpx.Client", side_effect=httpx.ConnectError("offline")):
        answer = generator.generate_result("question", [result("top", "https://top", 0.9, "evidence")])
    assert answer.mode == "fallback"
    assert "evidence" in answer.answer

def test_truncated_local_generation_is_not_presented_as_complete():
    response = httpx.Response(200, request=httpx.Request("POST", "http://localhost/api/chat"), json={
        "message": {"content": "unfinished"}, "done": True, "done_reason": "length"})
    with patch("httpx.Client") as client:
        client.return_value.__enter__.return_value.post.return_value = response
        answer = OllamaGenerator().generate_result("question", [result("top", "https://top", 0.9, "evidence")])
    assert answer.mode == "fallback"

def test_openai_status_and_context_are_not_shared_across_requests():
    generator = OpenAIGenerator("test-key")
    generator._client = Mock()
    generator._client.chat.completions.create.return_value = SimpleNamespace(usage=None, choices=[
        SimpleNamespace(message=SimpleNamespace(content="Explanation"), finish_reason="stop")])
    assert generator.generate_result("question", [result("top", "https://top", 1, "evidence")]).mode == "model"
    generator._client.chat.completions.create.side_effect = RuntimeError("offline")
    assert generator.generate_result("question", [result("top", "https://top", 1, "evidence")]).mode == "fallback"


def test_structured_section_filter_excludes_employer_only_rates():
    from pension_ask_us.retrieval.evidence import assemble
    member = result("member", "https://top", 1, "Members pay based on earnings.")
    employer = result("employer", "https://top", 0.9, "Your employer pays 23.7%.")
    employer.chunk.section = "Employer contributions"
    store = Mock(article_chunks=lambda url: [member.chunk, employer.chunk])
    selected = assemble("How much do I contribute?", [member], store)
    assert [r.chunk.id for r in selected] == ["member"]


def test_polish_removes_repeated_sentences_without_inventing_content():
    from pension_ask_us.generation.generator import polish_text
    assert polish_text("Pay depends on earnings. Check the source.\n\nPay depends on earnings. Next step.") == "Pay depends on earnings. Check the source.\n\nNext step."
