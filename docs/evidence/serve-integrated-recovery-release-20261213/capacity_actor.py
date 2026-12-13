"""Run the official SDK on the public HTTP endpoint and verify the original wire."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUANCE = HERE.parent / 'serve-assistants-terminal-release-20261213/issued.json'
CLIENTS = HERE.parent / 'serve-assistants-terminal-release-20261213/registration/packages.json'
READER = 'tools/serve_responses/stream_client.mjs'
SCENARIO = HERE / 'reader.mjs'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def parse_stream(wire):
    frames = []
    for block in wire.replace('\r\n', '\n').strip().split('\n\n'):
        lines = [line for line in block.splitlines() if not line.startswith(':')]
        if not lines:
            continue
        name, payload = lines
        assert name.startswith('event: ') and payload.startswith('data: ')
        frames.append((name[7:], payload[6:]))
    assert frames.pop() == ('done', '[DONE]')
    return [(kind, json.loads(data)) for kind, data in frames]


def check_http(wire, sdk):
    import re
    rows = {r['name']: r for r in sdk['endpoint_receipts']}
    errors = {'bad_temperature':'temperature', 'bad_top_p':'top_p', 'bad_thread':'body'}
    extras = {'dispatch','reversed','swapped','history'} if 'visual' in sdk else set()
    assert set(rows) == set(wire) == extras | {'assistant','check_assistant','stream','message','step',
        'foreign','next_message','next_run','run','messages',*errors}
    assert len(rows) == sdk['requests'] == len(sdk['endpoint_receipts']) == 13 + len(extras)
    for name, row in rows.items():
        assert sha(wire[name].encode()) == row['sha256']
        assert row['http_status'] == (400 if name in errors else 404 if name == 'foreign' else 200)
    for name, param in errors.items():
        assert json.loads(wire[name])['error']['param'] == param
    assert rows['bad_thread']['request'] == 'null'
    assert '2.00000000000000000001' in rows['bad_temperature']['request']
    assert '1.00000000000000000001' in rows['bad_top_p']['request']
    bot = json.loads(wire['assistant'])
    assert bot == json.loads(wire['check_assistant']) and bot['id'] == sdk['assistant']
    assert (bot['temperature'],bot['top_p']) == (0,0.75)
    assert json.loads(wire['foreign'])['error']['code'] == 'object_not_found'
    for label, rid, mid, frame_count in (
        ('stream',sdk['id'],sdk['message'],sdk['events']),
        ('next_run',sdk['continuation'],sdk['continuation_message'],sdk['continuation_events'])):
        request=json.loads(rows[label]['request'])
        assert request['assistant_id']==bot['id'] and request['stream'] is True
        assert 'temperature' not in request and 'top_p' not in request
        events=parse_stream(wire[label])
        assert len(events)==frame_count and events[-1][0]=='thread.run.completed'
        run=events[-1][1]
        assert run['id']==rid and run['status']=='completed' and run['thread_id']==sdk['thread']
        assert (run['temperature'],run['top_p'])==(0,0.75)
        message,=[d for e,d in events if e=='thread.message.completed']
        parts=message['content']
        assert parts and all(p['type']=='text' for p in parts) and message['id']==mid and message['run_id']==rid
        text=''.join(p['text']['value'] for p in parts)
        delta=''.join(p['text']['value'] for e,d in events if e=='thread.message.delta'
                      for p in d['delta']['content'])
        assert text==delta and '<q4t_refusal>' not in text
        if label=='stream':
            assert message==json.loads(wire['message']) and sha(text.encode())==sdk['handover_sha256']
            step,=[d for e,d in events if e=='thread.run.step.completed']
            assert step==json.loads(wire['step']) and step['id']==sdk['step']
            paragraphs=re.split(r'\n\s*\n',text.strip())
            assert len(paragraphs)==sdk['paragraphs']==4
            for paragraph,pattern in zip(paragraphs,('readiness|ready|health','cancel','log','request')):
                assert re.search(pattern,paragraph,re.I)
        else:
            assert run==json.loads(wire['run']) and [message]==json.loads(wire['messages'])['data']
            assert text.strip()==sdk['answer'] and len(re.findall(r'[.!?](?=\s|$)',text.strip()))==1
            for term in ('774','STOPPED','13'):
                assert re.search(r'\b'+term+r'\b',text,re.I)
            assert 'file' in text.lower()
    assert sdk['stored_matches'] and sdk['reason']=='completed' and sdk['foreign_status']==404
    assert sdk['model_requests']==(5 if extras else 2) and sdk['invalid_requests']==3 and sdk['id']!=sdk['continuation']
    assert sdk['handover_type']=='text' and sdk['final_event']=='thread.run.completed'

    if extras:
        dispatch=json.loads(wire['dispatch'])
        calls=[v for v in dispatch['output'] if v['type']=='function_call']
        assert len(calls)==2 and all(v['name']=='read_panel' for v in calls)
        slots={v['call_id']:json.loads(v['arguments'])['slot'] for v in calls}
        assert set(slots.values())=={'alpha','beta'}
        proof=sdk['visual']
        assert list(slots)==proof['calls'] and list(reversed(slots))==proof['submitted']
        frames=[json.loads(l[6:]) for l in wire['reversed'].splitlines()
                if l.startswith('data: ') and l[6:]!='[DONE]']
        assert len(frames)==proof['frames'] and [v['sequence_number'] for v in frames]==list(range(len(frames)))
        assert frames[-1]['type']=='response.completed'
        requests={}
        for tag,data,expected in [('reversed',frames[-1]['response'],{'alpha':'red','beta':'green'}),
                                  ('swapped',json.loads(wire['swapped']),{'alpha':'green','beta':'red'})]:
            body=json.loads(rows[tag]['request'])
            assert data['previous_response_id']==body['previous_response_id']==dispatch['id']==proof['parent']
            assert data['status']=='completed' and [v['call_id'] for v in body['input']]==proof['submitted']
            requests[tag]=[v['output'][0]['image_url'] for v in body['input']]
            actual=json.loads(''.join(p['text'] for m in data['output'] if m['type']=='message'
                                     for p in m['content'] if p['type']=='output_text'))
            assert actual==expected==proof['ordinary' if tag=='reversed' else 'swapped']
            assert data['id']==proof['result' if tag=='reversed' else 'swap']
        assert requests['reversed']==requests['swapped'][::-1] and len(set(requests['reversed']))==2
        history=[v for v in json.loads(wire['history'])['data'] if v['type']=='function_call_output']
        assert [v['call_id'] for v in history]==proof['submitted']
        assert [v['output'][0]['image_url'] for v in history]==requests['reversed']


def run(port, certificate, keys, model, capacity, output, *, role, distribution, visual=False):
    sdk_plan = json.loads((ROOT / 'build/stored-tool-wire/sdk-plan.json').read_bytes())
    version = {'primary': '6.34.0', 'fallback': '7.47.0'}[role]
    pin = json.loads(CLIENTS.read_bytes())[role]['client_files'][READER]
    script = Path(distribution) / READER
    assert sha(script.read_bytes()) == pin
    issued = json.loads(ISSUANCE.read_bytes())['publication']
    args = dict(base=('https' if certificate else 'http') + f'://127.0.0.1:{port}/v1',
        sdk=sdk_plan['sdks']['node-' + version], keys=keys, reader=str(script), reader_sha256=pin,
        source_sha256=sha(ISSUANCE.read_bytes()), revision=issued['publication_revision'], desired=issued['desired'], protected_files=issued['protected_files'],
        model=model, capacity=capacity, output=str(output))
    if visual:
        import base64
        import tarfile
        saved = HERE.parent/'serve-responses-parallel-media-20261213/runs.tar.gz'
        with tarfile.open(saved) as archive:
            dispatch = json.load(archive.extractfile('run-03/required-explicit.request.json'))
            follow = json.load(archive.extractfile('run-03/pair-reversed.request.json'))
            images = {slot: 'data:image/png;base64,' + base64.b64encode(
                archive.extractfile('run-03/' + slot + '.png').read()).decode()
                for slot in ('alpha','beta')}
        args['visual'] = dict(dispatch=dispatch, images=images, follow={
            k:v for k,v in follow.items() if k not in ('input','previous_response_id','stream')})
    env = dict(os.environ, NO_PROXY='127.0.0.1')
    if certificate:
        env['NODE_EXTRA_CA_CERTS'] = str(certificate)
    raw = subprocess.check_output([sdk_plan['node'], SCENARIO], input=json.dumps(args).encode(),
                                  env=env, timeout=160)
    actual = json.loads(raw)
    assert actual['revision'] == 774 and actual['official_node'] == version and actual['reader_sha256'] == pin
    check_http(json.loads(gzip.decompress((output / 'http.json.gz').read_bytes())), actual)
    return actual
