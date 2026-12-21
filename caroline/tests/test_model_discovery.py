"""Managed catalogs: synthetic values and no live upstream traffic."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import secrets
from types import SimpleNamespace
import urllib.parse
import urllib.request

import pytest

import model_registry as registry
from model_registry import ModelServiceRegistry, RegistryError, discover_models


def add(reg, **changes):
    return reg.create_connection(**dict(dict(service_id='openrouter', engines=['pi'],
        models=['test-model'], protocol='chat_completions'), **changes))


def test_automatic_name_is_stable_across_retries_and_edits(tmp_path):
    reg = ModelServiceRegistry(tmp_path)
    first = add(reg, operation_id='one')
    assert first['alias'] == 'OpenRouter'
    second = add(reg, operation_id='two')
    assert second['alias'] == 'OpenRouter 2'
    assert add(reg, operation_id='two') == second
    assert [r['alias'] for r in reg.list_connections()] == ['OpenRouter 1','OpenRouter 2']
    saved = reg.resolve_route(first['routes'][0]['route_id'],route_epoch=1,engine='pi')
    assert saved['alias']=='OpenRouter 1' and saved['connection_id']==first['connection_id']
    reg.rename_connection(second['connection_id'], 'Work', expected_revision=1)
    assert [r['alias'] for r in reg.list_connections()] == ['OpenRouter','Work']
    third = add(reg)
    reg.set_status(third['connection_id'],'removed',expected_revision=1)
    assert [r['alias'] for r in reg.list_connections()] == ['OpenRouter','Work']
    assert reg.list_connections()[0]['route_epoch']==1


def test_keep_explicit_names_and_use_domain_for_gateways(tmp_path):
    reg = ModelServiceRegistry(tmp_path)
    add(reg, alias='OpenRouter')
    add(reg, alias='OpenRouter 1')
    assert add(reg)['alias']=='OpenRouter 2'
    assert add(reg, service_id='custom', base_url='https://API.Example.com:8443/chat/v1')['alias']=='api.example.com'
    assert add(reg, service_id='custom', base_url='https://api.example.com/v2')['alias']=='api.example.com 2'
    assert [x['alias'] for x in reg.list_connections()][:2]==['OpenRouter','OpenRouter 1']


def test_concurrent_automatic_names(tmp_path):
    reg = ModelServiceRegistry(tmp_path)
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda _: add(reg), range(9)))
    assert {r['alias'] for r in reg.public_catalog()} == {f'OpenRouter {i}' for i in range(1,10)}


class Response(BytesIO):
    status = 200


def mock_pages(monkeypatch, *pages):
    calls = []
    def send(req,timeout):
        calls.append(req)
        return Response(json.dumps(pages[len(calls)-1]).encode())
    def build(handler):
        assert handler.redirect_request(None,None,None,None,None,None) is None
        return SimpleNamespace(open=send)
    monkeypatch.setattr(urllib.request,'build_opener',build)
    return calls


def test_large_openrouter_response_ids_only(monkeypatch):
    secret = secrets.token_hex(20)
    calls = mock_pages(monkeypatch,{'data':[
        {'id':'vendor/one:free', 'description':'x'*400000}, {'id':'vendor/one:free'},
        {'id':'vendor/two'}, {'id':'image-only','architecture':{'output_modalities':['image']}},
        {'id':'<invalid>'},{'id':secret}, {'id':'whisper-1'},None]})
    result = discover_models('openrouter','chat_completions',secret)
    assert calls[0].full_url=='https://openrouter.ai/api/v1/models'
    assert calls[0].get_method()=='GET' and calls[0].data is None
    assert result['models']==['vendor/one:free','vendor/two'] and result['model_count']==2
    assert secret not in str(result)


def test_provider_specific_pagination_and_no_retarget(monkeypatch):
    key = secrets.token_hex(20)
    calls = mock_pages(monkeypatch, {'models':[{'name':'models/sample','supportedGenerationMethods':['generateContent']}],
        'nextPageToken':'cursor&more'}, {'models':[{'name':'models/embedding','supportedGenerationMethods':['embedContent']},
        {'name':'models/demo'}]})
    assert discover_models('gemini','google_generative_ai',key)['models']==['sample','demo']
    assert all(r.get_header('X-goog-api-key')==key for r in calls)
    assert 'pageToken=cursor%26more' in calls[-1].full_url
    calls = mock_pages(monkeypatch, {'data':[{'id':'first'}], 'has_more':True, 'last_id':'first',
        'next':'https://unexpected.example'}, {'data':[{'id':'second'}]})
    assert discover_models('anthropic','anthropic_messages',key)['models']==['first','second']
    assert all(r.full_url.startswith('https://api.anthropic.com/v1/models?') and r.get_header('X-api-key')==key for r in calls)
    assert 'after_id=first' in calls[-1].full_url
    calls = mock_pages(monkeypatch, {'data':[]})
    assert discover_models('custom','responses',key,'https://example.com/v1')['category']=='empty_catalog'
    for bad in ['https://elsewhere.example','https://api.openai.com/different']:
        with pytest.raises(RegistryError):
            discover_models('openai','responses',key,bad)
    assert len(calls)==1


def test_preview_requires_local_settings_and_never_saves(tmp_path,monkeypatch):
    import deskcfg
    from system import api
    monkeypatch.setattr(deskcfg,'DATA_HOME',str(tmp_path))
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(tmp_path/'vault'/'test.json'))
    path='/workbench/model-services/discover'
    assert api.owns(path,'POST')
    reg=registry.default_registry(tmp_path)
    calls=mock_pages(monkeypatch,{'data':[{'id':'chat'}]},{'data':[{'id':'changed'}]})
    key=secrets.token_hex(20)
    request={'service_id':'openai','protocol':'responses','secret':key}
    def post(body, local=True, header=True, site='same-origin',target=path):
        raw=json.dumps(body).encode()
        headers={'Content-Length':str(len(raw)),'Sec-Fetch-Site':site}
        if header: headers['X-Caroline-Settings']='1'
        h=SimpleNamespace(headers=headers,_lan_local_request=lambda:local,rfile=BytesIO(raw),
                          _send_json=lambda result,status=200:(status,result))
        return api.handle(h,target,'','POST')
    for options in ({'local':False},{'header':False},{'site':'cross-site'}):
        assert post(request,**options)[0]==403
    assert not calls
    assert post(request)[1]['models']==['chat']
    assert not reg.list_connections() and not reg.secrets.path.exists()
    status,created=post(dict(request,models=['chat'],engines=['pi']),target='/workbench/model-services/connections')
    assert status==201 and created['alias']=='OpenAI'
    saved={'connection_id':created['connection_id'],'expected_revision':1}
    assert post(dict(saved,base_url='https://unexpected.example'))[0]==400
    assert post(dict(saved,expected_revision=2))[0]==409
    assert len(calls)==1
    assert post(saved)[1]['models']==['changed'] and reg.list_connections()[0]['models']==['chat']
    assert all(r.full_url=='https://api.openai.com/v1/models' for r in calls)
