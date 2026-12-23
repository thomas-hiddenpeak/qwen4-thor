"""Bounded Thor check for custom names shared with hosted agents. Requires an inherited GPU lease."""
from contextlib import ExitStack, closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import shutil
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
    assert stat.f_bavail * stat.f_frsize >= 12 * 2**30
    output.mkdir(mode=0o700, exist_ok=False)
    source = work/'live/objects'
    assert all(p.is_file() and not p.is_symlink() for p in source.iterdir())
    snapshot = {p.name:sha(p) for p in source.iterdir()}
    assert snapshot
    shutil.copytree(source, output/'objects')
    assert snapshot == {p.name:sha(p) for p in (output/'objects').iterdir()}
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
    signal.alarm(400)
    started = time.monotonic()
    try:
        with (output/'model.log').open('xb') as log:
            proc = subprocess.Popen(cmd, cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, pass_fds=(fd,))
        result.update(starts=1, pid=proc.pid, snapshot=snapshot)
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
        assert snapshot == {p.name:sha(p) for p in source.iterdir()}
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
    from tools.examples.project_records import ProjectRecords, parse_custom_read
    from tools.serve_responses import stream_client as reader

    log = result['requests']
    checks = result['checks'] = {}
    target = '/v1/responses'
    name = 'multi_agent_list_agents'
    literal = 'READ docs/MODEL.md 1 3'
    assert result['revision'] == 794

    def send(key, data=None, path=target, *, selected=True, expected=200):
        assert proc.poll() is None and len(log) < 5
        headers = {'Content-Type': 'application/json'}
        if selected:
            headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
        method = 'GET' if data is None else 'POST'
        row = dict(name=key, path=path, method=method, request=data, headers=headers)
        log.append(row)
        with closing(HTTPConnection('127.0.0.1', port, timeout=80)) as conn:
            conn.request(method, path, None if data is None else json.dumps(data).encode(), headers)
            response = conn.getresponse()
            raw = response.read((2 << 20)+1)
            assert len(raw) <= (2 << 20)
            row.update(status=response.status, media=response.getheader('Content-Type', ''))
            if row['media'].startswith('text/event-stream'):
                body = [json.loads(line[5:]) for line in raw.splitlines()
                        if line.startswith(b'data:') and line[5:].lstrip().startswith(b'{')]
            else:
                body = json.loads(raw)
            row.update(body=body)
        checks[key] = row['status'] == expected
        info = body[-1].get('type') if isinstance(body, list) and body else (
            (body.get('error') or {}).get('param') or body.get('status') if isinstance(body, dict) else '-')
        print(key, row['status'], info, flush=True)
        return body

    first = read(work/'live/result.json')
    assert first['engine'] == result['engine'] and first['protocol'] == result['protocol']
    assert first['protected'] == result['protected'] and first['protected_unchanged']
    assert first['model_exit'] == 0 and first['ports_free'] and len(first['requests']) == 7
    assert all(first['checks'].values()) and first['status'] == 'INCOMPLETE'
    prior = {r['name']: r for r in first['requests']}
    events = prior['direct']['body']
    live = prior['direct']['request']
    tool, = live['tools']
    common = {k:live[k] for k in ('model', 'temperature', 'max_output_tokens',
                                  'reasoning', 'store', 'parallel_tool_calls')}
    terminal = events[-1]['response']
    rid = terminal['id']
    endpoint = target + '/' + rid
    stored = send('restored', path=endpoint)
    assert stored == prior['stored']['body'] and stored['output'] == terminal['output']
    delta = next(t for t in events if t['type'] == 'response.custom_tool_call_input.delta')
    after = delta['sequence_number']
    assert prior['resume']['body'] == events[after+1:]
    cursor = reader.ResponseStreamCursor(rid)
    try:
        reader.read_response_terminal(events[:after+1], request=live, cursor=cursor)
    except reader.ResponseStreamProtocolError as exc:
        assert 'before a terminal' in str(exc)
    else:
        raise AssertionError('incomplete prefix delivered')
    # The SDK commits a complete tool transcript only after terminal verification.
    safe = cursor.sequence_number
    assert safe == 1 < after and events[safe]['type'] == 'response.in_progress'
    assert not cursor.saw_output and not cursor.terminal
    result.update(observed=after, safe=safe)
    replay = send('safe-resume', path=endpoint+f'?stream=true&include_obfuscation=false&starting_after={safe}')
    assert replay == events[safe+1:]
    resumed = reader.read_response_terminal(replay, request=live, cursor=cursor)
    assert resumed == terminal and cursor.terminal and cursor.sequence_number == len(events)-1
    base, plain = prior['regular']['request'], prior['regular']['body']
    selected, allowed = prior['allowed']['request'], prior['allowed']['body']
    for key, resource, request in [('regular', plain, base), ('allowed', allowed, selected),
                                   ('direct', terminal, live), ('stored', stored, live)]:
        options = dict(request=request, response_id=resource['id'])
        if key == 'stored':
            options.update(retrieval_include=[])
        call, = reader.response_client_calls(resource, **options)
        assert call['type'] == 'custom_tool_call' and call['name'] == name and call['input'] == literal
        assert not any(v['type'].startswith('multi_agent') for v in resource['output'])
    assert stored['id'] == rid and call in resumed['output']
    result['call_id'] = call['call_id']
    record = ProjectRecords(work.parents[1]).read(parse_custom_read(call['input']))
    payload = json.dumps(record, ensure_ascii=False)
    items = reader.response_tool_outputs(stored, {call['call_id']: payload}, **options)
    assert items == [dict(type='custom_tool_call_output', call_id=call['call_id'], output=payload)]
    follow = dict(common, previous_response_id=rid, input=items, tools=[tool], tool_choice='none',
                  instructions='Read the first line of the returned document. Reply with the exact '
                               'identifier inside parentheses only, without parentheses or formatting.')
    final = send('follow', follow)
    if final.get('id'):
        route = target + '/' + final['id']
        page = send('history', path=route + '/input_items?order=asc&limit=100')
        saved = send('saved-answer', path=route)
        bound = [i for i in page.get('data', []) if i.get('call_id') == call['call_id']]
        checks['bound'] = ([i['type'] for i in bound] == ['custom_tool_call', 'custom_tool_call_output']
                           and bound[0].get('input') == literal and bound[1].get('output') == payload)
        checks['answer'] = (final['status'] == 'completed' and saved['output'] == final['output']
                            and ''.join(p['text'] for i in final['output'] if i['type'] == 'message'
                                        for p in i['content'] if p['type'] == 'output_text').strip() == 'qwen4_exp')
    print('failed', [key for key, val in checks.items() if not val], flush=True)
    assert len(log) == 5 and all(checks.values())


if __name__ == '__main__':
    os.umask(0o077)
    stage = Path(__file__).resolve().parent
    repo = stage.parents[1]
    sys.path.insert(0, str(repo))
    run(repo, stage, Path(sys.argv[1]).resolve()/'build', Path(sys.argv[2]).resolve())
