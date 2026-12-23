"""Check typed SDK observations against the original session, owner and opaque cursor."""
import json
from pathlib import Path
import subprocess
from urllib.parse import parse_qsl, urlsplit

from tools.serve_responses import environment_file_page_profiles as pages
from tools.serve_service import package


def route(target):
    url = urlsplit(target)
    package.require(not (url.scheme or url.netloc or url.fragment) and url.path.startswith('/v1/'),
                    'Expected a local workspace route')
    return url.path, sorted(parse_qsl(url.query, keep_blank_values=True, strict_parsing=True))


def check(observation, mode, *, sdk, previous=None):
    before = mode == 'prepare'
    package.require(mode in ('prepare', 'restore') and before == (previous is None)
                    and observation['mode'] == mode and observation['sdk'] == sdk,
                    'Wrong workspace recovery phase or SDK')
    rows = observation['rows']
    traces = [r['trace'] for r in rows]
    count = 2 if before else pages.CALLS - 2
    package.require(len(rows) == count and all(isinstance(t, str) and t for t in traces)
                    and len(set(traces)) == count, 'Invalid workspace request count or traces')
    iterator = iter(rows)

    def replay(method, path, body=None, *, client='alpha', expected=200):
        row = next(iterator)
        package.require((row['method'], route(row['path']), row['client'], row['status'])
                        == (method, route(path), client, expected) and package.same_json(row['body'], body),
                        'Workspace SDK method, route, body, owner or status differs')
        return row['response']

    if before:
        saved = pages.open_workspace(replay)
    else:
        saved = previous['saved']
        package.require(set(traces).isdisjoint(previous['traces']), 'Reused pre-restart request trace')
        pages.finish_workspace(replay, saved)
    package.require(package.same_json(saved, observation['saved']), 'Original workspace identity differs')
    return dict(saved=saved, traces=traces)


def run_actor(directory, port, keys, mode, *, interpreter, sdk, previous=None):
    package.require(mode in ('prepare', 'restore') and (mode == 'prepare') == (previous is None),
                    'Missing or unexpected pre-restart workspace')
    output = directory/(mode+'-actor.json')
    package.require(not output.exists(), 'Workspace actor output already exists')
    config = dict(mode=mode, base=f'http://127.0.0.1:{port}/v1', alpha=keys['alpha'], beta=keys['beta'])
    if previous is None:
        config['session_body'] = pages.session_body()
    else:
        config['saved'] = previous['saved']
    actor = Path(__file__).with_name('environment_page_recovery_sdk.py')
    proc = subprocess.run([interpreter, '-I', '-B', actor], input=json.dumps(config).encode(),
                          capture_output=True, timeout=100)
    if proc.returncode:
        error = proc.stderr
        for key in (keys['alpha'], keys['beta']):
            error = error.replace(key.encode(), b'[redacted]')
        (directory/(mode+'-actor.stderr')).write_bytes(error)
        raise RuntimeError('Workspace SDK failed during '+mode)
    observation = json.loads(proc.stdout)
    package.save(output, observation)
    return check(observation, mode, sdk=sdk, previous=previous)
