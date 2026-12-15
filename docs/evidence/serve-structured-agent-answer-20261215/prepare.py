"""Use isolated real writer records for replay and loopback."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == 'evidence' else HERE.parents[1]


def samples(label):
    for line in (HERE / (label+'.jsonl')).read_text().splitlines():
        row = json.loads(line)
        events = [json.loads(s[6:]) for s in row['sse'].splitlines() if s.startswith('data: ')]
        assert events[-1]['response'] == row['response']
        record = dict(response=row['response'], events=events, request=row['request'], history=[])
        yield row['name'], record, dict(writer=label)


def fixtures():
    rows, cases = {}, {}
    for label in ['fixed', 'before']:
        for name, record, _ in samples(label):
            if name not in ('typed', 'truncated') and not (
                    label == 'fixed' and name in ('root-refusal','wait','child-only')):
                continue
            events, result = record['events'], record['response']
            if label == 'before':
                name = 'legacy-'+name
                result['id'] = 'resp_' + sha256(name.encode()).hexdigest()[:32]
                for event in events:
                    if 'response' in event:
                        event['response']['id'] = result['id']
            rows[name] = record
            cases[name] = dict(original=label == 'fixed', count=len(events),
                               kinds=[i['type'] for i in result['output']],
                               id=result['id'], status=result['status'])
    assert len({case['id'] for case in cases.values()}) == len(rows) == 7
    return rows, cases


if __name__ == '__main__' and sys.argv[1] == 'check':
    sys.path.insert(0, str(ROOT/'docs/evidence/serve-response-replay-content-20261215'))
    from check import run
    for label in ('before','fixed'):
        results = run(Path(sys.argv[2 if label=='before' else 3]).resolve(), source=lambda:samples(label))
        print(label, {k:v['full'] for k,v in results.items()})
        (HERE/(label+'-replay.json')).write_text(json.dumps(results, indent=2)+'\n')
elif __name__ == '__main__':
    rows, cases = fixtures()
    folder = Path(sys.argv[1]).resolve() / 'isolated'
    folder.mkdir(mode=0o700)
    data = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows.values())
    ids = subprocess.check_output([sys.argv[2], folder/'objects'], input=data.encode(), timeout=30)
    assert ids.decode().splitlines() == [case['id'] for case in cases.values()]
    (folder/'cases.json').write_text(json.dumps(cases, indent=2) + '\n')
