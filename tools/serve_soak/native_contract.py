"""Pure bounded contracts for the native service soak, without deployment I/O."""
from bisect import bisect_right
from collections import deque
import copy
import hashlib
import json
import re

from tools.examples import chat_client

DOCUMENT = 'docs/SERVE_MEMORY_STOP_2026-11-03.md'
PROFILES = {
    'short': dict(seconds=60, cycles=3, interval=20, wall_seconds=600),
    # Respect the delivered alpha RPM/TPM policy. This is sustained business,
    # not a saturation benchmark or permission to raise production quotas.
    'day': dict(seconds=86400, cycles=1440, interval=60, wall_seconds=87900),
}
GROWTH = dict(rss=64*1024**2, anon=128*1024**2, fds=2, threads=2)
WARMUP = 16
LABELS = ('json', 'sse', 'schema', 'tool', 'answer')


def require(value, reason):
    if not value:
        raise ValueError(reason)


def audio_cycles(profile):
    # Load both backends before measuring the steady resource envelope.
    return [1, 3] if profile == 'short' else [1, *range(60, 1441, 60)]


def business_count(plan, cycles):
    pairs = sum(n <= cycles for n in plan.get('audio_cycles', ()))
    return cycles * len(LABELS) + pairs * 2


def configuration(profile, *, audio=False):
    require(type(profile) is str and profile in PROFILES, 'unknown soak profile')
    config = dict(PROFILES[profile])
    if audio:
        config['audio_cycles'] = audio_cycles(profile)
    return dict(profile=profile, **config, growth=dict(GROWTH), warmup=WARMUP,
        limits=dict(starts=1, chats=business_count(config, config['cycles'])+1, probes=0,
                    controls=5000 if profile == 'short' else 500000,
                    seconds=config['wall_seconds']))


def validate_plan(plan):
    audio = plan.get('version') in (2, 3)
    prefix = 'native_soak_audio_' if audio else 'native_soak_'
    require(type(plan.get('version')) is int and plan['version'] in (1, 2, 3)
            and ('audio_roundtrip' in plan) == audio and ('audio_cycles' in plan) == audio
            and plan.get('scenario') == prefix + plan.get('profile', ''),
            'invalid native soak plan')
    if audio:
        ref = plan['audio_roundtrip']
        require(isinstance(ref, dict) and ('styles' in ref) == (plan['version'] == 3)
                and (plan['version'] != 3 or
                     (type(ref['styles']) is list and len(ref['styles']) == 2)),
                'incorrect audio references for this soak plan')
    expected = configuration(plan['profile'], audio=audio)
    require(all(same_record(plan.get(k), v) for k, v in expected.items()),
            'frozen soak contract changed')
    require(plan.get('automatic_request_replay') is False and
            plan.get('day_run_owner') == 'user', 'soak execution owner differs')
    workload = plan.get('requests')
    require(isinstance(workload, dict) and isinstance(workload.get('json'), dict),
            'missing native Chat workload')
    model = workload['json'].get('model')
    require(isinstance(model, str) and model.strip() and
            same_record(workload, requests(model)), 'native Chat workload changed')
    return expected


def same_record(actual, expected):
    # Local driver records have fixed JSON types, including false versus 0.
    return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False)


def requests(model):
    common = dict(model=model, temperature=0, enable_thinking=False,
                  max_completion_tokens=64, stream=False)
    plain = dict(common, messages=[dict(role='user',
        content='Compute 17+25. Reply only with the decimal integer.')])
    schema = dict(common, messages=[dict(role='user',
        content='Compute 17+25 as JSON.')], response_format=dict(
        type='json_schema', json_schema=dict(name='arithmetic', strict=True,
            schema=dict(type='object', properties=dict(answer=dict(
                type='integer', const=42)), required=['answer'],
                additionalProperties=False))))
    tool = dict(common, max_completion_tokens=128,
        messages=[dict(role='user', content='Use project_document to read '+
            DOCUMENT+'. Then report only the first 12 hexadecimal digits '
            'of its actual SHA256.')], tools=[dict(type='function', function=dict(
            name='project_document', strict=True,
            description='Read an actual project document and return its SHA256.',
            parameters=dict(type='object', properties=dict(path=dict(
                type='string', const=DOCUMENT)), required=['path'],
                additionalProperties=False)))], tool_choice='required',
        parallel_tool_calls=False)
    return dict(json=plain, sse=dict(copy.deepcopy(plain), stream=True,
        stream_options=dict(include_usage=True)), schema=schema, tool=tool)


def answer_request(tool_request, message, content):
    digest = hashlib.sha256(content).hexdigest()
    request, reply = continuation(tool_request, message, digest)
    return request, reply, digest


def continuation(tool_request, message, digest):
    require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest),
            'invalid project digest')
    calls = message.get('tool_calls')
    require(type(calls) is list and len(calls) == 1 and
            isinstance(calls[0], dict) and
            calls[0].get('type') == 'function' and
            isinstance(calls[0].get('id'), str) and calls[0]['id'] and
            isinstance(calls[0].get('function'), dict) and
            calls[0]['function'].get('name') == 'project_document' and
            isinstance(calls[0]['function'].get('arguments'), str) and
            chat_client.load_json(calls[0]['function']['arguments']) ==
            dict(path=DOCUMENT),
            'actual project tool call differs')
    result = dict(path=DOCUMENT, sha256=digest, answer=digest[:12])
    reply = dict(role='tool', tool_call_id=calls[0]['id'],
                 content=json.dumps(result))
    request = copy.deepcopy(tool_request)
    request.update(tool_choice='none', stream=True,
                   stream_options=dict(include_usage=True))
    request['messages'] += [message, reply]
    return request, reply


def validate_request(label, recorded, expected, identifiers, tokens):
    """The driver adds only a fresh request ID and cancellation credential."""
    require(isinstance(recorded, dict), 'missing Chat request')
    body = recorded.copy()
    identifier = body.pop('request_id', None)
    token = body.pop('cancel_token', None)
    require(isinstance(identifier, str) and
            re.fullmatch('native-soak-[0-9a-f]{32}', identifier) and
            identifier not in identifiers and isinstance(token, str) and
            re.fullmatch('[0-9a-f]{64}', token) and token not in tokens,
            'invalid or reused soak request identity')
    require(same_record(body, expected), 'Chat request differs from plan: ' + label)
    identifiers.add(identifier)
    tokens.add(token)


def validate_completion(label, completion, digest=None):
    message = completion['message']
    finish = completion['finish_reason']
    if label == 'tool':
        require(finish == 'tool_calls', 'tool response did not complete')
        return
    require(finish == 'stop' and not message.get('tool_calls'),
            'unexpected completion terminal')
    text = message.get('content', '').strip()
    if label == 'schema':
        require(chat_client.load_json(text, exact_numbers=True) == dict(answer=42),
                'structured answer differs')
    else:
        require(text == (digest[:12] if label == 'answer' else '42'),
                'actual business answer differs')


def resource_envelope(rows):
    require(len(rows) > WARMUP and all(set(row) == set(GROWTH) and all(
        type(v) is int and v >= 0 for v in row.values()) for row in rows),
        'incomplete model-process resource samples')
    baseline = {k: max(r[k] for r in rows[:WARMUP]) for k in GROWTH}
    maximum = {k: max(r[k] for r in rows[WARMUP:]) for k in GROWTH}
    require(all(maximum[k] <= baseline[k]+GROWTH[k] for k in GROWTH),
            'model-process quiescent resource growth exceeded bounds')
    return dict(samples=len(rows), baseline=baseline, maximum=maximum,
        growth=dict(GROWTH), physical_ram_peak_proved=False,
        scope='one original model process; RSS and RssAnon overlap')


def checkpoint(profile, cycles, elapsed, *, final=False, audio=False):
    config = configuration(profile, audio=audio)
    target = config['cycles'] if final else 3600//config['interval']
    seconds = config['seconds'] if final else 3600
    require((final or profile == 'day') and type(cycles) is int and
            cycles == target and type(elapsed) in (int, float) and
            seconds <= elapsed <= seconds+900,
            'soak checkpoint duration or cycle count incomplete')
    return dict(profile=profile, cycles=cycles, business_requests=business_count(config, cycles),
        actual_tool_executions=cycles, seconds=elapsed,
        day_scale_stability_proved=profile == 'day' and final)


def budget_tail(config):
    """Reconstruct the last 32 non-control reservations made by Stage."""
    tail = deque([('starts', 'native-soak-model', 1, 0),
                  ('chats', 'native-soak-self-check', 1, 0)], maxlen=32)
    ordinal = 1
    for cycle in range(1, config['cycles'] + 1):
        labels = LABELS
        if cycle in config.get('audio_cycles', ()):
            labels += ('speech', 'asr')
        for label in labels:
            ordinal += 1
            tail.append(('chats', f'cycle-{cycle:04d}-{label}', ordinal, cycle))
    return tail


def verify_timeline(config, *, lease_start, guard_seconds, run_seconds,
                    result, ready, idle, progress, soak, hour):
    """Find a possible common start for all observed cycles and checkpoints."""
    cycles, step = config['cycles'], config['interval']
    require(len(idle) == cycles and len(ready) > cycles and
            lease_start <= ready[0] and
            config['seconds'] <= progress <= soak <= result['seconds'] <=
            guard_seconds <= run_seconds <= config['wall_seconds'],
            'soak duration outside lifecycle or lease')
    # The driver saves no start timestamp. The first ready sample precedes it,
    # and the final progress write follows the last ready sample.
    earliest = max(ready[0], ready[-1] - progress)
    latest = lease_start + guard_seconds - soak
    samples = [ready[0]]
    for i, at in enumerate(idle):
        latest = min(latest, at - i*step)
        j = bisect_right(ready, at)
        require(at > samples[-1] and j < len(ready),
                'idle metrics lack a distinct following ready sample')
        samples.append(ready[j])
    if config['profile'] == 'day':
        n = 3600 // step
        # Cycle n has drained before the checkpoint; cycle n+1 has not.
        earliest = max(earliest, samples[n] - hour)
        latest = min(latest, idle[n] - hour)

    budget = result['budget']
    expected = budget_tail(config)
    require(budget.get('event_tail_only') is True and
            len(budget['events']) == len(expected) and
            budget['counts']['controls'] >= len(ready) + cycles,
            'incomplete native reservation history')
    previous = lease_start
    for row, (kind, label, ordinal, cycle) in zip(budget['events'], expected):
        ns = row.get('monotonic_ns')
        require(type(ns) is int and same_record(row, dict(kind=kind, label=label,
                ordinal=ordinal, monotonic_ns=ns)), 'native reservation differs')
        at = ns / 1e9
        require(previous <= at and (samples[cycle-1] <= at <= idle[cycle-1]
                if cycle else at <= ready[0]), 'reservation outside its cycle')
        if cycle:
            latest = min(latest, at - (cycle-1)*step)
        previous = at
    require(earliest <= latest, 'inconsistent cycle or checkpoint times')
