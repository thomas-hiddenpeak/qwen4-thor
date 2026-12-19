"""Recheck failed Response intervals with the prior SDK transports."""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-interrupted-call-20261219'
BASE = runpy.run_path(str(HERE.parent / 'serve-responses-progress-20261219/verify.py'))
TEXT = HERE.parent / 'serve-responses-core-20261108/cpu-output-01/responses/text.wire'


def without_scores(value):
    # This historical reply predates the current per-token byte projection.
    # No score selector is requested. Score checks have separate unit fixtures.
    if isinstance(value, list):
        return [without_scores(v) for v in value]
    if isinstance(value, dict):
        return {k: [] if k == 'logprobs' else without_scores(v) for k, v in value.items()}
    return value


def fixtures():
    events = [without_scores(json.loads(frame.split('data: ')[1]))
              for frame in TEXT.read_text().strip().split('\n\n')]
    assert [e['sequence_number'] for e in events] == list(range(16))
    assert [events[i]['type'] for i in (4, 7, 14)] == [
        'response.reasoning_text.delta', 'response.output_text.delta', 'response.output_item.done']
    source = events[-1]['response']
    cases = {}

    def failed(cut):
        reply = deepcopy(source)
        reply.update(status='failed', error=dict(code='server_error', message='fixture'), completed_at=None)
        reply['output'] = reply['output'][:0 if cut < 3 else 1 if cut < 6 else 2]
        for item, done in zip(reply['output'], (11, 14)):
            if cut <= done:
                item['status'] = 'incomplete'
        return reply

    def add(name, prefix, resource, *, after=None, lookup=False, conflict=False, body=None):
        frames = list(prefix)
        if not lookup:
            frames.append(dict(type='response.failed', response=resource))
        start = 0 if after is None else after + 1
        cases[name] = dict(rid=resource['id'], body={'stream': True} if body is None else body,
                           wire=BASE['wire'](frames[start:], start), after=after, conflict=conflict,
                           saved=json.dumps(resource) if lookup else None, final=len(frames)-1,
                           previous=after if after is not None else 1)

    add('minimal', events[:2], failed(2))
    opened = failed(3)
    opened['output'][0]['content'] = []
    add('only-open', events[:3], opened)
    for cut in (5, 8, 12, 15):
        result = failed(cut)
        add('valid-' + str(cut), events[:cut], result)
        wrong = deepcopy(result)
        wrong['output'][0]['content'][0]['text'] = 'changed'
        add('reasoning-' + str(cut), events[:cut], wrong, conflict=True)

    for label, lookup, after in [('stream', False, None), ('lookup', True, None),
                                 ('numeric', False, 6), ('suffix-get', True, 6)]:
        add(label, events[:8], failed(8), lookup=lookup, after=after)
        for change in ('drop', 'position', 'id', 'agent', 'text', 'role'):
            bad = failed(8)
            message = bad['output'][1]
            if change == 'drop':
                bad['output'].pop()
            elif change == 'position':
                bad['output'].reverse()
            elif change == 'agent':
                message['agent'] = dict(agent_name='worker')
            elif change == 'text':
                message['content'][0]['text'] = 'changed'
            else:
                message[change] = 'other'
            add(label + '-' + change, events[:8], bad, lookup=lookup, after=after, conflict=True)

    child = failed(15)
    child['output'][1]['agent'] = dict(agent_name='root/reader')
    completed = deepcopy(events[:15])
    for event in completed:
        if event.get('output_index') == 1:
            event['agent'] = dict(agent_name='root/reader')
            if 'item' in event:
                event['item']['agent'] = dict(event['agent'])
    add('completed-child', completed, child)
    add('reassigned-child', completed, failed(15), conflict=True)

    refusal = deepcopy(events[:8])
    refusal[6]['part'] = dict(type='refusal', refusal='')
    refusal[7].update(type='response.refusal.delta', delta='拒绝')
    refusal[7].pop('logprobs')
    for ok in (True, False):
        result = failed(8)
        result['output'][1]['content'] = [dict(type='refusal', refusal='拒绝继续' if ok else '改写')]
        add('refusal-' + str(ok), refusal, result, conflict=not ok)
        result = failed(5)
        reason = result['output'][0]
        reason['summary'] = [dict(type='summary_text', text='开始摘要' if ok else '改写')]
        delta = dict(type='response.reasoning_summary_text.delta', output_index=0,
                     item_id=reason['id'], summary_index=0, delta='摘要')
        add('summary-' + str(ok), events[:4] + [delta], result, after=3, conflict=not ok)
        result = failed(8)
        item = result['output'][1]
        ref = dict(type='url_citation', title='项目', url='https://q4t.invalid/a', start_index=0, end_index=1)
        item['content'][0]['annotations'] = [ref if ok else dict(ref, title='替换')]
        notice = dict(type='response.output_text.annotation.added', item_id=item['id'], output_index=1,
                      content_index=0, annotation_index=0, annotation=ref)
        add('citation-' + str(ok), events[:8] + [notice], result, after=7, conflict=not ok, body={})
        for lookup in (False, True):
            speaker = deepcopy(result)
            speaker['output'][1]['content'][0]['annotations'] = [ref]
            speaker['output'][1]['agent'] = dict(agent_name='root/reader' if ok else 'root/other')
            seen = dict(notice, agent=dict(agent_name='root/reader'))
            add(f'speaker-{ok}-{lookup}', events[:8] + [seen], speaker,
                after=7, lookup=lookup, conflict=not ok, body={})
    return cases


def collect(sdk, directory):
    data = json.dumps(fixtures())
    result = {}
    for version, stage in (('old', PRIOR), ('new', HERE)):
        root = directory / version
        proof = json.loads((stage / 'readback.json').read_bytes())
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest
                   for p, digest in proof['files'].items())
        result[version] = {}
        for tag in BASE['TAGS']:
            cmd = ([sdk[tag], '-IB', PRIOR / 'read.py', root] if tag.startswith('python-')
                   else ['node', PRIOR / 'read.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, text=True, input=data, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(f'{tag} {version}: {run.stderr}')
            row = json.loads(run.stdout)
            assert row.pop('tag') == tag
            result[version][tag] = row
    return result


def verify(result):
    old, new = [json.loads((d / 'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert old['final_archive_sha256'] == new['previous_archive_sha256']
    assert old['files'].keys() == new['files'].keys()
    changed = {p for p, digest in new['files'].items() if digest != old['files'][p]}
    assert changed == set(new['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    cases = fixtures()
    assert set(result) == {'old', 'new'}
    for version, clients in result.items():
        assert set(clients) == set(BASE['TAGS'])
        for tag, modes in clients.items():
            assert set(modes) == ({'sync', 'asynchronous'} if tag.startswith('python-') else {'node'})
            for mode, rows in modes.items():
                assert rows.keys() == cases.keys()
                for name, case in cases.items():
                    reject = version == 'new' and case['conflict']
                    end = not reject and not case['saved']
                    expected = dict(reads=[True, False] if case['saved'] else [True], calls=[],
                                    state='rejected' if reject else 'failed', terminal=end,
                                    sequence=case['final' if end else 'previous'])
                    assert rows[name] == expected, (version, tag, mode, name, rows[name], expected)
    print(f"{len(cases)*10} pairs, {sum(c['conflict'] for c in cases.values())*10} corrected")


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.sdk:
        observations = collect(json.loads(args.sdk.read_bytes()), args.directory)
        args.output.write_text(json.dumps(observations, separators=(',', ':')) + '\n')
    else:
        observations = json.loads(gzip.decompress((HERE / 'observation.json.gz').read_bytes()))
    verify(observations)
