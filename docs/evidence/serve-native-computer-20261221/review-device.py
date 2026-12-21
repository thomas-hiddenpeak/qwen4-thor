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
        assert proc.poll() is None and len(log) < 12
        headers = {'Content-Type':'application/json'}
        if key:
            headers['Idempotency-Key'] = key
        create = (body is not None and path.split('?')[0] == route and
                  not body.get('q4t_replay_only'))
        if create:
            assert sum(r['create'] for r in log) < 3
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

    counts = route + '/input_tokens'
    ref = dict(type='function', name='q4t_builtin_computer')
    for label, tool, choice, suffix in (
            ('direct', dict(type='computer'), ref, ''),
            ('allowed', dict(type='computer_use_preview', display_width=320,
                             display_height=320, environment='browser'),
             dict(type='allowed_tools', mode='required', tools=[ref]), '?beta=true')):
        payload = dict(model=common['model'], input='Read the card.', tools=[tool], tool_choice=choice)
        error = call(label, payload, counts+suffix)
        at = 'tool_choice.name' if label=='direct' else 'tool_choice.tools[0].name'
        checks[label] = log[-1]['status']==400 and error['error']['param']==at
        declared = call(label+'-public', dict(payload, tools=[tool, ref]), counts+suffix)
        checks[label+'-public'] = log[-1]['status']==200 and declared.get('input_tokens', 0)>0

    proposal = call('review',dict(common,tools=[dict(type='computer')],
        tool_choice=dict(type='computer'), parallel_tool_calls=False,
        input='Propose one simulated move to the coordinate (7,9). Use exactly '
              '{"actions":[{"type":"move","x":7,"y":9}]}. Never execute it.'))
    actions = [x for x in proposal.get('output',[]) if x['type']=='computer_call']
    checks['review'] = (len(actions)==1 and actions[0].get('actions')==[
        dict(type='move',x=7,y=9)] and len(actions[0].get('pending_safety_checks',[]))==1)
    if checks['review']:
        original = actions[0]
        result_item = dict(type='computer_call_output', call_id=original['call_id'],
                           output=dict(type='computer_screenshot',file_id='file_absent'))
        changed = dict(original, pending_safety_checks=[])
        for label, item in [('cleared',changed),
                            ('altered',dict(original,actions=[dict(type='wait')])),
                            ('exact',original)]:
            error = call(label,dict(model=common['model'],input=[item,result_item]),counts)
            if label=='exact':
                checks[label] = (log[-1]['status']==400 and
                    error['error']['param']=='input[1].acknowledged_safety_checks')
            else:
                checks[label] = (log[-1]['status']==409 and
                                  error['error']['code']=='item_identity_conflict')
        error = call('nonstored',dict(common,store=False,input=[changed,result_item]))
        checks['nonstored'] = (log[-1]['status']==409 and
                                error['error']['code']=='item_identity_conflict')

    # A distinct screenshot-only history. No check was requested or answered.
    item = dict(type='computer_call', id='cu_read', call_id='read_card',
                status='completed', actions=[dict(type='screenshot')], pending_safety_checks=[])
    source = 'data:image/png;base64,' + base64.b64encode(card((255,0,0))).decode()
    result_item = dict(type='computer_call_output', call_id=item['call_id'],
                       output=dict(type='computer_screenshot',image_url=source))
    history = [dict(role='user',content='What color is the sample card?'),item,result_item]
    template = dict(model=common['model'], input=history,
                    instructions='Name the solid color of the screenshot returned by the client. '
                                 'Answer with only the English color name in uppercase.')
    count = call('card-count',template,counts)
    checks['card-count'] = count.get('input_tokens',0)>0
    response = call('card',dict(common,**template))
    checks['card'] = (response.get('status')=='completed' and
                      any(p.get('text','').strip()=='RED' for item in response['output']
                          if item['type']=='message' for p in item['content']))
    if checks['card']:
        stored = call('card-stored',path=route+'/'+response['id'])
        checks['card-stored'] = (stored['id']==response['id'] and stored['output']==response['output'])
    print('checks', checks,flush=True)
    assert len(log)==12 and all(value is True for value in checks.values()),checks


if __name__ == '__main__':
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    repo = stage.parents[1]
    sys.path.insert(0, str(repo))
    run(repo, stage, Path(sys.argv[1]).resolve()/'build', Path(sys.argv[2]).resolve())
