"""Bounded native Responses audio acceptance through a TLS/API-key listener."""
import array
import base64
import gzip
import hashlib
from http.client import HTTPSConnection
import io
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import time
import wave

HERE = Path(__file__).resolve().parent
LIMIT = 8 * 1024 * 1024
SPOKEN = 'Hello, world.'
PROMPT = 'Reply with exactly this sentence, including punctuation: Hello, world.'
AUDIO = {'voice': 'Ryan', 'format': 'pcm16'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unpack(raw):
    rows = []
    for block in raw.replace(b'\r\n', b'\n').split(b'\n\n'):
        if not block.strip() or block.startswith(b':'):
            continue
        name, line = block.splitlines()
        assert name.startswith(b'event: ') and line.startswith(b'data: ')
        event = json.loads(line[6:])
        assert event['type'] == name[7:].decode()
        rows.append(event)
    return rows


def run(port, ca, keys, sdks, dest):
    ctx = ssl.create_default_context(cafile=ca)
    base = f'https://127.0.0.1:{port}/v1'
    requests = []
    def call(label, method, path, body=None, *, role='alpha', status=200,
             content='application/json'):
        headers = {'Authorization': 'Bearer ' + keys[role]}
        if body is not None:
            headers['Content-Type'] = content
        payload = json.dumps(body).encode() if isinstance(body, dict) else body
        conn = HTTPSConnection('127.0.0.1', port, context=ctx, timeout=150)
        try:
            conn.request(method, '/v1' + path, payload, headers)
            received = conn.getresponse()
            raw = received.read(LIMIT + 1)
            assert len(raw) <= LIMIT
            requests.append(dict(label=label, method=method, path=path, role=role,
                                 status=received.status, sha256=digest(raw)))
            (dest/(label+'.wire.gz')).write_bytes(gzip.compress(raw, mtime=0))
            if received.status != status:
                raise RuntimeError(f'{label}: {received.status}: {raw[:400]!r}')
            return raw
        finally:
            conn.close()

    capability = json.loads(call('capabilities', 'GET', '/capabilities'))
    model = capability['model']
    assert capability['responses']['audio_output']['enabled']
    common = dict(base=base, ca=ca, model=model, input=PROMPT)
    def sdk(label, operation, identity=None):
        runtime = sdks['sdks'][label]
        is_node = label.startswith('node-')
        cmd = ([sdks['node'], str(HERE/'sdk_reader.mjs')] if is_node
               else [runtime, str(HERE/'sdk_reader.py')])
        plan = dict(common, operation=operation, id=identity, sdk=runtime)
        env = dict(os.environ, Q4T_AUDIO_TEST_KEY=keys['alpha'],
                   NODE_EXTRA_CA_CERTS=ca, NO_PROXY='127.0.0.1')
        proc = subprocess.run(cmd, input=json.dumps(plan), capture_output=True,
                              text=True, timeout=169, env=env)
        if proc.returncode:
            detail = proc.stderr[-2400:].replace(keys['alpha'], '<key>')
            raise RuntimeError(f'{label} {operation}: {detail}')
        obj = json.loads(proc.stdout)
        assert obj['version'] == label.split('-', 1)[1]
        return obj

    observed = {}
    created = sdk('python-3.55.1', 'create')
    observed['python-3.55.1'] = created
    identity = created['id']
    path = '/responses/' + identity
    rows = unpack(call('replay', 'GET', path+'?stream=true&include_obfuscation=false'))
    types = [e['type'] for e in rows]
    assert [e['sequence_number'] for e in rows] == list(range(len(rows)))
    assert types[0] == 'response.created' and types[-1] == 'response.completed'
    encoded = ''.join(e['delta'] for e in rows if e['type'] == 'response.audio.delta')
    transcript = ''.join(e['delta'] for e in rows if e['type'] == 'response.audio.transcript.delta')
    pcm = base64.b64decode(encoded, validate=True)
    assert base64.b64encode(pcm).decode() == encoded and len(pcm) % 2 == 0
    for t in ('response.audio.done','response.audio.transcript.done'):
        assert types.count(t) == 1 and rows[types.index(t)].keys() == {'sequence_number','type'}
    assert types.index('response.audio.delta') < types.index('response.audio.done')
    assert types.index('response.audio.transcript.delta') < types.index('response.audio.transcript.done')
    assert max(i for i,t in enumerate(types) if t.startswith('response.audio.')) < len(rows)-1
    samples = array.array('h', pcm)
    rms = (sum(float(x)*x for x in samples)/len(samples))**0.5
    assert len(samples) >= 2400 and rms > 30 and max(samples) > 50 and min(samples) < -50
    resource = json.loads(call('stored', 'GET', path))
    assert resource == rows[-1]['response'] and resource['id'] == identity
    assert resource['q4t_audio'] == dict(format='pcm16', sample_rate_hz=24000,channels=1,
                                          data=encoded,sha256=digest(pcm),transcript=transcript)
    rendered = ''.join(p['text'] for item in resource['output'] if item['type']=='message'
                       for p in item['content'] if p['type']=='output_text')
    assert transcript == rendered and re.findall(r'[a-z]+', transcript.lower()) == ['hello','world']
    cursor = types.index('response.audio.delta')
    suffix = unpack(call('suffix','GET',path+f'?stream=true&starting_after={cursor}&include_obfuscation=false'))
    assert suffix==rows[cursor+1:]
    call('foreign','GET',path+'?stream=true',role='beta',status=404)
    for label in sdks['sdks']:
        if label not in observed:
            observed[label] = sdk(label,'retrieve',identity)
    for reader in observed.values():
        assert reader['id']==identity and reader['sha256']==digest(pcm) and reader['transcript']==transcript
        assert [e['type'] for e in reader['rows']]==types
        assert [e['sequence'] for e in reader['rows']]==list(range(len(rows)))
    (dest/'readers.json').write_text(json.dumps(observed,indent=2)+'\n')

    options = dict(model=model,temperature=0,reasoning={'effort':'none'},q4t_audio=AUDIO)
    ordinary = json.loads(call('nonstream','POST','/responses',dict(options,input=PROMPT,
                               max_output_tokens=1600,store=False)))
    assert ordinary['status']=='completed' and ordinary['q4t_audio']['transcript']==transcript
    assert digest(base64.b64decode(ordinary['q4t_audio']['data'],validate=True))==ordinary['q4t_audio']['sha256']
    call('unretained','GET','/responses/'+ordinary['id'],status=404)
    exhausted = json.loads(call('budget','POST','/responses',dict(options,input=PROMPT,
                                max_output_tokens=20,store=False)))
    assert exhausted['status']=='incomplete' and exhausted['incomplete_details']['reason']=='max_output_tokens'
    assert 'q4t_audio' not in exhausted and exhausted['usage']['output_tokens']<=20

    # Wait for actual output before cancelling. The live subscriber stays
    # attached until the authenticated cancellation response wins.
    start = dict(options,input='Read exactly: The project team checked the lights and tested the sound on a quiet morning before opening the room for visitors.',max_output_tokens=3000,
                 stream=True,stream_options={'include_obfuscation':False},background=True,store=True)
    conn = HTTPSConnection('127.0.0.1',port,context=ctx,timeout=145)
    prefix = bytearray()
    try:
        conn.request('POST','/v1/responses',json.dumps(start),
                     {'Content-Type':'application/json','Authorization':'Bearer '+keys['alpha']})
        stream=conn.getresponse()
        assert stream.status==200, stream.read(350)
        cancel_id=None
        while len(prefix)<LIMIT:
            line=stream.readline(512*1024)
            if not line:break
            prefix.extend(line)
            if line.strip() or not prefix: continue
            events=unpack(bytes(prefix))
            if not events:continue
            if not cancel_id:cancel_id=events[0]['response']['id']
            if events[-1]['type']=='response.audio.delta':
                cancelled=json.loads(call('cancel','POST','/responses/'+cancel_id+'/cancel'))
                assert cancelled['status']=='cancelled',cancelled['status']
                break
        else:raise ValueError('cancel subscription exceeds bound')
        assert cancel_id and any(e['type']=='response.audio.delta' for e in unpack(bytes(prefix)))
    finally:
        conn.close()
    (dest/'cancel-prefix.wire.gz').write_bytes(gzip.compress(prefix,mtime=0))
    last=json.loads(call('cancelled','GET','/responses/'+cancel_id))
    assert last['status']=='cancelled' and 'q4t_audio' not in last
    cancelled_events=unpack(call('cancel-replay','GET','/responses/'+cancel_id+'?stream=true&include_obfuscation=false'))
    assert cancelled_events[:len(unpack(bytes(prefix)))]==unpack(bytes(prefix))
    assert not any(e['type'] in ('response.completed','response.audio.done') for e in cancelled_events)

    chat=json.loads(call('chat','POST','/chat/completions',dict(
        model=model,messages=[dict(role='user',content=PROMPT)],temperature=0,
        reasoning_effort='none',max_completion_tokens=1600,
        modalities=['text','audio'],audio=AUDIO)))
    message=chat['choices'][0]['message']
    assert message['audio']['transcript']==message['content']
    assert re.findall(r'[a-z]+',message['content'].lower())==['hello','world']
    assert len(base64.b64decode(message['audio']['data'],validate=True))>4800

    recording=io.BytesIO()
    with wave.open(recording,'wb') as writer:
        writer.setparams((1,2,24000,0,'NONE','not compressed'))
        writer.writeframes(pcm)
    boundary='q4t-responses-audio'
    parts=[]
    for name,value in (('model','qwen3-asr-0.6b'),('response_format','json')):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="answer.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode(),
                  recording.getvalue(),f'\r\n--{boundary}--\r\n'.encode()])
    asr=json.loads(call('asr','POST','/audio/transcriptions',b''.join(parts),
                        content='multipart/form-data; boundary='+boundary))
    assert re.findall(r'[a-z]+',asr['text'].lower())==['hello','world'],asr
    return dict(model=model,id=identity,events=len(rows),audio_frames=types.count('response.audio.delta'),
                pcm_bytes=len(pcm),pcm_sha256=digest(pcm),samples=len(samples),rms=rms,transcript=transcript,
                asr=asr['text'],usage=resource['usage'],resume_after=cursor,cancel_id=cancel_id,
                cancel_after='response.audio.delta',sdk_versions=sorted(observed),http=requests,
                public_requests=len(requests)+len(observed)+1)
