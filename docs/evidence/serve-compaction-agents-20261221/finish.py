"""Bounded Thor check for selected Responses compaction and continuation. Requires an inherited GPU lease."""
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
    previous = read(work/'device/result.json')
    lease = read(work/'lease/exit.json')
    assert lease['status']=='COMMAND_FAILED' and lease['nvml_session']['status']=='OK'
    assert previous['status']=='INCOMPLETE' and previous['protected_unchanged']
    assert previous['model_exit']==0 and previous['ports_free'] and previous['elapsed']<120
    assert len(previous['requests'])==10 and all(previous['checks'].values())
    assert previous['engine']==sha(work/'q4t')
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
    assert len(before) == pub['protected_files'] and previous['protected']==before
    port, ops = free_ports(2)
    result = dict(status='INCOMPLETE', protected=before, engine=native['engine'], protocol=native['protocol'],
                  registered=pub['engine'], revision=pub['publication_revision'], starts=0, requests=[])
    cmd = [str(binary), 'serve', '--model-dir', installed['model_dir'], '--host', '127.0.0.1',
           '--port', str(port), '--operations-port', str(ops), '--no-mtp', '--max-seq', '1',
           '--max-len', '8192', '--max-prefill', '4096', '--max-tokens', '384',
           '--max-inflight-requests', '8', '--max-queued-requests', '2',
           '--object-store-dir', str(work/'device/objects')]

    def get(path):
        with closing(HTTPConnection('127.0.0.1', ops, timeout=3)) as conn:
            conn.request('GET', path)
            response = conn.getresponse()
            return response.status, response.read(3 << 20)

    def stop(*_):
        raise TimeoutError('Bounded model check exceeded its deadline')

    proc = None
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(780)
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

def business(work, proc, port, result):
    import copy
    log = []
    checks = result['checks'] = {}
    recorded = read(work/'device/result.json')['requests']
    assert len(recorded)==10
    result['reused'] = len(recorded)
    route = '/v1/responses'
    counts = route + '/input_tokens'
    compact = route + '/compact'
    model = 'qwen3.8-flash-next'
    rev = str(result['revision'])
    assert rev == '794'
    common = dict(model=model, temperature=0, max_output_tokens=384,
                  reasoning=dict(effort='none'), store=False)

    def send(name, path, payload, multi=True, beta=True):
        assert proc.poll() is None and len(log) < 15
        headers = {'Content-Type':'application/json'}
        if multi:
            headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
        target = path + ('?beta=true' if beta else '')
        row = dict(name=name, path=target, request=payload, multi_agent=multi)
        if len(log) < len(recorded):
            prior = recorded[len(log)]
            assert all(prior[k]==v for k,v in row.items()), name
            log.append(prior)
            return prior['body']
        log.append(row)
        result['requests'].append(row)
        assert len(result['requests'])<=5
        with closing(HTTPConnection('127.0.0.1', port, timeout=95)) as conn:
            conn.request('POST', target, json.dumps(payload).encode(), headers)
            response = conn.getresponse()
            row.update(status=response.status, body=json.loads(response.read(1 << 21)))
        body = row['body']
        print(name, row['status'], (body.get('error') or {}).get('param'),
              body.get('input_tokens'), body.get('status'), [x.get('type') for x in body.get('output',[])], flush=True)
        return body

    def user(text):
        return dict(role='user', content=text)

    def part(text):
        return dict(type='output_text', text=text, annotations=[])

    def answer(body):
        return ''.join(p['text'] for m in body.get('output', []) if m.get('type')=='message'
                       for p in m['content'] if p.get('type')=='output_text').strip()

    def valid(body):
        return log[-1]['status']==200 and body.get('status')=='completed'

    def negative(name, target, data, multi=False, beta=True):
        result = send(name, target, data, multi, beta)
        checks[name] = log[-1]['status']==400 and (result.get('error') or {}).get('type')=='invalid_request_error'

    def count(name, payload, beta=True):
        body = send(name, counts, payload, True, beta)
        checks[name] = log[-1]['status']==200 and body.get('input_tokens',0)>0
        return body.get('input_tokens',0)

    # Use the public registration revision from the protected deployment.
    fact = 'The installed q4t publication revision is ' + rev + '. '
    record = fact + ('The registration was checked by an authorized worker. '
                     'The rollout does not change this number. ' * 30) + fact
    worker = dict(type='message', id='msg_history', role='assistant', status='completed',
                  agent=dict(agent_name='root/worker'), content=[part(record)])
    action = dict(type='multi_agent_call', action='list_agents', arguments='{}',
                  call_id='ac', agent=dict(agent_name='root'))
    out = dict(type='multi_agent_call_output', action='list_agents', call_id='ac',
               output=[part('worker-one. '+fact)])
    question = 'What is the installed q4t publication revision? Reply with digits only.'
    history = [user('Check the installed q4t publication revision.'),worker,action,out]
    source = dict(model=model, input=history)
    negative('query-only-count',counts,source)
    negative('query-only-compact',compact,source)
    negative('plain-create',route,dict(common, input=history),False,False)
    bad = copy.deepcopy(source)
    bad['input'][-1]['action']='wait_agent'
    negative('action-mismatch',compact,bad,True)
    bad = copy.deepcopy(source)
    bad['input'][1]['agent']={'wrong':'worker'}
    negative('invalid-owner',compact,bad,True)
    before=count('source-count',source)
    original=count('header-count',source,False)
    checks['count-agrees']=before==original
    raw=send('compact',compact,dict(source, instructions='Record the installed publication revision in one brief sentence.'))
    window=raw.get('output',[])
    checks['compact']=(log[-1]['status']==200 and [x.get('type') for x in window]==['message','compaction']
                       and window[0].get('role')=='user' and bool(window[-1].get('encrypted_content')))
    if checks['compact']:
        after=count('window-count',dict(model=model,input=window))
        checks['reduced']=0<after<before
        nxt=send('window-reply',route,dict(common,input=window+[user(question)]))
        checks['window-reply']=valid(nxt) and answer(nxt)==rev
        modified=copy.deepcopy(window)
        modified[0]['content'][0]['text']='Different user history.'
        negative('changed-user',counts,dict(model=model,input=modified),True)
    active=[user(record),user(question),dict(worker,content=[part(fact)]),action,out]
    auto=send('automatic',route,dict(common, input=active, store=True,
              context_management=[dict(type='compaction',compact_threshold=256)]),True,False)
    checks['automatic']=(valid(auto) and any(v['type']=='compaction' for v in auto.get('output',[]))
                         and answer(auto)==rev)
    if valid(auto) and auto.get('id'):
        continuation=dict(common,previous_response_id=auto['id'],input=question)
        negative('missing-header',route,continuation)
        reply=send('stored-reply',route,continuation)
        checks['stored-reply']=valid(reply) and answer(reply)==rev
    chat=send('core','/v1/chat/completions',dict(model=model,temperature=0,max_tokens=24,
              enable_thinking=False,messages=[user('What is 7 plus 8? Reply with digits only.')]), False,False)
    checks['core']=(log[-1]['status']==200 and chat['choices'][0]['message']['content'].strip()=='15')
    print('checks', checks, flush=True)
    assert len(log)==15 and len(result['requests'])==5 and all(checks.values())
if __name__ == '__main__':
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    repo = stage.parents[1]
    sys.path.insert(0, str(repo))
    run(repo, stage, Path(sys.argv[1]).resolve()/'build', Path(sys.argv[2]).resolve())
