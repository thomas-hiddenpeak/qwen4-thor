"""Replay original Chat streams and native reconstructions, using in-memory transports."""
import argparse
import base64
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'tools/examples'))
import chat_client as chat
from test_chat_client import Response

EVIDENCE = HERE.parent
RECEIPT = EVIDENCE / 'serve-chat-creation-receipt-20261217'
STORAGE = EVIDENCE / 'serve-chat-storage-prefix-20261109/business-01'
TOOLS = EVIDENCE / 'serve-tool-stream-20261108/business-01'
AUDIO = EVIDENCE / 'serve-chat-audio-output-http-20261118/records.tar.gz'
REFUSAL = EVIDENCE / 'serve-refusal-managed-business-20261112/version-business-01/execution'
SDK = ('6.34.0', '7.47.0')
PYTHON = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
END = b'data: [DONE]\r\n\r\n'


def load(path):
    return json.loads(path.read_bytes())


def inputs():
    business = json.loads(gzip.decompress((RECEIPT / 'observation.json.gz').read_bytes()))['after']['business']
    wire = business['wire']
    requests = {r['name']: r for r in business['requests']}
    fixtures = {}
    for name, first, lookup in (('keyed', 'sse-0', 'sse-explicit'), ('tool', 'tool-first', 'tool-lookup')):
        start, end = requests[first], requests[lookup]
        body = json.loads(start['body'])
        assert start['stored'] == end['stored'] and start['status'] == end['status'] == 200
        assert json.loads(end['body']) == dict(body, q4t_replay_only=True)
        fixtures[name] = body, wire[first].encode(), start['stored'], wire[lookup].encode()

    # These four sources have no original keyed POST pair. Use a local test
    # key and deterministic stream settings. Do not contact the original host.
    fixtures['multi'] = (load(STORAGE / 'stream.request.json')['request'],
                         (STORAGE / 'stream.wire').read_bytes(), 'multi', None)
    fixtures['parallel'] = (load(TOOLS / 'parallel.request.json'),
                            (TOOLS / 'parallel.wire').read_bytes(), 'parallel', None)
    fixtures['refusal'] = (dict(model='qwen3.8-flash-next', messages=[dict(role='user', content='fixture')]),
                           (REFUSAL / 'native-refusal.wire').read_bytes(), 'refusal', None)
    with tarfile.open(AUDIO) as archive:
        body = json.load(archive.extractfile('chat-http-06/python.request.json'))['request']
        speech = archive.extractfile('chat-http-06/python.wire').read()
        fixtures['speech'] = body, speech, 'speech', None
    for body, _, _, historical in fixtures.values():
        if historical is None:
            body.update(store=True, stream=True, stream_options=dict(include_usage=True, include_obfuscation=False))
    return json.loads(wire['capabilities']), fixtures


def resource(name, original):
    result = chat.read_sse(io.BytesIO(original))
    if name == 'multi':
        saved = load(STORAGE / 'stream-stored.wire')
        assert saved['id'] == result.id and saved['choices'] == result.choices and saved['usage'] == result.usage
        return saved
    message = result.message
    if name == 'speech':
        assert message['audio']['transcript'] == message['content'] == '你好，会议下午三点开始。'
        assert len(base64.b64decode(message['audio']['data'], validate=True)) == 126720
    elif name == 'refusal':
        assert message['refusal'] and message['content'] is None
    elif name == 'keyed':
        assert message['content'] == '42'
    else:
        calls = message['tool_calls']
        assert len({call['id'] for call in calls}) == len(calls) == (1 if name == 'tool' else 2)
        assert all(call['function']['name'] == ('read_release_record' if name == 'tool'
                                                else 'read_project_record') for call in calls)
    choice = dict(index=0, message=message, finish_reason=result.finish_reason, logprobs=result.logprobs)
    return dict(id=result.id, object='chat.completion', created=result.created, model=result.model,
                service_tier='default', choices=[choice], usage=result.usage)


def rebuild(probe, body, saved):
    data = dict(completion=saved, options=body['stream_options'])
    raw = subprocess.check_output([probe], input=json.dumps(data).encode() + b'\n', timeout=10)
    headers, blob = json.loads(raw).split('\r\n\r\n', 1)
    assert 'text/event-stream' in headers and blob.encode().endswith(END)
    return blob


def frames(wire):
    parts = [line + b'\r\n\r\n' for line in wire.split(b'\r\n\r\n') if line]
    assert b''.join(parts) == wire and parts[-1] == END and parts.count(END) == 1
    return parts


def conflicts(name, wire):
    # Change already dispatched fields, including fields received before
    # finish. Leave the returned replay intact so the prefix check must run.
    seen = set()
    parts = frames(wire)
    for i, part in enumerate(parts[:-1]):
        evt = json.loads(part[6:])

        def change(label, target, key, value):
            old, target[key] = target[key], value
            out = b''.join(parts[:i]) + b'data: ' + json.dumps(evt).encode() + b'\r\n\r\n'
            target[key] = old
            seen.add(label)
            return label, out

        if not evt['choices']:
            evt['usage']['total_tokens'] += 1
            yield change('usage', evt['usage'], 'prompt_tokens', evt['usage']['prompt_tokens'] + 1)
            continue
        choice, = evt['choices']
        delta = choice['delta']
        if choice.get('finish_reason') and 'finish' not in seen:
            yield change('finish', choice, 'finish_reason', 'length')
        if delta.get('content') and 'content' not in seen:
            yield change('content', delta, 'content', 'different')
        if delta.get('refusal') and 'refusal' not in seen:
            yield change('refusal', delta, 'refusal', 'different')
        if name == 'multi' and choice['index'] == 1 and choice.get('logprobs') and 'score' not in seen:
            yield change('score', choice['logprobs']['content'][0], 'logprob', -1.25)
        for call in delta.get('tool_calls', []):
            if 'id' in call:
                for key in ('id', 'name', 'arguments'):
                    yield change(key + str(call['index']), call if key == 'id' else call['function'],
                                 key, 'different')
        audio = delta.get('audio', {})
        for key in audio:
            if key not in seen:
                yield change(key, audio, key, audio[key] + 1 if key == 'expires_at' else
                             'audio_other' if key == 'id' else 'AAAA' if key == 'data' else 'different')


def cases(name, original, replay):
    parts = frames(original)
    for i in range(1, len(parts) + 1):
        yield 'ok-' + str(i), b''.join(parts[:i]), replay
    if name == 'speech':
        # A UTF-8 lead byte without a following event separator is not evidence.
        yield 'ok-utf8', original[:original.index('你'.encode()) + 1], replay
    for field, captured in conflicts(name, original):
        yield 'conflict-' + field, captured, replay
    output = frames(replay)
    assert b'"usage":{' in output[-2] and b'"finish_reason":"' in output[-3]
    yield 'no-done', parts[0], b''.join(output[:-1])
    yield 'no-usage', parts[0], b''.join(output[:-2] + [END])
    yield 'no-finish', parts[0], b''.join(output[:-3] + output[-2:])
    yield 'after-done', parts[0], replay + output[0]


def python_cases(body, key, caps, original, scenarios):
    live = chat.read_sse(io.BytesIO(original))
    api = chat.ChatClient('https://q4t.invalid/v1')
    api.opener = Mock()
    outcomes = {}
    for label, received, replay in scenarios:
        api.opener.reset_mock()
        api.opener.open.return_value = Response(replay)
        try:
            result = api.recover_stored_completion(body, key=key, capabilities=caps,
                                                   completion_id=live.id, received_sse=received)
        except chat.ProtocolError as error:
            if label.startswith('ok-') or label.startswith('conflict-') and 'conflicts' not in str(error):
                raise
            outcomes[label] = 'rejected'
        else:
            assert label.startswith('ok-'), label
            for k in ('id', 'model', 'created', 'usage', 'choices', 'message', 'finish_reason', 'logprobs'):
                assert getattr(result, k, None) == getattr(live, k, None), (label, k)
            assert result.service_tier == 'default'
            outcomes[label] = 'matched'
        api.opener.open.assert_called_once()
        request = api.opener.open.call_args.args[0]
        assert request.method == 'POST' and request.full_url == 'https://q4t.invalid/v1/chat/completions'
        assert request.get_header('Idempotency-key') == key
        assert json.loads(request.data) == dict(body, q4t_replay_only=True)
    assert len(outcomes) == len(scenarios)
    return outcomes


def node_cases(version, directory, body, key, caps, original, scenarios):
    rows = [[label, base64.b64encode(prefix).decode(), reply.decode()] for label, prefix, reply in scenarios]
    fixture = dict(body=body, key=key, capabilities=caps, live=original.decode(), rows=rows)
    cmd = ['node', HERE / 'node.mjs', version, directory]
    return json.loads(subprocess.check_output(cmd, input=json.dumps(fixture).encode(), timeout=45))


def sdk_paths(path):
    if path is None:
        return None
    paths = load(path)
    required = ['node-' + v for v in SDK] + ['python-' + v for v in PYTHON]
    if not isinstance(paths, dict) or not all(isinstance(paths.get(k), str) and paths[k].strip()
                                              for k in required):
        raise ValueError('Expected all six SDK paths in the supplied environment file')
    return paths


def run(args):
    caps, fixtures = inputs()
    capture = args.probe is not None
    manifest = sdk_paths(args.environments)
    print('SDK mode:', 'archived results' if manifest is None else 'rerun six SDKs', file=sys.stderr)
    pairs = {}
    record = {} if capture else json.loads(gzip.decompress((HERE / 'results.json.gz').read_bytes()))
    counts = {'matched': 0, 'rejected': 0}
    native = load(HERE / 'replay-link.json')
    prior = EVIDENCE / 'serve-audio-refusal-citations-20261220'
    linked = load(prior / 'units-link.json')
    assert all(native[key] == linked[key] for key in ('linked', 'engine', 'manifest'))
    sources = gzip.decompress((prior / 'sources.json.gz').read_bytes())
    assert native['manifest'] == sha256(sources).hexdigest()
    source_pins = json.loads(sources)
    for name, pin in load(HERE / 'change-validation.json')['inputs'].items():
        if name.startswith(('src/', 'include/')):
            assert source_pins[name] == pin == sha256((ROOT / name).read_bytes()).hexdigest()
    assert native['inputs'] == {str((RECEIPT / 'replay.cpp').relative_to(ROOT)):
                                sha256((RECEIPT / 'replay.cpp').read_bytes()).hexdigest()}
    if capture:
        assert sha256(args.probe.read_bytes()).hexdigest() == native['binary']
    for name, (body, original, key, previous) in fixtures.items():
        saved = resource(name, original)
        if capture:
            record[name] = dict(replay=rebuild(args.probe, body, saved))
        row = record[name]
        replay = row['replay'].encode()
        if previous is not None:
            assert frames(previous) == frames(replay), name
        scenarios = list(cases(name, original, replay))
        python = python_cases(body, key, caps, original, scenarios)
        summary = dict(input_sha256=sha256(original).hexdigest(), events=len(frames(original)),
                       reconstructed=len(frames(replay)), python=python)
        pairs[name] = dict(body=body, key=key, original=original.decode(), replay=replay.decode())
        for version in SDK:
            field = 'node-' + version
            if manifest is not None:
                summary[field] = node_cases(version, manifest[field], body, key, caps, original, scenarios)
            else:
                summary[field] = row[field]
            assert summary[field] == python, name
        if capture:
            row.update(summary)
        assert row == dict(replay=replay.decode(), **summary)
        for outcome in python.values():
            counts[outcome] += 1
        print(name, len(python), summary['events'], summary['reconstructed'], file=sys.stderr)
    assert counts == {'matched': 107, 'rejected': 55}
    assert set(record) - {'sdk'} == fixtures.keys()
    expected = {name: [record[name]['events'] - 1, record[name]['reconstructed'] - 1] for name in fixtures}
    sdk = {}
    for version in PYTHON:
        if manifest is not None:
            cmd = [manifest['python-' + version], '-IB', HERE / 'python_sdk.py']
            result = json.loads(subprocess.check_output(cmd, input=json.dumps(pairs).encode(), timeout=40))
        else:
            result = record['sdk'][version]
        assert result == dict(version=version, events=expected)
        sdk[version] = result
    if capture:
        record['sdk'] = sdk
    assert record['sdk'] == sdk
    print(counts, file=sys.stderr)
    if capture:
        sys.stdout.buffer.write(gzip.compress(json.dumps(record, ensure_ascii=False).encode(), mtime=0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', type=Path, help='Capture fresh output using the local native replay probe')
    parser.add_argument('--environments', type=Path, help='Trusted local Python and Node SDK paths by version')
    args = parser.parse_args()
    if args.probe and not args.environments:
        parser.error('Capturing requires the six SDK environments')
    run(args)
