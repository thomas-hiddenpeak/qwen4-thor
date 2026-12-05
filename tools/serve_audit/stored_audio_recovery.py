"""Verify recorded native Chat recovery and add its observations to the SDK matrix."""
import argparse
import base64
from collections import Counter
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import wave


CLIENTS = frozenset(('python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                     'python-3.55.1', 'node-6.34.0', 'node-7.47.0'))
STORED = '/chat/completions/{completion_id}'
CHAT = '/chat/completions'
CAMPAIGN = 'stored-audio-gateway-rollback'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(directory):
    record = json.loads((directory / 'observations.json').read_bytes())
    archive = (directory / 'wire.json.gz').read_bytes()
    require(digest(archive) == record['wire_gzip_sha256'], 'wire archive digest')
    bodies = json.loads(gzip.decompress(archive))
    require(all(digest(value.encode()) == key for key, value in bodies.items()),
            'wire member digest')
    return record, bodies


def verify(record, bodies):
    route = '/v1/chat/completions'
    device = record['device']
    before, after = device['primary'], device['fallback']
    require(device['lease_status'] == 'COMPLETED' and device['model_starts'] == 2
            and device['fault_role'] == 'gateway' and device['signal'] == 'SIGABRT'
            and device['normal_stop'] and device['ports_released']
            and device['registered_fallback_consumed'] and device['nvml_samples'] > 0
            and device['strict_actor_set_reaped'] and device['production_files_unchanged'] > 0
            and record['production_registration_changed_by_test'] is False,
            'unverified managed recovery')
    require(before['engine'] != after['engine'] and before['manifest'] != after['manifest']
            and after['generation'] == before['generation'] + 1
            and before['guardian_pid'] == after['guardian_pid']
            and before['model_pid'] != after['model_pid']
            and 0 < before['model_start_ticks'] < after['model_start_ticks'],
            'unverified version change')
    traces, used = set(), set()

    def exchange(row, method, path, status, *, query_recorded=True):
        require((row['method'], row['path'], row['status']) == (method, path, status),
                'request route or status differs')
        if query_recorded:
            require(row['query'] == '', 'unexpected SDK query string')
        trace = row['id']
        require(re.fullmatch(r'req-[0-9a-f]{32}', trace) and trace not in traces,
                'missing or repeated request identity')
        traces.add(trace)
        for key in ('body', 'wire'):
            require(row[key] in bodies, 'missing captured HTTP bytes')
            used.add(row[key])
        return bodies[row['body']], bodies[row['wire']]

    writer = record['writer']
    require(writer['sdk'] == 'python-3.55.1' and writer['generation'] == before['generation']
            and len(writer['requests']) == 2, 'unbound primary writer')
    request, data = exchange(writer['requests'][0], 'POST', route, 200, query_recorded=False)
    submitted, created = json.loads(request), json.loads(data)
    require(submitted.get('store') is True and submitted['modalities'] == ['audio']
            and created['object'] == 'chat.completion' and len(created['choices']) == 1,
            'stored audio request or completion differs')
    identifier = created['id']
    audio = created['choices'][0]['message']['audio']
    wav_data = base64.b64decode(audio['data'], validate=True)
    with wave.open(io.BytesIO(wav_data), 'rb') as wav:
        require(wav.getnchannels() == 1 and wav.getframerate() == 24000 and
                wav.getnframes() > 512, 'recorded WAV format differs')
    pre_req, preview = exchange(writer['requests'][1], 'POST', '/v1/chat/preflight', 200,
                                query_recorded=False)
    previous, follow = json.loads(pre_req)['request']['messages']
    require(previous['audio'] == {'id': audio['id']} and
            previous['content'] == [{'type': 'refusal', 'refusal': audio['transcript']}],
            'writer preview differs from original audio')
    checked = json.loads(preview)
    require(checked['prompt'].count(audio['transcript']) == 1, 'writer prompt repeats audio')
    tokens = checked['prompt_tokens']
    require(type(tokens) is int and tokens > 0, 'writer token count missing')
    readers = record['readers']
    require(set(readers) == CLIENTS, 'official client set differs')
    for sdk, actor in readers.items():
        require(actor['sdk'] == sdk and actor['generation'] == after['generation']
                and actor['engine'] == after['engine'] and actor['error'] == 'NotFoundError'
                and actor['wav_sha256'] == digest(wav_data) and actor['wav_bytes'] == len(wav_data)
                and actor.get('strict', False) == sdk.startswith('python'),
                'reader identity, typed error or audio differs')
        ordinary = sdk == 'python-3.55.1'
        require(len(actor['requests']) == 3 + ordinary, 'SDK request count differs')
        got, denied, continued = actor['requests'][:3]
        require([r['client'] for r in (got, denied, continued)] == ['alpha','beta','alpha'],
                'SDK customer assignment differs')
        item = route + '/' + identifier
        request, reply = exchange(got, 'GET', item, 200)
        stored = json.loads(reply)
        require(not request and stored['id'] == identifier and
                stored['choices'] == created['choices'], 'retrieved Chat or original audio differs')
        request, reply = exchange(denied, 'GET', item, 404)
        foreign = json.loads(reply)
        require(not request and 'choices' not in foreign and audio['id'] not in reply
                and audio['data'] not in reply and foreign['error']['code'] == 'object_not_found',
                'foreign read was not isolated')
        request, reply = exchange(continued, 'POST', route, 200)
        call = json.loads(request)
        require(call['messages'] == [{'role': 'assistant', 'audio': {'id': audio['id']}}, follow]
                and call.get('stream') is True and call['stream_options']['include_usage'] is True,
                'continuation did not use the recovered audio ID alone')
        events = [line[6:] for line in reply.splitlines() if line.startswith('data: ')]
        require(events and events[-1] == '[DONE]' and events.count('[DONE]') == 1,
                'SSE terminal differs')
        chunks = [json.loads(line) for line in events[:-1]]
        parts = [c['delta']['content'] for event in chunks for c in event['choices']
                 if c['delta'].get('content')]
        finish = [c['finish_reason'] for event in chunks for c in event['choices']
                  if c.get('finish_reason')]
        usage = [event['usage']['prompt_tokens'] for event in chunks if event.get('usage')]
        require(''.join(parts) == audio['transcript'] and len(parts) == actor['chunks'] > 1
                and finish == [actor['finish']] == ['stop'] and
                usage == [actor['prompt_tokens']] == [tokens], 'SDK or native stream differs')
        if ordinary:
            control = actor['requests'][3]
            require(control['client'] == 'alpha', 'ordinary client differs')
            req, answer = exchange(control, 'POST', route, 200)
            require('17 + 25' in json.loads(req)['messages'][0]['content'] and
                    json.loads(answer)['choices'][0]['message']['content'].strip() == '42',
                    'independent Chat differs')
    require(len(traces) == device['sdk_requests'] == 21 and used == set(bodies),
            'unattributed exchange or body')
    return dict(readers=len(readers), sdk_requests=len(traces), owner_gets=6, private_404s=6,
                streams=6, wav_bytes=len(wav_data), wav_sha256=digest(wav_data), prompt_tokens=tokens)


def matrix(baseline, record, bodies):
    verify(record, bodies)
    require(digest(baseline) == record['baseline_sha256'], 'baseline matrix digest differs')
    rows = csv.DictReader(io.StringIO(baseline.decode()))
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=rows.fieldnames, lineterminator='\n')
    writer.writeheader()
    changes = set()
    for row in rows:
        key = row['sdk'], row['method'], row['path']
        if key[0] in CLIENTS and key[1:] in (('GET', STORED), ('POST', CHAT)):
            require(key not in changes, 'duplicate method and SDK')
            changes.add(key)
            requests = record['readers'][row['sdk']]['requests']
            statuses = Counter(r['status'] for r in requests if r['method'] == row['method'])
            observations = [f'{CAMPAIGN}/{code}={count}' for code, count in sorted(statuses.items())]
            row['post_recovery_http'] = ' '.join(row['post_recovery_http'].split() + observations)
            if row['method'] == 'POST':
                row['post_recovery_stream'] = ' '.join(row['post_recovery_stream'].split() + [CAMPAIGN])
        writer.writerow(row)
    require(len(changes) == 2 * len(CLIENTS), 'missing SDK matrix cell')
    return output.getvalue()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    evidence, wire = load(args.directory)
    if args.baseline:
        print(matrix(args.baseline.read_bytes(), evidence, wire), end='')
    else:
        print(json.dumps(verify(evidence, wire)))
