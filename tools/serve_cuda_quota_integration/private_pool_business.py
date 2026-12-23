"""Bounded Thor acceptance of a private CUDA async pool in the text service."""
import argparse
from contextlib import closing, ExitStack
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope import gpu_exclusive
from tools.examples.chat_client import read_json, read_sse
from tools.serve_ops import contracts, identity
from tools.serve_recovery import child, profile_contract
from tools.serve_service import capacity, package


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(2)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in sockets]


def http(port, path, *, body=None, timeout=5):
    with closing(HTTPConnection('127.0.0.1', port, timeout=timeout)) as conn:
        payload = json.dumps(body).encode() if body is not None else None
        conn.request('POST' if body is not None else 'GET', path, body=payload,
                     headers={'Content-Type': 'application/json'} if payload else {})
        response = conn.getresponse()
        data = response.read((2 << 20) + 1)
        package.require(len(data) <= 2 << 20, 'oversized HTTP result')
        return response.status, data


def pool_metrics(port):
    status, payload = http(port, '/metrics')
    package.require(status == 200, 'metrics unavailable')
    values = {}
    for row in payload.decode().splitlines():
        for key in ('async_pool_limit_bytes', 'async_pool_allocations_total',
                    'poisoned', 'backend_failures_total', 'byte_rejections_total'):
            prefix = 'q4t_cuda_quota_' + key + ' '
            if row.startswith(prefix):
                package.require(key not in values, 'duplicate quota metric')
                values[key] = int(row[len(prefix):])
    package.require(len(values) == 5 and values['poisoned'] == 0 and
                    values['backend_failures_total'] == values['byte_rejections_total'] == 0,
                    'missing quota metric or unexpected allocation error')
    return values


def owned_listeners(pid, public, ops, engine_sha):
    owner = identity.process(pid, public)
    observer = identity.operations(owner, ops)
    package.require(owner['executable_sha256'] == engine_sha and owner['listener_scope'] == 'loopback',
                    'business listener does not belong to the candidate')
    return dict(pid=pid, start_ticks=owner['start_ticks'], public_inode=owner['listener_inode'],
                operations_inode=observer['listener_inode'], executable_sha256=engine_sha)


def serve(output, engine, model, profile, lease):
    output.mkdir(mode=0o700)
    public, ops = ports()
    settings = package.settings(public, 0, operations_port=ops, capacity_profile=profile,
        application_state=dict(package.APPLICATION_LIMITS, directory=str(output/'objects'),
                               profile='q4t-objects-v1'))
    args = package.command(engine.parent, dict(settings=settings, model_dir=str(model)),
                           state_directory=output)
    package.require(Path(args[0]) == engine, 'unexpected executable')
    package.save(output/'argv.json', args)
    engine_sha = package.sha(engine)
    with (output/'engine.log').open('xb') as log:
        process = subprocess.Popen(args, cwd=ROOT, stdout=log, stderr=log, pass_fds=(lease,))
    result = dict(pid=process.pid, passed=False)
    try:
        deadline = time.monotonic() + 190
        while time.monotonic() < deadline:
            package.require(process.poll() is None, 'engine stopped during startup')
            try:
                if 'listeners' not in result:
                    result['listeners'] = owned_listeners(process.pid, public, ops, engine_sha)
                if http(ops, '/readyz', timeout=1)[0] == 200:
                    break
            except contracts.InvalidObservation as error:
                if error.code != 'listener_owner_unverified':
                    raise
            except OSError:
                pass
            time.sleep(.4)
        else:
            raise TimeoutError('model readiness')
        status, raw = http(ops, '/v1/config')
        package.require(status == 200, 'effective config unavailable')
        config = json.loads(raw)
        (output/'config.json').write_bytes(raw)
        profile_contract.configuration(profile, contracts.configuration(config, version=5))
        maximum = profile['cuda_async_pool_limit_mib'] << 20
        package.require(config['cuda_async_pool']['source'] == 'cli' and
                        config['cuda_async_pool']['effective_limit_bytes'] == maximum,
                        'allocator did not install the configured maximum')
        status, raw = http(public, '/v1/capabilities')
        caps = json.loads(raw)
        (output/'capabilities.json').write_bytes(raw)
        package.require(status == 200 and package.supports_async_pool(caps) and
                        caps['protocol_source_sha256'] == config['protocol_source_sha256'],
                        'private pool capability differs')
        before = pool_metrics(ops)
        answers = []
        for stream in (False, True):
            request = dict(model=config['model'], temperature=0, enable_thinking=False,
                max_completion_tokens=32, stream=stream, messages=[
                    dict(role='user', content='Compute 17 + 25. Reply only with the integer.')])
            if stream:
                request['stream_options'] = dict(include_usage=True)
            status, raw = http(public, '/v1/chat/completions', body=request, timeout=90)
            (output/('sse.wire' if stream else 'json.wire')).write_bytes(raw)
            package.require(status == 200, 'chat failed')
            turn = (read_sse if stream else read_json)(io.BytesIO(raw))
            package.require(turn.finish_reason == 'stop' and turn.message['content'].strip() == '42'
                            and turn.usage['completion_tokens'] > 0, 'incomplete or incorrect chat')
            answers.append(dict(answer=turn.message['content'].strip(), usage=turn.usage,
                                stream=stream, finish_reason=turn.finish_reason))
        package.require(owned_listeners(process.pid, public, ops, engine_sha) == result['listeners'],
                        'business listener owner changed')
        after = pool_metrics(ops)
        package.require(before['async_pool_limit_bytes'] == after['async_pool_limit_bytes'] == maximum and
                        after['async_pool_allocations_total'] > before['async_pool_allocations_total'] and
                        http(ops, '/readyz')[0] == 200, 'business never used the bounded pool or lost readiness')
        result.update(passed=True, before=before, after=after, answers=answers)
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            result['exit'] = process.wait(35)
        except subprocess.TimeoutExpired:
            process.kill()
            result['exit'] = process.wait(10)
        with ExitStack() as stack:
            sockets = [stack.enter_context(socket.socket()) for _ in range(2)]
            result['listeners_remaining'] = [port for port, sock in zip((public, ops), sockets)
                                             if sock.connect_ex(('127.0.0.1', port)) == 0]
        result['passed'] &= result['exit'] == 0 and not result['listeners_remaining']
        package.save(output/'result.json', result)
    package.require(result['passed'], 'model cleanup failed')
    return caps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('engine', 'probe', 'model-dir', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    child.verify_lease(lease, gpu_exclusive.common_lock())
    args.output.mkdir(mode=0o700)
    def expired(_signal, _frame):
        raise TimeoutError('private pool acceptance deadline')
    signal.signal(signal.SIGALRM, expired)
    signal.alarm(660)
    with (args.output/'native.stdout').open('xb') as out, (args.output/'native.stderr').open('xb') as err:
        probe = subprocess.Popen([args.probe.resolve(strict=True), 'private_pool', str(os.getpid())],
                                 stdout=out, stderr=err, pass_fds=(lease,))
        try:
            package.require(probe.wait(45) == 0, 'CUDA pool device probe failed')
        finally:
            if probe.poll() is None:
                probe.kill()
                probe.wait(5)
    rows = [json.loads(s) for s in (args.output/'native.stdout').read_bytes().splitlines()]
    package.require(rows[-1] == dict(event='result', mode='private_pool', passed=True,
                        verified_buffers=3, verified_bytes=60 << 20, checkpoints=4) and
                    any(r == dict(event='private_pool', pool_limit=32 << 20,
                        quota_limit=40 << 20, default_unchanged=True, captured_nodes=0) for r in rows),
                    'native storage or allocation checks incomplete')
    selected = capacity.normalize(dict(version=1, max_len=8192, max_prefill=2048,
        max_tokens=256, max_inflight_requests=8, max_queued_requests=2, cuda_async_pool_limit_mib=1024))
    pair = profile_contract.profiles(selected)
    observed = {role: serve(args.output/role, args.engine.resolve(strict=True),
                            args.model_dir.resolve(strict=True), profile, lease) for role, profile in pair.items()}
    binding = profile_contract.capability_pair(observed['primary'], observed['light'])
    package.save(args.output/'result.json', dict(model_starts=2, requests=4, passed=True,
                 native_pid=probe.pid, profiles=pair, capabilities_sha256=binding))
    signal.alarm(0)


if __name__ == '__main__':
    main()
