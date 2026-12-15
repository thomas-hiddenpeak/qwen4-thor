"""Verify the six SDK outcomes, replay positions and native recording identities."""
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
HISTORY = HERE.parent / 'serve-response-mcp-policy-20261215'
SDKS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}


def read(name):
    return json.loads((HERE / name).read_bytes())


def expected(row, fixed):
    valid = not fixed or row['valid']
    if row['mode'] == 'direct':
        return [valid, None]
    frames = [json.loads(l[6:]) for l in row['stream'].splitlines() if l.startswith('data: {')]
    if valid and row['mode'] == 'stream':
        return [True, frames[-1]['sequence_number']]
    cursor = row['start']
    for event in frames:
        kind = event.get('item', {}).get('type')
        if (kind in ('message', 'file_search_call', 'web_search_call', 'program')
                or (fixed and (kind == 'reasoning' or event['type'].startswith(
                    ('response.reasoning_', 'response.content_part.', 'response.output_text.'))))):
            break
        cursor = event['sequence_number']
    return [valid, cursor]


def main():
    hashes = read('change-validation.json')['inputs']
    readers = {f: hashes['tools/serve_responses/' + f] for f in ('stream_client.mjs', 'stream_client.py')}
    previous = read(HISTORY / 'current.json')
    pins = dict(current=readers, before=previous['readers'], bundled=read(HISTORY / 'bundled.json')['readers'])
    assert read('policy.json') == dict(previous, readers=readers)
    for suite, positive, negative in [('replay', 15, 34), ('citations', 15, 42), ('resources', 7, 17)]:
        driver = runpy.run_path(str(HERE / (suite + '.py')))
        rows = driver['cases']()
        assert len(rows) == positive + negative and sum(c['valid'] for c in rows.values()) == positive
        digest = sha256(json.dumps(rows).encode()).hexdigest()
        reports = read(suite + '.json')
        assert reports.keys() == pins.keys()
        for phase, report in reports.items():
            assert report['readers'] == pins[phase] and report['input_sha256'] == digest
            assert report['results'].keys() == SDKS
            for name, row in rows.items():
                wanted = expected(row, phase == 'current')
                for sdk, results in report['results'].items():
                    assert results.keys() == rows.keys()
                    assert results[name] == wanted, (phase, sdk, name, wanted, results[name])
    recording = runpy.run_path(str(HERE / 'replay.py'))
    _, _, events = recording['load'](recording['TRACES']['tool'].with_name('incomplete'))
    assert len(events) == 9 and events[-1]['type'] == 'response.incomplete'
    assert events[-1]['response']['incomplete_details']['reason'] == 'max_output_tokens'
    assert read('diagnostics.json') == dict(status='incomplete', reason='max_output_tokens', frames=9,
                                             python=8, python_async=8, node=8)
    py, node = [(HERE / f).read_text() for f in ('python.txt', 'node.txt')]
    assert 'Ran 97 tests' in py and py.strip().endswith('OK')
    assert 'ℹ pass 92\nℹ fail 0' in node and 'ℹ skipped 0' in node
    for key in ['reasoning summary', 'multiple annotations', 'reasoning projection']:
        assert key.replace(' ', '_') in py and key in node
    print('6 SDKs each retained 37 controls and rejected 93 variants. 189 reader tests and incomplete SSE passed.')


if __name__ == '__main__':
    main()
