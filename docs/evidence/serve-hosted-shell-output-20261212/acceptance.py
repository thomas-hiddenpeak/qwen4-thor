"""Bounded customer traffic for the isolated hosted-shell candidate."""
from http.client import HTTPSConnection
import gzip
import hashlib
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import time

HERE = Path(__file__).resolve().parent
DELTA = 'response.shell_call_output_content.delta'
DONE = 'response.shell_call_output_content.done'
LIMIT = 4 << 20


def events(data):
    result = []
    for block in data.replace(b'\r\n', b'\n').split(b'\n\n'):
        if not block.strip() or block.startswith(b':'):
            continue
        header, body = block.splitlines()
        event = json.loads(body.removeprefix(b'data: '))
        assert header == ('event: ' + event['type']).encode()
        result.append(event)
    return result


def run(port, ca, keys, sdks, dest):
    context = ssl.create_default_context(cafile=ca)
    recorded = {}
    def save(name, data):
        (dest / (name + '.wire.gz')).write_bytes(gzip.compress(data, mtime=0))
        recorded[name] = hashlib.sha256(data).hexdigest()
    def open_request(method, path, body, role, content):
        conn = HTTPSConnection('127.0.0.1', port, context=context, timeout=120)
        headers = {'Authorization': 'Bearer ' + keys[role]}
        if body is not None:
            headers['Content-Type'] = content
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
        conn.request(method, '/v1' + path, body, headers)
        return conn, conn.getresponse()
    def request(name, method, path, body=None, role='alpha', status=200,
                media='application/json', raw=False):
        conn, result = open_request(method, path, body, role, media)
        try:
            data = result.read(LIMIT)
            save(name, data)
            assert result.status == status, (name, result.status, data[:500])
            return data if raw else json.loads(data)
        finally:
            conn.close()
    caps = request('capabilities', 'GET', '/capabilities')
    assert caps['responses']['shell']['hosted']['executor'] == 'native'
    model = caps['model']
    common = dict(model=model, temperature=0, reasoning={'effort':'none'},
                  max_output_tokens=600, max_tool_calls=1,
                  store=True, tool_choice={'type':'shell'})
    auto = {'type':'container_auto'}
    container = request('container', 'POST', '/containers', {'name':'release-record'})
    owner = container['id']
    reference = {'type':'container_reference','container_id':owner}
    token = 'REL-' + secrets.token_hex(5).upper()
    split = 'q4tshellfixture'
    upload = (f'--{split}\r\nContent-Disposition: form-data; name="file"; '
              f'filename="report.txt"\r\nContent-Type: text/plain\r\n\r\n'
              f'{token}\n\r\n--{split}--\r\n').encode()
    path = '/containers/' + owner + '/files'
    file = request('uploaded', 'POST', path, upload, media='multipart/form-data; boundary='+split)
    assert file['path'] == '/mnt/data/report.txt'
    def options(env, instructions, **extra):
        return dict(common, input=instructions, tools=[{'type':'shell','environment':env}], **extra)
    def live(label, body, observe):
        conn, received = open_request('POST','/responses',body,'alpha','application/json')
        raw = bytearray()
        parsed, times = [], []
        try:
            if received.status != 200:
                raw.extend(received.read(LIMIT))
                raise RuntimeError(f'{label}: {received.status}: {bytes(raw[:700])!r}')
            block = bytearray()
            start = time.monotonic()
            while len(raw) < LIMIT:
                line = received.readline(256 << 10)
                if not line: break
                raw.extend(line)
                block.extend(line)
                if line.strip(): continue
                batch = events(bytes(block))
                block.clear()
                for item in batch:
                    parsed.append(item)
                    times.append(round(1000 * (time.monotonic()-start), 1))
                    if not observe(item, parsed):
                        return parsed, times
            assert not block and len(raw) < LIMIT
            return parsed, times
        finally:
            conn.close()
            save(label, bytes(raw))
    stream = {'stream':True, 'stream_options':{'include_obfuscation':False}}
    instructions = ("Use the shell once. Run the following exact command as a single commands array entry: "
                    "printf START; sleep 0.9; cat report.txt; printf DIAG >&2; exit 7\n"
                    "Exit 7 is intentional. After the tool returns, answer with just the release token "
                    "read from report.txt. You can learn the token only by reading that file.")
    rows, times = live('live', options(reference, instructions, **stream), lambda *_: True)
    assert [e['sequence_number'] for e in rows] == list(range(len(rows)))
    assert rows[-1]['type'] == 'response.completed', (rows[-1]['type'],rows[-1].get('response',{}).get('error'))
    resource = rows[-1]['response']
    target = '/responses/' + resource['id']
    assert request('stored','GET',target) == resource
    assert events(request('replay','GET',target+'?stream=true&include_obfuscation=false',raw=True)) == rows
    calls = [o for o in resource['output'] if o['type']=='shell_call']
    outputs = [o for o in resource['output'] if o['type']=='shell_call_output']
    assert len(calls)==len(outputs)==1 and calls[0]['environment']==reference
    item = outputs[0]
    assert item['call_id']==calls[0]['call_id'] and item['id']!=calls[0]['id']
    assert item['max_output_length']==calls[0]['action']['max_output_length']
    assert all(o['status']=='completed' and o['caller']=={'type':'direct'} for o in (item,calls[0]))
    assert len(item['output'])==1
    row = item['output'][0]
    assert row=={'stdout':'START'+token+'\n','stderr':'DIAG','outcome':{'type':'exit','exit_code':7}}, row
    assert token not in json.dumps(calls) and any(token in part.get('text','') for o in resource['output']
                  if o['type']=='message' for part in o['content'])
    deltas = [e for e in rows if e['type']==DELTA]
    done = [e for e in rows if e['type']==DONE]
    assert len(done)==1 and done[0]['output']==[row]
    for e in [*deltas,*done]:
        assert e['command_index']==0 and e['item_id']==item['id'] and resource['output'][e['output_index']]==item
    for key in ('stdout','stderr'):
        assert ''.join(e['delta'].get(key,'') for e in deltas)==row[key]
    first = next(e for e in deltas if 'START' in e['delta'].get('stdout',''))
    cursor = first['sequence_number']
    gap = times[done[0]['sequence_number']]-times[cursor]
    assert gap >= 600, gap
    assert events(request('suffix','GET',target+f'?stream=true&include_obfuscation=false&starting_after={cursor}',raw=True)) == rows[cursor+1:]
    request('foreign','GET',target+'?stream=true',role='beta',status=404)
    plain = request('auto','POST','/responses', options(auto,
            'Use the hosted shell to run printf AUTOWORK. Answer with exactly its output.'))
    automatic = next(i for i in plain['output'] if i['type']=='shell_call')
    printed = next(i for i in plain['output'] if i['type']=='shell_call_output')
    assert automatic['environment']['container_id']!=owner and printed['output'][0]['stdout']=='AUTOWORK'
    assert plain['status']=='completed'
    cancel_id = None
    def cancel(event, prefix):
        nonlocal cancel_id
        if event['type']!=DELTA or 'PENDING' not in event['delta'].get('stdout',''): return True
        cancel_id = prefix[0]['response']['id']
        stopped=request('cancel','POST','/responses/'+cancel_id+'/cancel')
        assert stopped['status']=='cancelled'
        return False
    prefix, _ = live('cancel-prefix',options(reference,
        "Run the following single shell command exactly. Wait for its output: "
        "printf PENDING; printf dirty > transient.txt; sleep 3; printf TOO_LATE",
        background=True, **stream),cancel)
    assert cancel_id
    cancelled = request('cancelled','GET','/responses/'+cancel_id)
    assert cancelled['status']=='cancelled'
    stopped = next(i for i in cancelled['output'] if i['type']=='shell_call_output')
    assert stopped['status']=='incomplete' and stopped['output']==[]
    replay = events(request('cancel-replay','GET','/responses/'+cancel_id+
                            '?stream=true&include_obfuscation=false',raw=True))
    assert replay[:len(prefix)]==prefix and not any(e['type'] in (DONE,'response.completed') for e in replay)
    files = request('files-after-cancel','GET',path)
    assert [x['path'] for x in files['data']]==['/mnt/data/report.txt']
    readers={}
    expected=[e for e in rows if e['type'] in (DELTA,DONE)]
    for label, runtime in sdks['sdks'].items():
        node=label.startswith('node-')
        cmd=([sdks['node'],str(HERE/'reader.mjs')] if node else [runtime,str(HERE/'reader.py')])
        plan=dict(base=f'https://127.0.0.1:{port}/v1',id=resource['id'],ca=str(ca),sdk=runtime)
        args=dict(input=json.dumps(plan),text=True,capture_output=True,timeout=55,
                  env=dict(os.environ,Q4T_SHELL_TEST_KEY=keys['alpha'],NODE_EXTRA_CA_CERTS=str(ca),NO_PROXY='127.0.0.1'))
        proc=subprocess.run(cmd,**args)
        if proc.returncode:raise RuntimeError(label+': '+proc.stderr[-1500:].replace(keys['alpha'],'<key>'))
        result=json.loads(proc.stdout)
        assert result['id']==resource['id'] and result['events']==expected,label
        readers[label] = result
    (dest/'readers.json').write_text(json.dumps(readers,indent=2)+'\n')
    return dict(stored=resource['id'],cancelled=cancel_id,auto=plain['id'],token=token,
                early_to_done_ms=gap,event_times_ms=times,requests=recorded,readers=list(readers))
