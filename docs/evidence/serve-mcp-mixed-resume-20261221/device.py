"""Bounded Thor check for mixed Responses inputs. Requires an inherited GPU lease."""
from contextlib import ExitStack, closing
import copy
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
    from tools.serve_responses import mcp_business_peer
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
    port, ops, peer_port = free_ports(3)
    result = dict(status='INCOMPLETE', protected=before, engine=native['engine'], protocol=native['protocol'],
                  registered=pub['engine'], revision=pub['publication_revision'], starts=0, requests=[])
    policy = output/'policy.json'
    cmd = [str(binary), 'serve', '--model-dir', installed['model_dir'], '--host', '127.0.0.1',
           '--port', str(port), '--operations-port', str(ops), '--mtp', '--max-seq', '1',
           '--max-len', '8192', '--max-prefill', '4096', '--max-tokens', '384',
           '--max-inflight-requests', '8', '--max-queued-requests', '2',
           '--object-store-dir', str(output/'objects'), '--mcp-policy-file', str(policy)]

    def get(path):
        with closing(HTTPConnection('127.0.0.1', ops, timeout=3)) as conn:
            conn.request('GET', path)
            response = conn.getresponse()
            return response.status, response.read(3 << 20)

    def stop(*_):
        raise TimeoutError('Bounded model check exceeded its deadline')

    proc = peer = None
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(360)
    started = time.monotonic()
    try:
        peer = mcp_business_peer.ProjectMcp(root, output, peer_port)
        policy.write_text(json.dumps(dict(version=1, fetch=peer.fetch(), targets=[])))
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
        business(work, proc, peer, port, result)
        assert get('/readyz')[0] == 200 and proc.poll() is None
        result['status'] = 'PASS'
    finally:
        signal.alarm(0)
        try:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=35)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=8)
        finally:
            if peer:
                peer.close()
                result['peer'] = peer.snapshot()
                for key in (peer.key, peer.ca[1]):
                    key.unlink(missing_ok=True)
            policy.unlink(missing_ok=True)
        with ExitStack() as group:
            for number in (port, ops, peer_port):
                sock = group.enter_context(socket.socket())
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(('127.0.0.1', number))
        result.update(model_exit=proc.returncode if proc else None, ports_free=True,
                      protected_unchanged=protected()==before, elapsed=time.monotonic()-started)
        receipt = json.dumps(result, indent=2, ensure_ascii=False)+'\n'
        if peer:
            receipt = receipt.replace(peer.secret, '[redacted]').replace(peer.url, 'https://project.invalid/mcp')
        (output/'result.json').write_text(receipt)
        verify_device_lease(fd)
        verify_registration(build, pub, stopped_handoff=True)
        assert result['protected_unchanged'] and result['model_exit'] == 0
    print('clean', result['status'], len(result['requests']), result['elapsed'], flush=True)

def business(work, proc, peer, port, result):
    from tools.serve_responses import mcp_acceptance as example
    from tools.serve_responses.mcp_business_peer import ARGUMENTS
    sys.path.insert(0, str(work/'new/tools/serve_responses'))
    import stream_client as client

    log = result['requests']
    route = '/v1/responses'
    requests = example.requests()
    records = result['checks'] = {}

    def call(name, body=None, path=route, *, key=None):
        assert proc.poll() is None and len(log) < 20
        if body is not None and path == route and not body.get('q4t_replay_only'):
            assert sum(r['create'] for r in log) < 8
        headers = {'Content-Type':'application/json'}
        if key:
            headers['Idempotency-Key'] = key
        with closing(HTTPConnection('127.0.0.1', port, timeout=65)) as conn:
            conn.request('GET' if body is None else 'POST', path,
                         None if body is None else json.dumps(body).encode(), headers=headers)
            response = conn.getresponse()
            value = json.loads(response.read(4 << 20))
        log.append(dict(name=name, path=path, request=body, key=bool(key), status=response.status,
                        create=body is not None and path == route and not body.get('q4t_replay_only'),
                        response=value, reads=len(peer.calls), resources=len(peer.reads)))
        print(name, response.status, [x['type'] for x in value.get('output', [])],
              value.get('error', {}).get('code') if value.get('error') else '', len(peer.calls), flush=True)
        return response.status, value

    def template(k):
        body = copy.deepcopy(requests[k])
        body.update(store=True)
        body['tools'][0].update(server_url=peer.url, authorization=peer.secret)
        return body

    def inspect(name, operation):
        try:
            assert operation()
        except Exception as error:
            records[name] = type(error).__name__+': '+str(error)[:250]
        else:
            records[name] = True

    revision = str(result['revision'])
    fn = dict(type='function', name='read_release_number', description='Return the installed release number.',
              parameters=dict(type='object',properties={},required=[],additionalProperties=False),strict=True)

    for label in ('allow','deny'):
        approved = label=='allow'
        request = template('approval')
        request.update(tool_choice='required', parallel_tool_calls=True, max_tool_calls=2)
        request['tools'].append(fn)
        request['input'] = ('Make BOTH calls in the same parallel tool turn. First use read_release_number '
                            'with no parameters. Also call read_project_record with path="docs/MODEL.md", '
                            'start_line=1 and line_count=3. Both are independent. Do not answer yet.')
        request.pop('text')
        n = len(peer.calls)
        status, parent = call(label+'-parent',request)
        assert n==len(peer.calls) and status==200 and parent['status']=='completed'
        ask = example.one_item(parent, 'mcp_approval_request')
        local = example.one_item(parent, 'function_call')
        assert ask['server_label']=='project' and ask['name']=='read_project_record'
        assert json.loads(ask['arguments'])==ARGUMENTS
        assert local['name']==fn['name'] and json.loads(local['arguments'])=={} and local['status']=='completed'
        follow = template('follow')
        if not approved:
            follow.pop('text')
        decision = dict(type='mcp_approval_response',approval_request_id=ask['id'],approve=approved)
        review = [dict(proposal=ask.copy(),approve=approved)]
        supplied = {local['call_id']:revision}
        item = dict(type='function_call_output',call_id=local['call_id'],output=revision)
        follow.update(previous_response_id=parent['id'], input=[decision,item] if approved else [item,decision])
        if approved:
            for change in ('missing','mismatch'):
                bad = copy.deepcopy(follow)
                if change=='missing':
                    bad['input'].pop()
                else:
                    bad['input'][-1]['call_id']='other'
                status,error = call(change,bad)
                assert status==400 and n==len(peer.calls)
                records[change]=error['error']['param']
        inspect(label+'-submission', lambda: client.verified_response_tool_submission(
            parent,supplied,follow,response_id=parent['id'],request=request,mcp_decisions=review)==follow)
        # The test owns both original arrays and a separate fixed read-only policy.
        assert [r['type'] for r in follow['input']].count('mcp_approval_response')==1
        assert follow['input'][int(not approved)]==decision and decision['approve'] is approved
        assert follow['input'][int(approved)]==item and decision['approval_request_id']==ask['id']
        key = secrets.token_hex(24)
        status,answer = call(label+'-submission',follow,key=key)
        if status!=200:
            records[label+'-http']=False
            continue
        assert len(peer.calls)==n+int(approved) and len(peer.reads)==len(peer.calls)
        stored = call(label+'-get',path=route+'/'+answer['id'])
        status,replay = call(label+'-replay',dict(follow,q4t_replay_only=True),key=key)
        assert len(peer.calls)==n+int(approved) and len(peer.reads)==len(peer.calls)
        status_page,page = call(label+'-inputs',path=route+'/'+answer['id']+'/input_items?order=asc')
        records[label+'-page'] = (status_page==200 and [x['type'] for x in page.get('data',[])][-2:]
                                  == [x['type'] for x in follow['input']])
        call_item = example.one_item(answer,'mcp_call')
        records[label+'-identity'] = (call_item['approval_request_id']==ask['id'] and
            answer['status']=='completed' and answer['previous_response_id']==parent['id'])
        records[label+'-readback'] = (stored[0]==status==200 and
            all(x['id']==answer['id'] and x['output']==answer['output'] for x in (stored[1], replay)))
        inspect(label+'-reader',lambda: client.read_response_resource(
            answer,request=follow,response_id=answer['id'],mcp_approval_requests=[ask]) is answer)
        if approved:
            inspect('title-citation',lambda: example.actual_call(answer,peer.calls[0]['source']))
        else:
            records['denied']=(call_item['status']=='failed' and
                               'mcp_approval_denied' in json.dumps(call_item['error']))

    status,plain = call('after',requests['plain'])
    records['continuity'] = status==200 and example.foreground.text(plain).strip()=='42'
    assert len(peer.calls)==len(peer.reads)==1
    assert 'title-citation' in records and records['denied']
    assert all(v is True or (k in ('missing','mismatch') and v) for k,v in records.items()),records


if __name__ == '__main__':
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    repo = stage.parents[1]
    sys.path.insert(0, str(repo))
    run(repo, stage, Path(sys.argv[1]).resolve()/'build', Path(sys.argv[2]).resolve())
