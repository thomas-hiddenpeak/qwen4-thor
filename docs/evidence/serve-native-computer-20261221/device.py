"""Bounded Thor check for client-owned computer actions. Requires an inherited GPU lease."""
from contextlib import ExitStack, closing
import base64
import struct
import zlib
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def free_ports(count):
    with ExitStack() as group:
        sockets = [group.enter_context(socket.socket()) for _ in range(count)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in sockets]


def run(root, work, build, output):
    from tools.serve_audit.refresh_release_handoff import verify_registration
    from tools.serve_startup_memory.native_pool_stage import verify_device_lease

    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_device_lease(fd)
    assert sys.flags.optimize == 0 and output.parent == work
    assert work.is_relative_to(root/'.q4t-work')
    stat = os.statvfs(work)
    assert stat.f_bavail * stat.f_frsize > 2**30
    output.mkdir(mode=0o700, exist_ok=False)
    native = read(work/'native.json')
    binary = work/'q4t'
    assert sha(binary) == native['engine']
    pub = read(root/'docs/evidence/serve-combined-delivery-20261217/issued.json')['publication']
    core = (build/'service').resolve(strict=True)/'engine'
    installed = read(core/'manifest.json')
    verify_registration(build, pub, stopped_handoff=True)
    assert pub['desired'] == 'STOPPED' and pub['engine'] == sha(build/'q4t') == sha(core/'q4t')
    state = build/'service-native-state'

    def protected():
        db = read(state/'ledger.json')['state']
        assert db['desired'] == 'STOPPED' and not any(db['active'].values())
        return {str(p.relative_to(build)):sha(p) for p in state.rglob('*') if p.is_file() and
                (p == state/'ledger.json' or p.relative_to(state).parts[0].startswith(('client-', 'outer-recovery')))}

    before = protected()
    assert len(before) == pub['protected_files']
    port, ops = free_ports(2)
    result = dict(status='INCOMPLETE', protected=before, engine=native['engine'], protocol=native['protocol'],
                  registered=pub['engine'], revision=pub['publication_revision'], starts=0, requests=[])
    cmd = [str(binary), 'serve', '--model-dir', installed['model_dir'], '--host', '127.0.0.1',
           '--port', str(port), '--operations-port', str(ops), '--allow-media', '--no-mtp', '--max-seq', '1',
           '--max-len', '8192', '--max-prefill', '4096', '--max-tokens', '384',
           '--max-inflight-requests', '8', '--max-queued-requests', '2',
           '--object-store-dir', str(output/'objects')]

    def get(path):
        with closing(HTTPConnection('127.0.0.1', ops, timeout=3)) as conn:
            conn.request('GET', path)
            response = conn.getresponse()
            return response.status, response.read(3 << 20)

    def stop(*_):
        raise TimeoutError('Bounded model check exceeded its deadline')

    proc = None
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(510)
    started = time.monotonic()
    try:
        with (output/'model.log').open('xb') as log:
            proc = subprocess.Popen(cmd, cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, pass_fds=(fd,))
        result.update(starts=1, pid=proc.pid)
        while time.monotonic()-started < 210:
            assert proc.poll() is None, 'candidate exited before readiness'
            try:
                if get('/readyz')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(.25)
        else:
            raise TimeoutError('readiness')
        assert sha(Path('/proc', str(proc.pid), 'exe')) == native['engine']
        status, raw = get('/v1/config')
        assert status == 200 and json.loads(raw)['protocol_source_sha256'] == native['protocol']
        print('ready', proc.pid, flush=True)
        business(work, proc, port, result)
        assert get('/readyz')[0] == 200 and proc.poll() is None
        result['status'] = 'PASS'
    finally:
        signal.alarm(0)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=35)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=8)
        with ExitStack() as group:
            for number in (port, ops):
                sock = group.enter_context(socket.socket())
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(('127.0.0.1', number))
        result.update(model_exit=proc.returncode if proc else None, ports_free=True,
                      protected_unchanged=protected()==before, elapsed=time.monotonic()-started)
        receipt = json.dumps(result, indent=2, ensure_ascii=False)+'\n'
        (output/'result.json').write_text(receipt)
        verify_device_lease(fd)
        verify_registration(build, pub, stopped_handoff=True)
        assert result['protected_unchanged'] and result['model_exit'] == 0
    print('clean', result['status'], len(result['requests']), result['elapsed'], flush=True)

def card(rgb):
    """A single solid colour, no screen capture or external image dependency."""
    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data +
                struct.pack('>I', zlib.crc32(tag + data)))
    n = 320
    return (b'\x89PNG\r\n\x1a\n' +
            chunk(b'IHDR', struct.pack('>IIBBBBB', n, n, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress((b'\0'+bytes(rgb)*n)*n)) + chunk(b'IEND', b''))


def business(work, proc, port, result):
    sys.path.insert(0, str(work/'new/tools/serve_responses'))
    import stream_client as client
    log = result['requests']
    checks = result['checks'] = {}
    route = '/v1/responses'
    common = dict(model='qwen3.8-flash-next', temperature=0, max_output_tokens=256,
                  store=True, reasoning=dict(effort='none'))
    result['client'] = sha(work/'new.tar.gz')
    assert result['client'] == '914885299e1b0295c72eec8eb754a735dfdec0387a5cdd2d96d3079f6a74fd26'
    with (work/'new/tools/serve_responses/stream_client.py').open('rb') as src:
        assert sha(Path(client.__file__)) == hashlib.file_digest(src,'sha256').hexdigest()

    def call(name, body=None, path=route, key=None, cut=False, upload=None):
        assert proc.poll() is None and len(log) < 36
        headers = {'Content-Type':'application/json'}
        if key:
            headers['Idempotency-Key'] = key
        create = (body is not None and path.split('?')[0] == route and
                  not body.get('q4t_replay_only'))
        if create:
            assert sum(r['create'] for r in log) < 12
        payload = None if body is None else json.dumps(body).encode()
        if upload:
            headers['Content-Type'] = 'multipart/form-data; boundary=fixture'
            payload = (b'--fixture\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nvision\r\n'
                       b'--fixture\r\nContent-Disposition: form-data; name="file"; filename="card.png"\r\n'
                       b'Content-Type: image/png\r\n\r\n'+upload+b'\r\n--fixture--\r\n')
        entry = dict(name=name, path=path, request=body, keyed=bool(key), create=create)
        if upload:
            entry['upload_sha256'] = hashlib.sha256(upload).hexdigest()
        log.append(entry)
        with closing(HTTPConnection('127.0.0.1', port, timeout=70)) as conn:
            conn.request('GET' if payload is None else 'POST', path, payload, headers=headers)
            response = conn.getresponse()
            entry.update(status=response.status)
            if 'text/event-stream' in response.getheader('Content-Type',''):
                events = entry['events'] = []
                while line := response.readline(1 << 20):
                    if not line.startswith(b'data: '):
                        continue
                    events.append(json.loads(line[6:]))
                    assert len(events) <= 4096
                    if cut and events[-1]['type']=='response.output_item.added' and (
                            events[-1]['item']['type']=='computer_call'):
                        entry['cut'] = True
                        break
                value = events[-1].get('response', {})
            else:
                value = json.loads(response.read(4 << 20))
            entry['response'] = value
        print(name, response.status, value.get('id'), value.get('status'),
              [x['type'] for x in value.get('output', [])], value.get('error'), flush=True)
        return value

    def verify(name, fn):
        try:
            assert fn()
        except Exception as error:
            checks[name] = type(error).__name__+': '+str(error)[:300]
        else:
            checks[name] = True

    for label, tool, rgb, expected in (
        ('modern',dict(type='computer'),(255,0,0),'RED'),
        ('preview',dict(type='computer_use_preview',display_width=320,
                        display_height=320, environment='browser'),(0,0,255),'BLUE')):
        modern = label=='modern'
        path = route if modern else route+'?beta=true'
        params = '' if modern else '&beta=true'
        variant = 'actions' if modern else 'action'
        action = dict(type='screenshot')
        payload = {variant:[action] if modern else action}
        request = dict(common,tools=[tool],parallel_tool_calls=False,
                       tool_choice=dict(type=tool['type']),
                       input='Request only one screenshot of a simulated color card. '
                       'Use the computer tool exactly once with these arguments: '+
                       json.dumps(payload)+'. Do not interact with any interface.')
        if modern:
            request.update(stream=True, stream_options=dict(include_obfuscation=False))
        parent = call(label, request, path)
        if parent.get('status')!='completed':
            checks[label] = False
            continue
        rid = parent['id']
        items = [x for x in parent['output'] if x['type']=='computer_call']
        checks[label] = (len(items)==1 and items[0].get(variant)==payload[variant] and
                         items[0].get('pending_safety_checks')==[] and
                         items[0].get('status')=='completed')
        if not checks[label]:
            continue
        verify(label+'-read', lambda: client.read_response_resource(parent,request=request) is parent)
        stored = route+'/'+rid
        original_events = log[-1].get('events')
        resource = call(label+'-stored',path=stored+('' if modern else '?beta=true'))
        checks[label+'-stored'] = resource.get('id')==rid and resource.get('output')==parent['output']
        stream = stored+'?stream=true&include_obfuscation=false'+params
        call(label+'-disconnect',path=stream,cut=True)
        first = log[-1]
        if first.get('cut'):
            prefix = first['events']
            after = prefix[-1]['sequence_number']
            tail = call(label+'-resume',path=stream+'&starting_after='+str(after))
            combined = prefix+log[-1].get('events',[])
            checks[label+'-resume'] = (tail.get('id')==rid and tail['output']==parent['output'] and
                [e['sequence_number'] for e in combined]==list(range(len(combined))) and
                (not modern or combined==original_events))
            verify(label+'-stream', lambda: client.read_response_terminal(
                combined,request=request)['id']==rid)
        else:
            checks[label+'-resume'] = False
        image = card(rgb)
        if modern:
            source = dict(image_url='data:image/png;base64,'+base64.b64encode(image).decode())
        else:
            file = call('upload',path='/v1/files',upload=image)
            if 'id' not in file:
                checks['upload'] = False
                continue
            source = dict(file_id=file['id'])
        screenshot = dict(type='computer_screenshot',**source)
        reply = dict(type='computer_call_output',call_id=items[0]['call_id'],output=screenshot)
        follow = dict(common, previous_response_id=rid, input=[reply],
                      instructions='Name the solid color of the screenshot returned by the client. '
                                   'Answer with only the English color name in uppercase.')
        if modern:
            bad = dict(reply,call_id=items[0]['id'])
            error = call('wrong-owner',dict(follow,input=[bad]))
            checks['wrong-owner'] = (log[-1]['status']==400 and
                error['error']['param']=='input[0].call_id')
        count = call(label+'-count',dict(model=common['model'],input=[reply],previous_response_id=rid),
                     route+'/input_tokens'+('' if modern else '?beta=true'))
        checks[label+'-count'] = count.get('input_tokens',0)>0
        key = secrets.token_hex(24)
        answer = call(label+'-answer',follow,path,key)
        if answer.get('status')!='completed':
            checks[label+'-answer'] = False
            continue
        text = ''.join(p['text'] for x in answer['output'] if x['type']=='message'
                       for p in x['content'] if p['type']=='output_text')
        print(label, 'reading',repr(text),flush=True)
        checks[label+'-answer'] = (answer.get('previous_response_id')==rid and
                                   text.strip()==expected)
        verify(label+'-answer-reader',lambda: client.read_response_resource(
            answer,request=follow,response_id=answer['id']) is answer)
        replay = call(label+'-replay',dict(follow,q4t_replay_only=True),path,key)
        checks[label+'-replay'] = (replay.get('id')==answer['id'] and
                                    replay.get('output')==answer['output'])
        page = route+'/'+answer['id']+'/input_items?order=asc'+params
        hidden = call(label+'-page',path=page)
        visible = call(label+'-selected',path=page+'&include[]=computer_call_output.output.image_url')
        def matching(page, selected):
            entry = page['data'][-1]
            expected = screenshot if selected or not modern else dict(type='computer_screenshot')
            return (entry['type']==reply['type'] and entry['call_id']==reply['call_id'] and
                    entry['output']==expected)
        verify(label+'-pages',lambda: matching(hidden,False) and matching(visible,True))

    # Only verify rejection. No interaction, no user acknowledgement.
    proposal = call('review',dict(common,tools=[dict(type='computer')],
        tool_choice=dict(type='computer'), parallel_tool_calls=False,
        input='Propose one simulated move to the coordinate (7,9). Use exactly '
              '{"actions":[{"type":"move","x":7,"y":9}]}. Never execute it.'))
    actions = [x for x in proposal.get('output',[]) if x['type']=='computer_call']
    checks['review'] = (len(actions)==1 and actions[0].get('actions')==[
        dict(type='move',x=7,y=9)] and len(actions[0].get('pending_safety_checks',[]))==1)
    if checks['review']:
        for name, extra in [('missing',{}),('mismatched',dict(acknowledged_safety_checks=[dict(id='other')]))]:
            returned = dict(type='computer_call_output',call_id=actions[0]['call_id'],**extra,
                            output=dict(type='computer_screenshot',file_id='file_absent'))
            error = call(name,dict(common,previous_response_id=proposal['id'],input=[returned]))
            checks[name] = (log[-1]['status']==400 and
                error['error']['param']=='input[0].acknowledged_safety_checks')
    plain = call('after',dict(common,input='What is 17 plus 25? Reply with only the number.'))
    checks['continuity'] = any(p.get('text','').strip()=='42' for item in plain.get('output',[])
                                if item['type']=='message' for p in item['content'])
    print('checks',checks,flush=True)
    assert all(value is True for value in checks.values()),checks


if __name__ == '__main__':
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    repo = stage.parents[1]
    sys.path.insert(0, str(repo))
    run(repo, stage, Path(sys.argv[1]).resolve()/'build', Path(sys.argv[2]).resolve())
