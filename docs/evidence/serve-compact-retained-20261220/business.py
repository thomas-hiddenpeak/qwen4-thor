"""Exercise retained custom files in ordinary and beta compaction under a strict lease."""
import base64
from contextlib import closing
from copy import deepcopy
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl


def run(port, ca, keys, model, out, get, proc, ingress):
    root = Path(__file__).resolve().parents[2]
    issued = json.loads((root/'docs/evidence/serve-combined-delivery-20261217/issued.json').read_bytes())
    revision = str(issued['publication']['publication_revision'])
    assert revision == '794'
    result = dict(requests=[], answers={}, status='INCOMPLETE')
    context = ssl.create_default_context(cafile=ca)
    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200
    def call(name, path, payload=None, status=200, owner='alpha'):
        assert len(result['requests']) < 8
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        body = None
        if payload is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload, separators=(',', ':'), ensure_ascii=False).encode()
            (out/(name+'.request')).write_bytes(body)
        with closing(HTTPSConnection('127.0.0.1', port, timeout=84, context=context)) as client:
            client.request('POST' if body else 'GET', path, body, headers)
            response = client.getresponse()
            raw = response.read(2 << 20)
        assert len(raw) < 2 << 20 and not any(k.encode() in raw for k in keys.values())
        (out/(name+'.wire')).write_bytes(raw)
        result['requests'].append(dict(name=name, owner=owner, method='POST' if body else 'GET',
            path=path, actual=response.status, expected=status,
            request=hashlib.sha256(body or b'').hexdigest(), reply=hashlib.sha256(raw).hexdigest()))
        (out/'progress.json').write_text(json.dumps(result))
        print(name, response.status, flush=True)
        assert response.status == status, name
        check()
        return json.loads(raw)

    responses = '/v1/responses'
    compact = responses + '/compact'
    evidence = 'publication_revision = ' + revision + '\n'
    encoded = base64.b64encode(evidence.encode()).decode()
    question = dict(role='user', content='From the attached record, reply with the digits of publication_revision only.')
    for tag, suffix in [('standard', ''), ('beta', '?beta=true')]:
        user = dict(role='user', content='Read the project publication record with read_record.')
        custom = dict(type='custom_tool_call', id='cc_'+tag, call_id='c_'+tag, name='read_record',
                      input='publication_revision')
        answer = dict(type='custom_tool_call_output', id='out_'+tag, call_id=custom['call_id'],
                      output=[dict(type='input_file', filename='revision.txt',
                                   file_data='data:text/plain;base64,'+encoded)])
        prefix = [] if not suffix else [
            dict(role='user', content='Check the registered release for our handoff.'),
            dict(role='assistant', content='Here is the full registration record. '+json.dumps(issued['publication'],indent=2))]
        original = dict(model=model, instructions='Keep only the numeric publication revision in one sentence. Omit hashes and profile details.', input=[*prefix, user, custom, answer, question])
        if not suffix:
            original['input'].pop()
            original['instructions'] = 'Keep only the service intent in one sentence. Omit hashes and profile details.'
        source = 'beta-http' if suffix else 'combined-http'
        prior = (out.parent/source/(tag+'.request')).read_bytes()
        assert json.dumps(original, separators=(',', ':'), ensure_ascii=False).encode() == prior
        target = compact + suffix
        raw = call(tag, target, original)
        assert raw['object'] == 'response.compaction'
        usage = raw['usage']
        assert usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens']
        assert (usage['output_tokens'] > 0) == bool(prefix)
        output = raw['output']
        if suffix:
            assert output[-2]['role']=='user' and output[-2]['content'][0]['text']==question['content']
        history = output[:-2] if suffix else output[:-1]
        assert history[-2:] == [custom, answer], tag
        assert history[-3]['role'] == 'user' and history[-3]['content'][0]['text'] == user['content']
        seal = output[-1]
        assert seal['type'] == 'compaction' and seal['encrypted_content'].startswith('q4tc1:'+seal['id']+':q4t1:')
        resume = dict(model=model, input=output if suffix else [*output,question], max_output_tokens=64, temperature=0,
                      reasoning=dict(effort='none'), store=False)
        final = call(tag+'_resume', responses, resume)
        assert final['status'] == 'completed'
        text = ''.join(p['text'] for item in final['output'] if item['type']=='message'
                       for p in item['content'] if p['type']=='output_text').strip()
        result['answers'][tag] = text
        if not suffix:
            fault = call('cross_owner', responses, resume, status=400, owner='beta')
            assert fault['error']['code'] == 'invalid_encrypted_content'
            invalid = dict(custom, status='in_progress')
            fault = call('public_status', target, dict(model=model, input=[user,invalid,answer]), status=400)
            assert fault['error']['param'] == 'input[1].status'
        else:
            for name,bad in [('orphan', dict(answer, call_id='other')), ('duplicate', dict(answer, id='another'))]:
                invalid = [user,custom]+([answer] if name=='duplicate' else [])+[bad]
                fault = call(name, target, dict(model=model, input=invalid), status=400)
                assert fault['error']['param'].endswith('.call_id')
    assert result['answers'] == dict(standard=revision, beta=revision), result['answers']
    result['status'] = 'PASS'
    return result
