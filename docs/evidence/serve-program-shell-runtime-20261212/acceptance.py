"""Bounded customer traffic for program-issued native commands and durable recovery."""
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
    assert caps['responses']['shell']['hosted']['allowed_callers'] == ['direct','programmatic']
    common = dict(model=model, temperature=0, reasoning={'effort':'none'},
                  max_output_tokens=500, max_tool_calls=2, store=True,
                  tool_choice={'type':'programmatic_tool_calling'})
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
        tools = [{'type':'programmatic_tool_calling'},
                 {'type':'shell','environment':env,'allowed_callers':['programmatic']}]
        return dict(common, input=instructions, tools=tools, **extra)
    def prompt(commands):
        code = ('const r = await tools.shell({commands:' + json.dumps(commands) +
                '}); text(r.output[0].stdout);')
        return ('Call the programmatic tool once. Run the following exact JavaScript, '
                'including the text() call. Use only the shell provided to that program.\n'
                + code + '\nAfter the tool finishes, answer only with its printed text.')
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
    command = 'printf X >> count.txt; cat report.txt'
    rows, times = live('live',options(reference,prompt([command]),**stream),lambda *_: True)
    assert [e['sequence_number'] for e in rows] == list(range(len(rows)))
    assert rows[-1]['type'] == 'response.completed', rows[-1].get('response',{}).get('error')
    resource = rows[-1]['response']
    target = '/responses/' + resource['id']
    assert request('stored','GET',target) == resource
    assert events(request('replay','GET',target+'?stream=true&include_obfuscation=false',raw=True)) == rows
    def outcome(reply):
        assert reply['status']=='completed', reply.get('error')
        by_type = {k:[i for i in reply['output'] if i['type']==k] for k in
                   ('program','shell_call','shell_call_output','program_output')}
        assert all(len(items)==1 for items in by_type.values()), list(by_type)
        program, call, output, answer = (items[0] for items in by_type.values())
        assert call['caller'] == output['caller'] == {'type':'program','caller_id':program['call_id']}
        assert answer['call_id'] == program['call_id'] and call['call_id'] == output['call_id']
        return program, call, output, answer
    program, call, item, answer = outcome(resource)
    assert call['environment'] == reference and call['action']['commands'] == [command]
    assert item['output'] == [{'stdout':token+'\n','stderr':'','outcome':{'type':'exit','exit_code':0}}]
    assert answer['result'].strip() == token and token not in program['code']
    assert any(token in part.get('text','') for o in resource['output']
               if o['type']=='message' for part in o['content'])
    first = next(e for e in rows if e['type']==DELTA)
    cursor = first['sequence_number']
    assert events(request('suffix','GET',target+f'?stream=true&include_obfuscation=false&starting_after={cursor}',raw=True)) == rows[cursor+1:]
    request('foreign','GET',target,role='beta',status=404)
    # A new public response can resume an interrupted item's exact ID.
    controls = options(reference,[program,call])
    controls['tool_choice'] = 'none'
    resumed = request('resumed','POST','/responses',controls)
    assert resumed['status']=='completed'
    assert [o for o in resumed['output'] if o['type']=='shell_call_output']==[item]
    assert [o for o in resumed['output'] if o['type']=='program_output']==[answer]
    assert not any(o['type']=='shell_call' for o in resumed['output'])
    forged = json.loads(json.dumps(item))
    forged['output'][0]['stdout'] = 'forged'
    controls['input'] = [program,call,forged]
    error = request('forged','POST','/responses',controls,status=400)
    assert error['error']['code']=='invalid_program_state', error
    files = request('files-after-resume','GET',path)['data']
    counter = next(f for f in files if f['path']=='/mnt/data/count.txt')
    assert request('count-content','GET',path+'/'+counter['id']+'/content',raw=True)==b'X'
    plain = request('auto','POST','/responses',options(auto,prompt(['printf AUTO'])))
    _, auto_call, auto_output, auto_answer = outcome(plain)
    assert auto_call['environment']['container_id']!=owner and auto_answer['result']=='AUTO'
    assert auto_output['output'][0]['stdout']=='AUTO'
    cancel_id = None
    def cancel(event, prefix):
        nonlocal cancel_id
        if event['type']!=DELTA or 'PENDING' not in event['delta'].get('stdout',''): return True
        cancel_id = prefix[0]['response']['id']
        stopped=request('cancel','POST','/responses/'+cancel_id+'/cancel')
        assert stopped['status']=='cancelled'
        return False
    prefix, _ = live('cancel-prefix',options(reference,prompt(
        ['printf PENDING; printf dirty > transient.txt; sleep 3; printf TOO_LATE']),
        background=True,**stream),cancel)
    assert cancel_id
    cancelled = request('cancelled','GET','/responses/'+cancel_id)
    assert cancelled['status']=='cancelled'
    stopped = next(i for i in cancelled['output'] if i['type']=='shell_call_output')
    assert stopped['status']=='incomplete' and stopped['output']==[]
    replay = events(request('cancel-replay','GET','/responses/'+cancel_id+
                            '?stream=true&include_obfuscation=false',raw=True))
    assert replay[:len(prefix)]==prefix and not any(e['type'] in (DONE,'response.completed') for e in replay)
    after = request('files-after-cancel','GET',path)
    assert sorted(x['path'] for x in after['data'])==['/mnt/data/count.txt','/mnt/data/report.txt']
    readers={}
    expected=[e for e in rows if e['type'] in (DELTA,DONE)]
    for label, runtime in sdks['sdks'].items():
        node=label.startswith('node-')
        cmd=([sdks['node'],str(HERE.parent/'serve-hosted-shell-output-20261212/reader.mjs')] if node else [runtime,str(HERE.parent/'serve-hosted-shell-output-20261212/reader.py')])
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
                resumed=resumed['id'],event_times_ms=times,requests=recorded,readers=list(readers))
