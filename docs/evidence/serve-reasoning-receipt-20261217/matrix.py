"""Keep the two successful wire images untouched. Mutate consistent copies."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

d = Path(__file__).resolve().parent
clips = next(p for p in d.parents if (p / 'docs/evidence').is_dir()) / 'docs/evidence' / 'serve-matroska-selection-20261215'


def matrix():
    wire, bodies = (json.loads(gzip.decompress((clips / (name + '.json.gz')).read_bytes()))
                    for name in ('http', 'requests'))
    direct = json.loads(wire['h264_response'])
    saved = json.loads(wire['stored'])
    events = [json.loads(line[6:]) for line in wire['vp9_stream'].splitlines() if line.startswith('data: {')]
    assert [e['sequence_number'] for e in events] == list(range(20))
    assert events[-1]['response']['id'] == saved['id'] != direct['id']
    assert events[-1]['response']['output'] == saved['output']
    records = wire['vp9_stream'].split('\r\n\r\n')
    assert len(records) == 21 and not records[-1]
    rows = {}

    def add(name, mode, valid, start=None, data=None, terminal=None):
        request = bodies['h264_response' if mode == 'direct' else 'vp9_stream']
        resource = terminal or (direct if mode == 'direct' else saved)
        raw = wire['h264_response' if mode == 'direct' else 'stored']
        if terminal:
            raw = json.dumps(terminal)
        first = 0 if start is None else start + 1
        stream = ''.join(r + '\r\n\r\n' for r in records[first:-1])
        if data:
            stream = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                             for e in data[first:])
        if mode == 'lookup' and not data:
            stream = ''.join(r + '\r\n\r\n' for r in records[first:2])
        rows[name] = dict(request=request, id=resource['id'], mode=mode, valid=valid, start=start,
                          checkpoint=None if mode == 'direct' else
                          19 if mode == 'stream' and valid else max(1, start or 0),
                          stream=stream if mode != 'direct' else '', raw=raw,
                          text=resource['output'][0]['content'][0]['text'])

    for base, mode, resource, pos in [('direct', 'direct', direct, None), ('stored', 'lookup', saved, None),
                                      ('stream', 'stream', events[-1]['response'], None),
                                      ('resume', 'stream', events[-1]['response'], 18)]:
        add(base, mode, True, pos)
        assert rows[base]['request']['reasoning'] == {'effort': 'none'}
        assert resource['reasoning'] == dict(effort='none', context='all_turns',
                                             mode='standard', summary=None)
        assert resource['truncation'] == 'disabled'
        for label in ('automatic', 'legacy', 'null', 'effort', 'no_effort', 'no_reasoning',
                      'mode', 'context', 'summary', 'switched', 'truncation', 'no_truncation'):
            changed = deepcopy(resource)
            request = deepcopy(rows[base]['request'])
            options = request['reasoning']
            if label == 'automatic':
                options.update(context='auto', mode='standard')
                request['truncation'] = 'disabled'
            if label == 'null':
                options.update(context=None, summary=None, generate_summary=None)
                request['truncation'] = None
            if label in ('legacy', 'summary'):
                options['generate_summary'] = 'concise'
                changed['reasoning']['summary'] = 'concise' if label == 'legacy' else 'detailed'
            if label == 'switched':
                options.update(summary='auto', generate_summary='concise')
            if label == 'effort':
                changed['reasoning']['effort'] = 'high'
            if label == 'no_effort':
                del changed['reasoning']['effort']
            if label == 'no_reasoning':
                del changed['reasoning']
            if label == 'mode':
                options['mode'] = 'pro'
            if label == 'context':
                options['context'] = 'current_turn'
            if label == 'truncation':
                request['truncation'] = 'auto'
            if label == 'no_truncation':
                request['truncation'] = 'disabled'
                del changed['truncation']
            assert changed['output'] == resource['output']
            name = base + '-' + label
            valid = label in ('automatic', 'legacy', 'null')
            if mode != 'direct':
                data = deepcopy(events)
                data[-1]['response'] = changed
                if label in ('legacy', 'summary', 'mode', 'context', 'truncation'):
                    for event in data[:2]:
                        snapshot = event['response']
                        if label in ('legacy', 'summary'):
                            snapshot['reasoning']['summary'] = 'concise'
                        if label in ('mode', 'context'):
                            snapshot['reasoning'][label] = options[label]
                        if label == 'truncation':
                            snapshot[label] = 'auto'
                add(name, mode, valid, pos, data=data[:2] if mode == 'lookup' else data, terminal=changed)
            else:
                add(name, mode, valid, terminal=changed)
            rows[name]['request'] = request
            if label == 'switched' and mode != 'direct':
                rows[name]['checkpoint'] = pos
    # Both progress positions must fail before acknowledging that event.
    for i in (0, 1):
        for field in ('effort', 'truncation'):
            data = deepcopy(events)
            res = data[i]['response']
            if field == 'effort':
                res['reasoning']['effort'] = 'high'
            else:
                res.pop('truncation')
            name = field + '-progress-' + str(i)
            add(name, 'stream', False, data=data)
            rows[name]['checkpoint'] = None if i == 0 else 0
            if field == 'truncation':
                rows[name]['request'] = dict(rows[name]['request'], truncation='disabled')
    return rows


def handoffs():
    pair = clips.parent / 'serve-combined-continuity-20261217/packaged.json.gz'
    wire = json.loads(gzip.decompress(pair.read_bytes()))['wire']
    rows = {}
    for i, role in enumerate(('primary', 'fallback')):
        dispatch, answer = wire[i]['dispatch'], wire[i+1]['answer']
        first = json.loads(dispatch['body'])
        events = [json.loads(line[6:]) for line in answer['body'].splitlines() if line.startswith('data: {')]
        assert [v['sequence_number'] for v in events] == list(range(18))
        stream = events[-1]['response']
        assert stream['previous_response_id'] == first['id']
        assert first['output'][1]['name'] == 'read_release'
        for broken in (False, True):
            prefix = role + ('-invalid' if broken else '-original')
            resource = deepcopy(first)
            data = deepcopy(events)
            if broken:
                resource['reasoning']['effort'] = 'high'
                data[-1]['response']['reasoning']['effort'] = 'high'
            raw = json.dumps(resource) if broken else dispatch['body']
            rows[prefix+'-child'] = dict(request=dispatch['request'], id=first['id'], mode='direct',
                valid=not broken, start=None, checkpoint=None, raw=raw, stream='', tool='read_release')
            sse = answer['body'] if not broken else ''.join(
                'event: ' + event['type'] + '\r\ndata: ' + json.dumps(event) + '\r\n\r\n' for event in data)
            rows[prefix+'-program'] = dict(request=answer['request'], id=stream['id'], mode='stream',
                valid=not broken, start=None, checkpoint=1 if broken else 17, raw='', stream=sse,
                text=stream['output'][-1]['content'][0]['text'])
    return rows


def generation_options():
    """Keep the ID and payload, switch an explicit generation setting."""
    base = {**matrix(), **handoffs()}
    result = {}
    for key in ('direct', 'stored', 'stream', 'resume',
                'primary-original-child', 'fallback-original-program'):
        for field, value in (('temperature', 0.8), ('top_p', 0.25),
                             ('max_output_tokens', 127), ('instructions', 'Different')):
            row = deepcopy(base[key])
            # For a full replay, use the actual initial snapshots and change
            # only the final resource. The extra options are made explicit.
            events = [json.loads(line[6:]) for line in row['stream'].splitlines() if line.startswith('data: {')]
            item = json.loads(row['raw']) if row['mode'] != 'stream' else events[-1]['response']
            request = row['request']
            if field == 'instructions' and item.get(field) is None:
                request[field] = 'Original'
            else:
                request[field] = item[field]
            assert request[field] != value
            if row['start'] is None:
                for event in events[:2]:
                    event['response'][field] = request[field]
            item[field] = value
            row['valid'] = False
            if row['mode'] == 'stream':
                row['checkpoint'] = row['start'] if row['start'] is not None else 1
            else:
                row['raw'] = json.dumps(item)
            if events:
                row['stream'] = ''.join('event: ' + event['type'] + '\r\ndata: ' + json.dumps(event) + '\r\n\r\n'
                                        for event in events)
            result[key + '-different-' + field] = row
    return result
