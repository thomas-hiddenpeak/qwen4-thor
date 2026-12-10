"""Replay native TLS observations for a deadline and real SIGTERM on each program."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import tarfile


RAW = ('deadline.sse', 'stopping.sse', 'owner.json', 'peer.json', 'healthy.json',
       'session-public.json')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def verify_role(role, row, files, adapter=None):
    def raw(name):
        return files[f'{role}/{name}']

    require(set(row['files']) == set(RAW), 'unexpected capture list')
    for name, sha in row['files'].items():
        require(digest(raw(name)) == sha, f'changed HTTP evidence {role}/{name}')
    frames = 0
    threads = []
    for scenario, message in (
        ('deadline', 'The response timed out. Check the thread before retrying.'),
        ('stopping', 'The service is stopping. Check the thread before retrying.'),
    ):
        capture = row[scenario]
        body = raw(scenario + '.sse')
        lines = body.replace(b'\r\n', b'\n').split(b'\n\n')
        require(lines.pop() == b'', 'unframed final browser event')
        events = []
        for line in lines:
            if not line.startswith(b'data: '):
                require(line.startswith(b':'), 'unexpected SSE field')
                continue
            payload = line[len(b'data: '):]
            if adapter:
                adapter.validate_json(payload, strict=True)
            events.append(json.loads(payload))
        require(capture['status'] == 200 and capture['chunked'] and capture['complete']
                and capture['transport'] is None and 'text/event-stream' in capture['media'],
                'incomplete native HTTP response')
        require(capture['events'] == len(events) and events and events[0]['type'] == 'thread.created'
                and events[0]['thread']['id'] == capture['thread'], 'different thread')
        require(any(e['type'] == 'stream_options' for e in events), 'missing admission')
        errors = [event for event in events if event['type'] == 'error']
        require(errors == [{'type': 'error', 'code': 'custom', 'message': message,
                            'allow_retry': False}] and events[-1] == errors[0],
                'missing or retryable browser terminal')
        require(capture['raw_sha256'] == digest(body), 'different original stream')
        threads.append(capture['thread'])
        frames += len(events)
    require(len(set(threads)) == 2, 'repeated thread')
    require(row['stopping']['signal_at'] > 0 and
            row['stopping']['interrupted_job'] == row['stop_job']['id']
            and 'response.in_progress' in row['stop_job']['events'],
            'SIGTERM did not interrupt the observed running job')
    require(row['deadline']['signal_at'] is None, 'deadline was caused by a signal')
    one, two = row['deadline_job'], row['stop_job']
    require(one['id'] != two['id'] and one['status'] == two['status'] == 'cancelled',
            'durable job settlement differs')
    require('response.in_progress' in one['events'], 'no active deadline job')
    owner, peer = (json.loads(raw(name)) for name in ('owner.json', 'peer.json'))
    require(owner['object'] == 'response' and owner['id'] == one['id']
            and owner['status'] == 'cancelled', 'owner received a different result')
    require(peer['error']['code'] == 'object_not_found', 'foreign job was readable')
    chat = json.loads(raw('healthy.json'))
    answer = chat['choices'][0]
    require(answer['message']['content'].strip() == str(row['physical_revision']) and
            answer['finish_reason'] == 'stop' and chat['usage']['completion_tokens'] > 0,
            'same-process follow-up did not return the physical project revision')
    session = json.loads(raw('session-public.json'))
    require(session['sdk'] == '7.47.0' and 'credential' not in session and 'client_secret' not in session
            and [r['status'] for r in session['requests']] == [201, 200], 'invalid SDK grant receipt')
    path = '/responses/' + one['id']
    expected = [('POST', '/v1/agents', 201), ('POST', '/v1/chatkit/sessions', 200),
                ('POST', '/v1/chatkit', 200), ('GET', path, 200), ('GET', path, 404),
                ('POST', '/chat/completions', 200), ('POST', '/v1/chatkit', 200)]
    actual = [(r['method'], r['path'], r['status']) for r in row['requests']]
    require(actual == expected and row['capabilities_http'] == 1
            and row['public_requests'] == len(expected) + 1, 'different public HTTP trace')
    require(row['model_starts'] == 1 and row['generations'] == 3 and row['model_generation'] == 1
            and row['ports_free'] and row['exit'] == 0 and row['monitor_reaped'] and row['protected_files'] > 0
            and row['strict_samples'] > 0, 'process identity, scope or cleanup differs')
    return frames


def controls(role, original, files):
    checks = []

    def rejects(label, row, observations):
        try:
            verify_role(role, row, observations)
        except ValueError:
            checks.append(label)
            return
        raise ValueError(f'Accepted altered evidence for {role}: {label}')

    altered = copy.deepcopy(original)
    bodies = dict(files)
    path = f'{role}/deadline.sse'
    require(bodies[path].count(b'"allow_retry":false') == 1, 'ambiguous retry decision')
    bodies[path] = bodies[path].replace(b'"allow_retry":false', b'"allow_retry":true')
    new_hash = digest(bodies[path])
    altered['files']['deadline.sse'] = altered['deadline']['raw_sha256'] = new_hash
    rejects('retryable terminal after durable admission', altered, bodies)
    changes = [
        ('different signalled job', ('stopping', 'interrupted_job'), 'resp_wrong'),
        ('stop left a running job', ('stop_job', 'status'), 'in_progress'),
        ('truncated deadline', ('deadline', 'complete'), False),
        ('unverified model generation', ('model_generation',), 2),
        ('wrong publication answer', ('physical_revision',), original['physical_revision'] + 1),
    ]
    for label, keys, value in changes:
        altered = copy.deepcopy(original)
        container = altered
        for key in keys[:-1]:
            container = container[key]
        container[keys[-1]] = value
        rejects(label, altered, files)
    return checks


def load_files(directory, report):
    require(report['archive']['name'] == 'device-http.tar.gz', 'unexpected archive name')
    archive = directory / report['archive']['name']
    require(digest(archive.read_bytes()) == report['archive']['sha256'], 'changed archive')
    members = {}
    with tarfile.open(archive, 'r:gz') as tar:
        for item in tar:
            require(item.isfile() and item.name not in members and item.size <= 2 ** 20, 'unexpected archive member')
            members[item.name] = tar.extractfile(item).read()
    expected = {f'{role}/{name}' for role in ('primary', 'fallback') for name in RAW}
    require(set(members) == expected and report['archive']['files'] == len(members),
            'captured member list differs')
    return members


def replay(directory, adapter=None):
    report = json.loads((directory / 'device.json').read_bytes())
    files = load_files(directory, report)
    roles = report['cases']
    require(set(roles) == {'primary', 'fallback'} and roles['primary']['binary'] != roles['fallback']['binary']
            and roles['primary']['source'] != roles['fallback']['source'], 'independent programs required')
    require(report['status'] == 'PASS' and report['request_deadline_ms'] == 5000, 'different fault scenario')
    count = 0
    for role, row in roles.items():
        count += verify_role(role, row, files, adapter)
        require(controls(role, row, files) == report['negative_controls_per_role'], 'different negative controls')
    require(report['browser_events'] == count and report['public_requests'] == 16
            and report['model_starts'] == 2 and report['model_requests'] == 6, 'aggregate differs')
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--official', action='store_true', help='also require chatkit.types.ThreadStreamEvent')
    args = parser.parse_args()
    typed = None
    directory = Path(__file__).resolve().parent
    if args.official:
        import chatkit.types
        import pydantic
        reference = json.loads((directory / 'device.json').read_bytes())['reference']
        require(digest(Path(chatkit.types.__file__).read_bytes()) == reference['types_sha256']
                and pydantic.__version__ == reference['pydantic'], 'reference versions differ')
        typed = pydantic.TypeAdapter(chatkit.types.ThreadStreamEvent)
    total = replay(directory, typed)
    print(f'Verified both native services, four interrupted turns, and {total} browser events.')
