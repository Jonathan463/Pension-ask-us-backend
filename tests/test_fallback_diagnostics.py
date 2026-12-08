import json
from unittest.mock import Mock, patch
import httpx
import pytest
from prometheus_client import REGISTRY
from pension_ask_us.generation.generator import OllamaGenerator, OpenAIGenerator, GenerationResult
from pension_ask_us.generation.validation import validate_numbers
from pension_ask_us.generation_diagnostics import GenerationRejected
from pension_ask_us.observability import request_id
from pension_ask_us.schemas import Chunk, RetrievedChunk, AskResponse, DocumentTable
from pension_ask_us.services.ask_service import AskService

@pytest.mark.parametrize('answer,evidence', [
    ('You earn £30,000.00.', 'You earn £30000.'),
    ('Pay: GBP 30000', 'Pay: £30,000'),
    ('The rate is 8.30 per cent.', 'The rate is 8.3%.'),
    ('The rate is 8.3 percent.', 'The rate is 8.30 %.'),
    ('The rate is .5%.', 'The rate is 0.50%.'),
    ('From 1 April 2026.', 'From 2026-04-01.'),
    ('From 01/04/2026.', 'From 1st April 2026.'),
    ('From 2026-04-01.', 'From 1 Apr 2026.'),
    ('In 2026.', 'From 1 April 2026.'),
    ('Wait 6 months.', 'Wait six months.'),
    ('Wait six months.', 'Wait 6 months.'),
    ('The amount is 30000.', 'The amount is £30,000.'),
    ('1. Wait 6 months.\n2. Check the source.', 'Wait six months.'),
    ('Between 20 and 30.', 'Between 20-30.'),
])
def test_equivalent_formats_are_accepted(answer,evidence):
    validate_numbers(answer,evidence)

@pytest.mark.parametrize('answer,evidence,reason', [
    ('You pay 8%.', 'You pay 18%.', 'unsupported_number'),
    ('You pay 8.3%.', 'You pay 18.3%.', 'unsupported_number'),
    ('You pay 18%.', '18 years of service.', 'unsupported_number'),
    ('You pay 18%.', 'A value of 18.', 'unsupported_number'),
    ('You earn £30001.', 'You earn £30000.', 'unsupported_number'),
    ('You earn £-30000.', 'You earn £30000.', 'unsupported_number'),
    ('You earn -£30000.', 'You earn £30000.', 'unsupported_number'),
    ('You pay -8.3%.', 'You pay 8.3%.', 'unsupported_number'),
    ('Wait 6 years.', 'Wait 6 months.', 'unsupported_number'),
    ('Wait 2 years.', 'Wait 24 months.', 'unsupported_number'),
    ('From 2 April 2026.', 'From 2026-04-01.', 'unsupported_date'),
    ('From 31 April 2026.', 'From 31 April 2026.', 'unsupported_date'),
    ('The number is 43.', 'Reference 143.', 'unsupported_number'),
    ('The year is 2026.', 'https://example.test/2026', 'unsupported_number'),
    ('The rate is 1,23%.', 'The rate is 1.23%.', 'unsupported_number'),
    ('The rate is 1e3%.', 'The rate is 1000%.', 'unsupported_number'),
])
def test_invented_values_or_units_remain_rejected(answer,evidence,reason):
    with pytest.raises(GenerationRejected) as error:
        validate_numbers(answer,evidence)
    assert error.value.reason == reason


def test_question_can_support_restating_pay_but_cannot_prove_a_rate():
    validate_numbers('Your pay is £30,000.', 'Rates depend on pay.', 'My pay is £30000.')
    with pytest.raises(GenerationRejected):
        validate_numbers('You contribute 99%.', 'Rates depend on pay.', 'Do I contribute 99%?')


def chunks():
    return [RetrievedChunk(chunk=Chunk(id='source',url='https://example.test/source',title='Source',
        text='Wait 6 months. Contributions depend on pay.'),score=0.9)]


def response(data=None,status=200):
    return httpx.Response(status,request=httpx.Request('POST','http://localhost/api/chat'),json=data)

@pytest.mark.parametrize('data,status,reason', [
    ({'done':True,'done_reason':'stop','message':{'content':''}},200,'empty_response'),
    ({'done':True,'done_reason':'length','message':{'content':'Wait'}},200,'incomplete_response'),
    ({'done':False,'message':{'content':'Wait'}},200,'incomplete_response'),
    ({'error':'not found'},404,'model_not_found'),
    ({'error':'service error'},500,'provider_error'),
    ({'done':True,'done_reason':'stop','message':{'content':'Wait 9 months.'}},200,'unsupported_number'),
    ({'done':True,'done_reason':'stop','message':{'content':'From 2027-04-01.'}},200,'unsupported_date'),
    ([],200,'invalid_response'),
])
def test_ollama_returns_specific_reason(data,status,reason):
    with patch('httpx.Client') as client:
        client.return_value.__enter__.return_value.post.return_value=response(data,status)
        result=OllamaGenerator().generate_result('Question',chunks())
    assert result.mode == 'fallback' and result.fallback_reason == reason
    assert '6 months' in result.answer

@pytest.mark.parametrize('error,reason', [
    (httpx.ConnectError('sensitive diagnostic'),'model_unreachable'),
    (httpx.ReadTimeout('sensitive diagnostic'),'model_timeout'),
])
def test_connection_and_timeout_are_distinguished(error,reason):
    with patch('httpx.Client',side_effect=error):
        result=OllamaGenerator().generate_result('Question',chunks())
    assert result.fallback_reason == reason


def test_busy_model_does_not_make_a_request():
    generator=OllamaGenerator()
    generator._slot=Mock()
    generator._slot.acquire.return_value=False
    with patch('httpx.Client') as client:
        result=generator.generate_result('Question',chunks())
    assert result.fallback_reason=='model_busy'
    client.assert_not_called()
    generator._slot.release.assert_not_called()


def test_logged_reason_is_correlated_without_logging_input_or_numbers(caplog):
    token=request_id.set('test-request-id')
    before=REGISTRY.get_sample_value('pension_generation_fallback_reason_total',{'provider':'ollama','reason':'unsupported_number'}) or 0
    try:
        with patch('httpx.Client') as client:
            client.return_value.__enter__.return_value.post.return_value=response({
                'done':True,'done_reason':'stop','message':{'content':'Private answer £12345.99.'}})
            result=OllamaGenerator().generate_result('PRIVATE QUESTION',chunks())
    finally: request_id.reset(token)
    event=json.loads(next(r.message for r in reversed(caplog.records) if 'generation_fallback' in r.message))
    assert event['reason']=='unsupported_number' and event['request_id']=='test-request-id'
    assert event['validation_kind']=='GBP' and event['provider']=='ollama'
    assert 'PRIVATE' not in caplog.text and '12345' not in caplog.text
    after=REGISTRY.get_sample_value('pension_generation_fallback_reason_total',{'provider':'ollama','reason':'unsupported_number'})
    assert after==before+1
    assert result.fallback_reason=='unsupported_number'


def test_reason_does_not_leak_to_a_later_successful_request():
    generator=OllamaGenerator()
    with patch('httpx.Client') as client:
        post=client.return_value.__enter__.return_value.post
        post.side_effect=[response(status=404),response({'done':True,'done_reason':'stop','message':{'content':'Wait six months.'}})]
        assert generator.generate_result('Question',chunks()).fallback_reason=='model_not_found'
        success=generator.generate_result('Question',chunks())
    assert success.mode=='model' and success.fallback_reason is None


def test_api_keeps_dated_table_and_selected_rate_on_generation_failure():
    table=DocumentTable(title='Member rates',headers=['Pensionable pay from 1 April 2026','Contribution rate'],
        rows=[['£28,855 to £35,155','8.3%']],effective_from='2026-04-01',source_url='https://example.test/source')
    item=chunks()[0]
    item.chunk.table=table
    item.chunk.kind='table'
    generator=Mock()
    generator.generate_result.return_value=GenerationResult('Source evidence.','fallback','model_timeout')
    with patch('pension_ask_us.services.ask_service.assemble',return_value=[item]):
        answer=AskService(Mock(retrieve=lambda q,top_k:[item]),generator,Mock(count=lambda:1)).ask(
            'My annual pensionable pay is £30000 in 2026')
    assert answer.fallback_reason=='model_timeout' and answer.selected_rate=='8.3%'
    assert answer.evidence_tables==[table] and len(answer.sources)==1


def test_response_consistency_has_its_own_reason():
    answer=AskResponse(question='Question',answer='The table below is provided.',sources=[],generation_mode='model')
    assert answer.fallback_reason=='missing_table' and answer.generation_mode=='no_evidence'


def test_http_response_and_fallback_log_share_request_id(monkeypatch,caplog):
    from fastapi.testclient import TestClient
    from pension_ask_us.api import dependencies as deps
    from pension_ask_us.api.app import create_app
    from pension_ask_us.config import Settings
    monkeypatch.setattr(deps,'_settings',lambda:Settings(_env_file=None))
    app=create_app()
    item=chunks()[0]
    service=AskService(Mock(retrieve=lambda q,top_k:[item]),OllamaGenerator(),
                       Mock(count=lambda:1,article_chunks=lambda url:[item.chunk]))
    app.dependency_overrides[deps.get_ask_service]=lambda:service
    # Mock the model boundary, not httpx.Client used internally by TestClient.
    original=httpx.Client.post
    def intercept(client,url,*args,**kwargs):
        if str(url).endswith('/api/chat'):
            return response(status=404)
        return original(client,url,*args,**kwargs)
    with TestClient(app) as client, patch.object(httpx.Client,'post',intercept):
        api_response=client.post('/ask',json={'question':'How long must I wait?'})
    assert api_response.status_code==200
    assert api_response.json()['fallback_reason']=='model_not_found'
    event=json.loads(next(r.message for r in reversed(caplog.records) if 'generation_fallback' in r.message))
    assert event['request_id']==api_response.headers['X-Request-ID']
