"""Bounded TLS recovery of one historical project query and one alias query."""
import argparse
from contextlib import closing, contextmanager, ExitStack
import gzip
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.gpu_exclusive import common_lock
from tools.project_tasks import engine, migration, migration_fixtures, runner, store, transport
from tools.project_tasks.live_worker import QUESTION
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_realtime.ingress_fixture import NativeIngress
from tools.serve_recovery.child import verify_lease
from tools.serve_recovery.test_native_access import certificates

MODEL = 'qwen3.8-flash-next'
ALIAS = '项目/voice'
KEY = 'migration-query'
OPTIONS = dict(max_requests=2, max_tools=1, max_tokens=256)
ISSUED = HERE.parent / 'serve-observer-mov-release-20261213'


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in sockets]


def protected(build):
    state = build / 'service-native-state'
    ledger = read(state / 'ledger.json')['state']
    assert ledger['desired'] == 'STOPPED' and not any(ledger['active'].values())
    return {str(p.relative_to(state)): digest(p) for p in state.rglob('*') if p.is_file()
            and (p == state / 'ledger.json' or p.relative_to(state).parts[0].startswith(
                ('client-', 'outer-recovery')))}


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=35)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=8)


@contextmanager
def server(bundle, binary, directory, settings, expected, aliases, summary):
    fd, tls, keys, token, policy, (service, ops, front) = settings
    manifest = read(bundle / 'engine/manifest.json')
    directory.mkdir(mode=0o700)
    command = [str(binary), 'serve', '--model-dir', manifest['model_dir'], '--host',
               '127.0.0.1', '--port', str(service), '--operations-port', str(ops),
               '--mtp', '--max-seq', '1', '--max-len', '8192', '--max-prefill', '2048',
               '--max-tokens', str(OPTIONS['max_tokens']), '--object-store-dir',
               str(directory / 'objects'), '--client-policy-file', str(policy)]
    if aliases:
        command.extend(['--asr-model-dir', manifest['settings']['native_asr']['directory'],
                        '--asr-max-output-tokens', '128'])
        for alias in aliases:
            command.extend(['--model-alias', alias])
    save(directory / 'command.json', command)

    def get(path):
        with closing(HTTPConnection('127.0.0.1', ops, timeout=3)) as conn:
            conn.request('GET', path)
            reply = conn.getresponse()
            return reply.status, reply.read(1 << 20)

    receipt = dict(binary=digest(binary), protocol=expected, aliases=len(aliases))
    summary['servers'].append(receipt)
    assert len(summary['servers']) <= 2
    with (directory / 'server.log').open('xb') as log:
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=log, pass_fds=(fd,))
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline and process.poll() is None:
            try:
                if get('/readyz')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(.3)
        else:
            raise RuntimeError('model not ready')
        assert digest(Path('/proc', str(process.pid), 'exe')) == receipt['binary']
        status, data = get('/v1/config')
        config = json.loads(data)
        assert status == 200 and config['model'] == MODEL and config['model_aliases'] == aliases
        assert config['protocol_source_sha256'] == expected
        ingress = NativeIngress(directory / 'ingress', bundle / 'bin/q4t-ingress', front, service,
                                ops, token, keys, tls, lambda: process.poll() is None)
        try:
            yield
            assert get('/readyz')[0] == 200
            receipt['ready_after_tasks'] = True
        finally:
            ingress.close()
    finally:
        stop(process)
        (directory / 'ingress/ingress.json').unlink(missing_ok=True)
        receipt['exit'] = process.returncode
    assert receipt['exit'] == 0


def start_query(runtime, directory, profile, root):
    """Only stop our own writer once SQLite has durably committed the real read."""
    directory.mkdir(mode=0o700)
    store.init(root)
    argv = [sys.executable, '-IB', ROOT / 'tools/project_tasks/migration_worker.py',
            runtime, root, profile, ROOT, directory, str(OPTIONS['max_tokens']), QUESTION]
    with (directory / 'worker.log').open('xb') as log:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    try:
        deadline = time.monotonic() + 95
        while time.monotonic() < deadline and child.poll() is None:
            if (directory / 'boundary.json').exists():
                break
            time.sleep(.05)
        else:
            raise RuntimeError('project writer did not reach tool_result')
        with (directory / 'boundary.json').open() as f:
            boundary = json.load(f)
        assert boundary['pid'] == child.pid and boundary['kind'] == 'tool_result'
        child.kill()
        assert child.wait(timeout=5) == -9
    finally:
        stop(child)
    with store.open_task(root, boundary['task_id']) as ledger:
        state = engine.replay(ledger)
        assert ledger.events()[-1]['kind'] == 'tool_result'
        assert state['phase'] == 'TOOLS_PENDING' and state['tool_results'] == 1
        assert state['requests'] == state['preflight_checks'] == 1
        assert ledger.spec['runtime_sources'] == {
            k: digest(runtime / k) for k in engine.RUNTIME_FILES}
        return dict(prefix=state['revision'], reads=digest(directory / 'read-observations.jsonl'),
                    source=store.digest(ledger.spec['runtime_sources']), writer_exit=child.returncode)


def finish_query(root, profile, directory, before, *, upgrade):
    config, binding = transport.profile(profile)
    client = transport.Client(config)
    plan = directory / 'plan.json'
    if upgrade:
        result = migration.prepare(root, binding, KEY, plan, 'Reviewed Chat model discovery', protocol=True)
        assert result['protocol_changed'] and not result['key_changed'] and not result['ca_changed']
        assert result['source_release'].startswith('rev780-source-')
        commit = migration.apply(root, binding, KEY, plan, result['plan_sha256'], protocol=True)
        assert commit['migration_applied'] and commit['no_execution']
        repeated = migration.apply(root, binding, KEY, plan, result['plan_sha256'], protocol=True)
        assert repeated['already_applied'] and not repeated['migration_applied']
        before['plan'] = result['plan_sha256']
    else:
        assert before['source'] == store.digest(engine.sources())
    final = runner.resume(root, binding, KEY, client)
    save(directory / 'final.json', final)
    assert final['state'] == 'COMPLETED' and final['outcome'] == 'ANSWERED', final['state']
    assert final['saved_tool_results'] == final['tool_attempts'] == 1 and final['read_repetitions'] == 0
    assert final['requests'] == final['preflight_checks'] == final['runs'] == 2
    assert 'Qwen4ExpForConditionalGeneration' in final['answer'] and '[docs/MODEL.md:L1-L24]' in final['answer']
    assert runner.inspect(root, binding, KEY) == final
    assert runner.submit(root, binding, KEY, QUESTION, client, **OPTIONS) == dict(final, created=False)
    assert digest(directory / 'read-observations.jsonl') == before['reads']
    with store.open_task(root, final['task_id']) as ledger:
        events = ledger.events()
        saved, = (i for i, row in enumerate(events) if row['kind'] == 'tool_result')
        assert events[saved]['digest'] == before['prefix']
        assert all(not r['kind'].startswith('tool_') for r in events[saved+1:])
        assert engine.replay(ledger)['served_model'] == MODEL
        requests = [r['payload'] for r in events if r['kind'] == 'request']
        assert len(requests) == 2
        rows = []
        for n, body in enumerate(requests, 1):
            rows.append(dict(request=body, plan=engine.check_wire(ledger, n).read_text(),
                             stream=ledger.wire(n).read_bytes().decode()))
    return dict(before=before, final=final, model=binding['model'], exchanges=rows)


def get_raw(profile, path):
    config, _ = transport.profile(profile)
    def receive(response, reader):
        assert response.status == 200 and response.headers.get_content_type() == 'application/json'
        return reader.read(1 << 20).decode()
    return transport.Client(config).request('GET', path, None, 10, receive)


def run(args):
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    build = args.build.resolve()
    bundle = (build / 'service').resolve(strict=True)
    published = read(ISSUED / 'issued.json')['publication']
    package = read(ISSUED / 'registration/packages.json')['primary']
    candidate = read(HERE / 'native-build.json')
    verify_registration(build, published)
    assert published['primary'] == digest(bundle / 'manifest.json')
    assert published['engine'] == candidate['registered_engine'] == digest(bundle / 'engine/q4t')
    assert candidate['candidate'] == digest(args.binary)
    assert digest(bundle / 'bin/q4t-ingress') == package['ingress_sha256']
    previous = read(bundle / 'engine/q4t.release.json')['chat_protocol']
    assert previous['protocol_sha256'] == package['protocol']
    baseline = protected(build)
    assert len(baseline) == published['protected_files']
    out = args.output.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    releases = read(ROOT / migration.REGISTRY)['releases']
    idx, = (i for i, r in enumerate(releases) if r['release'].startswith('rev780-source-'))
    runtime = out / 'old'
    migration_fixtures.extract_runtime(idx, runtime)
    work = runtime / '.q4t-work'
    work.mkdir(mode=0o700)
    old, alias = work / 'historical-tasks', work / 'alias-tasks'
    addresses = ports()
    result = dict(status='INCOMPLETE', servers=[], registered=published['publication_revision'],
                  ingress=package['ingress_sha256'])
    evidence = {}
    try:
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            private = Path(tmp)
            pem = private / 'tls'
            certificates(pem)
            tls = dict(certificate=str(pem / 'server.pem'), key=str(pem / 'server.key'), ca='',
                       require_client_certificate=False)
            keys = {name: secrets.token_hex(32) for name in ('historical', 'alias')}
            token = secrets.token_hex(32)
            policy = private / 'clients.json'
            clients = [dict(id=name, max_inflight=2, max_control_inflight=2,
                            max_prompt_tokens=8192, max_output_tokens=512, max_body_bytes=1 << 20,
                            requests_per_minute=30, tokens_per_minute=64000) for name in keys]
            save(policy, dict(version=3, revision=0, fair_queue=True, gateway_token=token, clients=clients))
            settings = (fd, tls, keys, token, policy, addresses)
            def profile(label, owner, name, protocol):
                path = private / (label + '.json')
                save(path, dict(client_id=owner, api_key=keys[owner], connect_host='127.0.0.1',
                    base_url=f'https://127.0.0.1:{addresses[2]}/v1', ca_file=str(pem / 'ca.pem'),
                    model=name, template_sha256=previous['template']['reference_sha256'],
                    protocol_sha256=protocol))
                transport.profile(path)
                return path
            first = profile('previous', 'historical', MODEL, package['protocol'])
            second = profile('candidate', 'historical', MODEL, candidate['protocol'])
            named = profile('alias', 'alias', ALIAS, candidate['protocol'])
            with server(bundle, bundle / 'engine/q4t', out / 'previous', settings,
                        package['protocol'], [], result):
                evidence['previous'] = get_raw(first, '/capabilities')
                before = start_query(runtime, out / 'migration', first, old)
            aliases = [ALIAS, 'project/voice'] + ['"' * 255 + chr(i + 65) for i in range(30)]
            with server(bundle, args.binary.resolve(), out / 'candidate', settings,
                        candidate['protocol'], aliases, result):
                evidence['candidate'] = get_raw(named, '/capabilities')
                evidence['catalog'] = get_raw(named, '/models')
                observed = json.loads(evidence['candidate'])
                assert observed['model_aliases'] == aliases
                assert len(evidence['candidate'].encode()) > 65536
                ids = [row['id'] for row in json.loads(evidence['catalog'])['data']]
                assert ids == [MODEL, *aliases, 'qwen3-asr-0.6b']
                evidence['migration'] = finish_query(old, second, out / 'migration', before, upgrade=True)
                named_before = start_query(ROOT, out / 'alias', named, alias)
                evidence['alias'] = finish_query(alias, named, out / 'alias', named_before, upgrade=False)
        result['status'] = 'PASS'
    finally:
        verify_registration(build, published)
        result.update(protected_unchanged=protected(build) == baseline,
                      protected_files=len(baseline))
        with ExitStack() as stack:
            for port in addresses:
                sock = stack.enter_context(socket.socket())
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(('127.0.0.1', port))
            result['ports_free'] = True
        (out / 'wire.json.gz').write_bytes(gzip.compress(store.encode(evidence), mtime=0))
        save(out / 'result.json', result)
    assert result['protected_unchanged']


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ('build', 'binary', 'output'):
        ap.add_argument('--' + key, type=Path, required=True)
    os.umask(0o077)
    run(ap.parse_args())
