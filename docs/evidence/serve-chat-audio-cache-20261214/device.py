"""Exercise audio cache boundaries and a real project-tool round trip on one Thor lease."""
import argparse
import base64
from contextlib import closing
from copy import deepcopy
import gzip
import hashlib
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main(args):
    repo, out = args.repo.resolve(), args.output.resolve()
    sys.path[:0] = [str(repo), str(repo / 'tools/examples')]
    from chat_client import append_tool_results, prepare_tool_calls, read_json, read_sse
    from tools.evalscope.gpu_exclusive import common_lock
    from tools.serve_recovery.child import verify_lease
    from tools.serve_recovery.profile_evidence import CHAT_AUDIO_SOURCE_SHA, chat_audio_request

    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    out.mkdir(parents=True, mode=0o700, exist_ok=False)
    issued_path = (repo / 'docs/evidence/serve-observer-mov-release-20261213/issued.json')
    issued = json.loads(issued_path.read_bytes())['publication']
    root = args.installation.resolve()
    receipt = json.loads(args.build_receipt.read_bytes())
    assert digest(root / 'service/manifest.json') == issued['primary']
    assert digest(root / 'service/engine/q4t') == receipt['registered_engine'] == issued['engine']
    assert digest(args.binary) == receipt['candidate']
    ledger = root / 'service-native-state/ledger.json'
    def registered_state():
        state = json.loads(ledger.read_bytes())['state']
        assert state['desired'] == 'STOPPED' and not any(state['active'].values())
        return digest(ledger)
    original = registered_state()
    manifest = json.loads((root / 'service/engine/manifest.json').read_bytes())
    wav = repo / 'tests/fixtures/asr/asr_zh.wav'
    assert digest(wav) == CHAT_AUDIO_SOURCE_SHA
    source = repo / 'docs/MODEL.md'
    common = chat_audio_request(base64.b64encode(wav.read_bytes()).decode())
    common.pop('n')
    common.pop('store')
    parts = common['messages'][0]['content']
    question = parts[0]
    audio = parts[1]
    audio['prompt_cache_breakpoint'] = dict(mode='explicit', ttl='12h')
    parts[:] = [dict(type='text', text='项目参考资料\n' + source.read_text()[:4200]), audio, question]
    common.update(prompt_cache_key='q4t-audio-project', prompt_cache_options=dict(mode='explicit'))
    service, ops = port(), port()
    assert service != ops
    token = secrets.token_hex(32)
    policy = out / 'client-policy.json'
    save(policy, dict(version=3, revision=0, fair_queue=True, gateway_token=token, clients=[
        dict(id='audio-project', max_inflight=2, max_control_inflight=2, max_prompt_tokens=24576,
             max_output_tokens=1024, max_body_bytes=4 << 20, requests_per_minute=30,
             tokens_per_minute=220000)]))
    command = [str(args.binary.resolve()), 'serve', '--model-dir', manifest['model_dir'], '--host',
               '127.0.0.1', '--port', str(service), '--operations-port', str(ops), '--mtp',
               '--max-seq', '1', '--max-len', '8192', '--max-prefill', '2048', '--max-tokens', '128',
               '--asr-model-dir', manifest['settings']['native_asr']['directory'],
               '--asr-max-output-tokens', '128', '--object-store-dir', str(out / 'objects'),
               '--client-policy-file', str(policy)]
    save(out / 'command.json', command)
    observed = dict(status='INCOMPLETE', revision=issued['publication_revision'], starts=0,
                    candidate=receipt['candidate'], protocol=receipt['protocol'],
                    audio_sha256=digest(wav), document_sha256=digest(source), cases={})
    wire = {}
    def http(path, body=None, label=None, control=False):
        headers = {} if control else {'X-Q4T-Gateway-Token': token, 'X-Q4T-Client-Id': 'audio-project'}
        data = None if body is None else json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode()
        if data is not None:
            assert label and len(wire) < 8
            headers['Content-Type'] = 'application/json'
        with closing(HTTPConnection('127.0.0.1', ops if control else service,
                                    timeout=3 if control else 150)) as conn:
            conn.request('GET' if data is None else 'POST', path, data, headers)
            resp = conn.getresponse()
            raw = resp.read((4 << 20) + 1)
            assert len(raw) <= 4 << 20
            if label:
                wire[label] = dict(path=path, request=json.loads(data), http=resp.status,
                                   request_sha256=hashlib.sha256(data).hexdigest(), response=raw.decode())
                with (out / 'http.json.gz').open('wb') as dest:
                    dest.write(gzip.compress(json.dumps(wire, ensure_ascii=False).encode(), mtime=0))
            return resp.status, raw
    def chat(label, body):
        status, raw = http('/v1/chat/completions', body, label)
        assert status == 200, (label, status, raw[:700])
        answer = (read_sse if body.get('stream') else read_json)(io.BytesIO(raw))
        observed['cases'][label] = dict(id=answer.id, finish=answer.finish_reason, usage=answer.usage,
                                         message=answer.message)
        return answer
    proc = None
    try:
        with (out / 'model.log').open('xb') as log:
            proc = subprocess.Popen(command, cwd=repo, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, pass_fds=(fd,))
        observed.update(starts=1, pid=proc.pid)
        until = time.monotonic() + 230
        while time.monotonic() < until and proc.poll() is None:
            try:
                if http('/readyz', control=True)[0] == 200: break
            except OSError:
                pass
            time.sleep(.35)
        else:
            raise RuntimeError('Candidate did not become ready')
        assert digest(Path('/proc', str(proc.pid), 'exe')) == receipt['candidate']
        status, raw = http('/v1/config', control=True)
        config = json.loads(raw)
        assert status == 200 and config['protocol_source_sha256'] == receipt['protocol']
        if not args.tool_only:
            bad = deepcopy(common)
            bad['messages'][0]['content'][1]['prompt_cache_breakpoint']['ttl'] = '1h'
            status, raw = http('/v1/chat/preflight', {'request': bad}, 'invalid-ttl')
            assert status == 400 and json.loads(raw)['error']['param'].endswith(
                'messages[0].content[1].prompt_cache_breakpoint.ttl'), (status, raw[:600])
            status, raw = http('/v1/chat/preflight', {'request': common}, 'preflight')
            prep = json.loads(raw)
            assert status == 200 and prep['status'] == 'requires_audio_preparation'
            assert prep['input']['tokens'] is None and prep['checks']['gpu_executed'] is False
            first = chat('write', common)
            follow = deepcopy(common)
            follow.update(stream=True, stream_options=dict(include_usage=True))
            follow['messages'][0]['content'][-1]['text'] += ' 请只写答案。'
            second = chat('read', follow)
            unmarked = deepcopy(common)
            del unmarked['messages'][0]['content'][1]['prompt_cache_breakpoint']
            third = chat('no-marker', unmarked)
            for answer in (first, second, third):
                assert answer.finish_reason == 'stop' and answer.message['content'].strip() == '交易'
                assert answer.usage['prompt_tokens_details']['audio_tokens'] > 0
            def cached(answer):
                return answer.usage['prompt_tokens_details']['cached_tokens']
            assert cached(first) == cached(third) == 0 and cached(second) >= 1024
            text = (out / 'model.log').read_text()
            writes = re.findall(r'\[prefix-cache\] request=' + re.escape(first.id) +
                                r' event=write prefix=(\d+) ttl=(\d+) saved=(\d+) bytes=(\d+)', text)
            reads = re.findall(r'\[session-cache\] request=' + re.escape(second.id) +
                               r' event=restore prefix=(\d+) ms=\S+ error=(\S+) source=(\w+) layout=(\w+)', text)
            assert len(writes) == 1 and tuple(map(int, writes[0][:3])) == (cached(second), 43200, 1)
            assert int(writes[0][3]) > 0 and reads == [(str(cached(second)), 'none', 'shared', 'mtp')]
            assert not re.search(r'\[prefix-cache\] request=' + re.escape(third.id) + r' event=write', text)
            observed.update(writes=writes, reads=reads)
        tool = dict(type='function', function=dict(name='read_release', description='Read the registered project release',
                    parameters=dict(type='object', properties={}, additionalProperties=False)))
        call = deepcopy(common)
        call['messages'][0]['content'][-1]['text'] = '调用 read_release 查询项目实际登记的发行号，然后只写该整数。'
        call.update(tools=[tool], tool_choice=dict(type='function', function=dict(name='read_release')),
                    max_completion_tokens=64)
        turn = chat('tool', call)
        def empty_args(value):
            assert value == {}
        requests = prepare_tool_calls(turn, {'read_release': empty_args})
        assert len(requests) == 1 and requests[0].name == 'read_release'
        release = json.loads(issued_path.read_bytes())['publication']['publication_revision']
        call['messages'] = append_tool_results(call['messages'], turn,
                                             {requests[0].call_id: json.dumps({'release': release})})
        call.update(tool_choice='none', stream=True, stream_options=dict(include_usage=True))
        end = chat('tool-answer', call)
        assert end.finish_reason == 'stop' and end.message['content'].strip() == str(release)
        assert http('/readyz', control=True)[0] == 200
        observed['status'] = 'PASS'
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=40)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=8)
        policy.unlink(missing_ok=True)
        observed.update(model_exit=proc.returncode if proc else None, posted=len(wire),
                        registered_ledger_unchanged=registered_state() == original)
        save(out / 'result.json', observed)
    assert observed['registered_ledger_unchanged'] and observed['model_exit'] == 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('repo', 'installation', 'binary', 'build-receipt', 'output'):
        ap.add_argument('--' + name, required=True, type=Path)
    ap.add_argument('--tool-only', action='store_true')
    os.umask(0o077)
    main(ap.parse_args())
