"""Bounded Thor check for named Responses history in registered prompts. Requires an inherited GPU lease."""
from contextlib import ExitStack, closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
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
    import shutil
    source = work/'http-065555/objects'
    before_files = {p.name:sha(p) for p in source.iterdir() if p.is_file() and not p.is_symlink()}
    assert before_files and len(before_files)==len(list(source.iterdir()))
    shutil.copytree(source,output/'objects')
    assert before_files=={p.name:sha(p) for p in (output/'objects').iterdir()}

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
    result = dict(copied=before_files, status='INCOMPLETE', protected=before, engine=native['engine'], protocol=native['protocol'],
                  registered=pub['engine'], revision=pub['publication_revision'], starts=0, requests=[])
    cmd = [str(binary), 'serve', '--model-dir', installed['model_dir'], '--host', '127.0.0.1',
           '--port', str(port), '--operations-port', str(ops), '--no-mtp', '--max-seq', '1',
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
    signal.alarm(570)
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
        assert before_files=={p.name:sha(p) for p in source.iterdir()}
        verify_device_lease(fd)
        verify_registration(build, pub, stopped_handoff=True)
        assert result['protected_unchanged'] and result['model_exit'] == 0
    print('clean', result['status'], len(result['requests']), result['elapsed'], flush=True)

def business(work, proc, port, result):
    import copy
    first = read(work/'http-065555/result.json')
    assert first['engine']==result['engine'] and first['protocol']==result['protocol']
    assert first['protected']==result['protected'] and first['protected_unchanged']
    assert first['model_exit']==0 and first['ports_free'] and len(first['requests'])==18
    prior = {r['name']:r for r in first['requests']}
    for name in ('version-count','default-count','duplicate-call','query-only-count'):
        assert prior[name]['status']==400 and prior[name]['body']['error']['param']=='prompt'
    for name,flag in first['checks'].items():
        if name not in ('version-count','default-count','counts'):
            assert flag,name
    # Recover the original resource without resubmitting its creation.
    revision = str(result['revision'])
    log = result['requests']
    checks = result['checks'] = {}
    responses = '/v1/responses'
    counts = responses+'/input_tokens'
    def send(name, target, data=None, *, selected=False, beta=None, status=200, method=None):
        assert proc.poll() is None and len(log) < 12
        headers = {'Content-Type': 'application/json'}
        if selected:
            headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
        if beta is not None:
            headers['OpenAI-Beta'] = beta
        method = method or ('GET' if data is None else 'POST')
        row = dict(name=name, path=target, method=method, request=data, headers=headers)
        log.append(row)
        with closing(HTTPConnection('127.0.0.1', port, timeout=95)) as conn:
            conn.request(method, target, json.dumps(data).encode() if data is not None else None, headers)
            response = conn.getresponse()
            row.update(status=response.status, body=json.loads(response.read(1 << 21)))
        body = row['body']
        checks[name] = row['status'] == status
        print(name, row['status'], (body.get('error') or {}).get('param'),
              body.get('input_tokens'), body.get('status'), flush=True)
        return body

    def text(value):
        return dict(type='output_text', text=value, annotations=[])

    def answer(body):
        return ''.join(p['text'] for m in body.get('output', []) if m.get('type')=='message'
                       for p in m['content'] if p.get('type')=='output_text').strip()


    original = prior['stored']['request']
    response = prior['stored']['body']
    key = original['prompt']['id']
    path = '/v1/prompts/'+key
    endpoint = responses+'/'+response['id']
    selected = dict(original['prompt'],version='2')
    checks['answer'] = response['status']=='completed' and answer(response)==revision
    checks['bound'] = (response['prompt']==selected and not response.get('multi_agent')
                       and not any(x['type'].startswith('multi_agent') for x in response['output']))
    first_version = send('restore-1',path+'/versions/1')
    current = send('restore-2',path+'/versions/2')
    checks['versions'] = first_version==prior['version-1']['body'] and current==prior['version-2']['body']
    question = original['prompt']['variables']['query']
    a = copy.deepcopy(first_version['definition']['request']['input'])
    a.append(dict(role='user',content=question))
    b = copy.deepcopy(current['definition']['request']['input'])
    assert b[-1]==dict(role='user',content='{{query}}')
    b[-1]['content']=[dict(type='input_text',text=question)]
    # All six pinned SDKs take input, not a prompt reference, on the count route.
    def inputs(items):
        return dict(input=items,model=original['model'],reasoning=original['reasoning'])
    invalid = send('query-only',counts+'?beta=true',inputs(b),status=400)
    checks['query-param'] = (invalid.get('error') or {}).get('param','').startswith('input')
    v1count = send('v1-count',counts,inputs(a),selected=True)
    v2count = send('v2-count',counts+'?beta=true',inputs(b),selected=True)
    checks['counts'] = v1count.get('input_tokens',0)==v2count.get('input_tokens')==response['usage']['input_tokens']
    bad = copy.deepcopy(b)
    bad.insert(-1,dict(b[1],id=None))
    rejected = send('duplicate',counts,inputs(bad),selected=True,status=400)
    checks['identity'] = (rejected.get('error') or {}).get('param','').endswith('call_id')
    explicit = dict(original,prompt=dict(id=key,version='1'),input=question,store=False)
    reply = send('pinned-after-restart',responses,explicit,selected=True)
    checks['pinned'] = (reply.get('status')=='completed' and answer(reply)==revision and
                        reply.get('prompt')==explicit['prompt'] and not reply.get('multi_agent')
                        and reply['usage']['input_tokens']==v1count.get('input_tokens'))
    send('delete-template',path,method='DELETE')
    send('gone',path+'/versions/2',status=404)
    fetched = send('stored-after-delete',endpoint,selected=True)
    page = send('input-after-delete',endpoint+'/input_items?order=asc',selected=True)
    checks['frozen'] = (fetched.get('prompt')==selected and fetched.get('output')==response['output']
                        and answer(fetched)==revision)
    rows = page.get('data',[])
    checks['page'] = (len(rows)==5 and len({t.get('id') for t in rows if t.get('id')})==5 and
                      rows[1].get('call_id')==rows[3].get('call_id')=='read_revision' and
                      rows[2].get('agent')==b[2]['agent'] and rows[2]['id']==b[2]['id'] and
                      rows[-1]['content'][0]['text']==question)
    print('failed', [k for k,v in checks.items() if not v], flush=True)
    assert len(log)==11 and all(checks.values())

if __name__ == '__main__':
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    repo = stage.parents[1]
    sys.path.insert(0, str(repo))
    run(repo, stage, Path(sys.argv[1]).resolve()/'build', Path(sys.argv[2]).resolve())
