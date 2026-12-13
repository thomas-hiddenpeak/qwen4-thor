"""Check the exact and pre-ASR public plans on one isolated, disposable server."""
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
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'tools/examples'), str(ROOT)]
from chat_client import ChatClient, RemoteError, dump_json
from tools.evalscope.gpu_exclusive import common_lock
from tools.serve_recovery.child import verify_lease
from tools.serve_recovery.profile_evidence import CHAT_AUDIO_SOURCE_SHA, chat_audio_request
from tools.serve_preflight.check_schema import check_value, validators


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def port():
    import socket
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class CapturingClient(ChatClient):
    def _post(self, path, body, timeout):
        # Freeze the exact bytes at submission, including for negative controls.
        encoded = dump_json(body).encode()
        row = dict(path=path, request=json.loads(encoded), request_sha256=digest(encoded))
        self.rows.append(row)
        assert len(self.rows) <= 6
        try:
            with super()._post(path, body, timeout) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
                assert len(raw) <= 8 * 1024 * 1024
                replay = io.BytesIO(raw)
                replay.status, replay.headers = response.status, response.headers
                row.update(status=response.status, response=raw.decode(), response_sha256=digest(raw))
                return replay
        except RemoteError as error:
            row.update(status=error.status, response=error.body, response_sha256=digest(error.body.encode()))
            raise


def run(args):
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    work = args.output.resolve()
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    installed = args.installation.resolve()
    published = json.loads((ROOT / 'docs/evidence/serve-observer-mov-release-20261213/issued.json').read_bytes())['publication']
    candidate = json.loads((args.binary.parent / 'native-build.json').read_bytes())
    assert digest(args.binary.read_bytes()) == candidate['candidate']
    assert digest((installed / 'service/manifest.json').read_bytes()) == published['primary']
    assert digest((installed / 'service/engine/q4t').read_bytes()) == candidate['registered_engine'] == published['engine']
    manifest = json.loads((installed / 'service/engine/manifest.json').read_bytes())
    ledger = installed / 'service-native-state/ledger.json'
    frozen = ledger.read_bytes()
    state = json.loads(frozen)['state']
    assert state['desired'] == 'STOPPED' and not any(state['active'].values())
    wav = (ROOT / 'tests/fixtures/asr/asr_zh.wav').read_bytes()
    assert digest(wav) == CHAT_AUDIO_SOURCE_SHA
    audio = chat_audio_request(base64.b64encode(wav).decode())
    for k in ('store', 'n'):
        audio.pop(k)
    model, alias, pin = audio['model'], 'project/voice', candidate['protocol']
    docs = validators()
    service, ops = port(), port()
    assert service != ops
    command = [str(args.binary.resolve()), 'serve', '--model-dir', manifest['model_dir'], '--host', '127.0.0.1',
               '--port', str(service), '--operations-port', str(ops), '--max-seq', '1', '--mtp',
               '--max-len', '8192', '--max-prefill', '2048', '--max-tokens', '128', '--model-alias', alias,
               '--asr-model-dir', manifest['settings']['native_asr']['directory'], '--asr-max-output-tokens', '128',
               '--allow-media', '--object-store-dir', str(work / 'objects')]
    save(work / 'command.json', command)
    client = CapturingClient(f'http://127.0.0.1:{service}/v1')
    client.rows = []
    report = dict(status='INCOMPLETE', starts=0, candidate=candidate['candidate'], revision=published['publication_revision'],
                  protocol=pin, audio_sha256=CHAT_AUDIO_SOURCE_SHA)
    def health(path):
        with closing(HTTPConnection('127.0.0.1', ops, timeout=3)) as conn:
            conn.request('GET', path)
            reply = conn.getresponse()
            return reply.status, reply.read()
    proc = None
    try:
        with (work / 'model.log').open('xb') as log:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, pass_fds=(fd,))
        report['starts'] = 1
        deadline = time.monotonic() + 210
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                if health('/readyz')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(.35)
        else:
            raise RuntimeError('candidate did not become ready')
        assert digest(Path('/proc', str(proc.pid), 'exe').read_bytes()) == candidate['candidate']
        status, config = health('/v1/config')
        assert status == 200 and json.loads(config)['protocol_source_sha256'] == pin

        if args.captured_audio is not None:
            previous = json.loads((args.captured_audio.parent / 'device.json').read_bytes())
            assert previous['candidate'] == candidate['candidate'] and previous['protocol'] == pin
            rows = json.loads(gzip.decompress(args.captured_audio.read_bytes()))
            assert [row['status'] for row in rows[:2]] == [200, 200]
            single, two = [json.loads(row['response']) for row in rows[:2]]
            assert all(check_value(value, docs) == 'preflight' for value in (single, two))
            assert single['audio']['parts'] == 1 and two['audio']['parts'] == 2
            assert two['requested_model'] == alias and two['input']['capacity'] > single['input']['capacity']
            report['reused_audio_wire_sha256'] = digest(args.captured_audio.read_bytes())
        else:
            single = client.preflight(audio, protocol_sha256=pin)
            assert check_value(single, docs) == 'preflight' and single['model'] == model
            assert 'requested_model' not in single and single['audio']['parts'] == 1
            double = deepcopy(audio)
            double['model'] = alias
            double['messages'][0]['content'].append(deepcopy(audio['messages'][0]['content'][1]))
            two = client.preflight(double, include_prompt=True, include_token_ids=True, protocol_sha256=pin)
            assert check_value(two, docs) == 'preflight' and two['requested_model'] == alias
            assert two['audio']['parts'] == 2 and two['input']['capacity'] > single['input']['capacity']
        pdf = (ROOT / 'tests/fixtures/file_nested/page.pdf').read_bytes()
        text = dict(model=alias, messages=[dict(role='user', content=[
            dict(type='file', file=dict(filename='project.pdf', file_data=base64.b64encode(pdf).decode())),
            dict(type='text', text='Read the project record.')])], moderation=dict(model=model))
        exact = client.preflight(text, include_prompt=True, include_token_ids=True, protocol_sha256=pin)
        assert check_value(exact, docs) == 'preflight' and exact['requested_model'] == alias
        assert exact['model'] == model and 'Embedded actual PDF 42' in exact['prompt']
        assert exact['file_preparation']['source_bytes'] == len(pdf) and exact['moderation']['scores_executed'] is False
        try:
            client.preflight(dict(audio, model='project/unserved'), protocol_sha256=pin)
        except RemoteError as error:
            assert error.status == 404 and error.param == 'model'
        else:
            raise AssertionError('unserved model accepted')
        answer = client.complete(dict(audio, model=alias))
        assert answer.model == alias and answer.finish_reason == 'stop' and answer.message['content'].strip() == '交易'
        assert answer.usage['prompt_tokens_details']['audio_tokens'] > 0
        assert health('/readyz')[0] == 200
        report.update(status='PASS', exact_prompt_tokens=exact['prompt_tokens'], file=exact['file_preparation'],
                      moderation=exact['moderation'], audio_bounds=[v['input'] for v in (single, two)],
                      audio_parts=[1,2], answer=answer.message['content'], answer_audio_tokens=answer.usage['prompt_tokens_details']['audio_tokens'])
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=40)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=8)
        data = json.dumps(client.rows, ensure_ascii=False, separators=(',', ':')).encode()
        (work / 'http.json.gz').write_bytes(gzip.compress(data, mtime=0))
        report.update(model_exit=proc.returncode if proc else None, posted=len(client.rows),
                      registered_ledger_unchanged=ledger.read_bytes() == frozen)
        save(work / 'device.json', report)
    assert report['model_exit'] == 0 and report['registered_ledger_unchanged']


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    for name in ('installation', 'binary', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--captured-audio', type=Path)
    run(parser.parse_args())
