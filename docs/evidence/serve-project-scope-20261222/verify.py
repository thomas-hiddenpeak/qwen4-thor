"""Check every original, interrupted and resumed lookup without SDKs or sockets."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
NODE = ('6.34.0', '7.47.0')
READ = ['answer-events', 'answer-history', 'claim', 'intent', 'result']
PINNED = sorted(READ + ['answer-id', 'answer-tip'])
FINAL = sorted(PINNED + ['final'])
BOTH = ['call', 'answer']


def expected(i, actor, route, fault, fixed):
    revision = 794 if route == 'beta' else 792
    peer = 'async' if actor == 'node' else 'node'

    def phase(sends=BOTH, reads=1, files=FINAL, result=revision, mode=actor):
        return dict(sends=sends, reads=reads, files=files, result=result, actor=mode,
                    version=NODE[i % 2] if mode == 'node' else PY[i])

    if fault == 'call':
        first = phase(['call'], int(not fixed), ['intent'] if fixed else READ, 'stopped')
        resume = phase(['call-lookup', 'answer'], mode=peer)
    elif fault in ('answer', 'end'):
        early = fault == 'answer'
        first = phase(files=READ if early else PINNED, result='stopped') if fixed else phase()
        resume = phase(['answer-lookup' if early else 'get'], 0, mode=peer)
    else:
        first = phase()
        resume = phase([], 0, mode=peer)
    steps = [first]
    if fault == 'cache':
        steps.append(phase([], 0, result='stopped' if fixed else revision))
    if fixed:
        steps.extend([resume, phase([], 0)])
    return steps


def verify(stage):
    fixed = stage == 'after'
    groups = json.loads(gzip.decompress((HERE / (stage + '.json.gz')).read_bytes()))
    assert groups.keys() == {'python-' + v for v in PY}
    count = stopped = 0
    for i, version in enumerate(PY):
        runs = groups['python-' + version]
        actors = ['sync', 'async'] + (['node'] if i < 2 else [])
        assert len(runs) == len(actors) * 10
        for actor in actors:
            for route in ('ordinary', 'beta'):
                for fault in ('call', 'answer', 'end', 'cache', 'clean'):
                    case = '/'.join((actor, route, fault))
                    steps = runs[case]
                    want = expected(i, actor, route, fault, fixed)
                    assert json.dumps(steps, sort_keys=True) == json.dumps(want, sort_keys=True), (version, case)
                    assert sum(s['reads'] for s in steps) == 1
                    stopped += sum(s['result'] == 'stopped' for s in steps)
                    count += 1
    assert (count, stopped) == (100, 80 if fixed else 20)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    for name in ('before', 'after'):
        verify(name)
    before, first, final = (HERE / 'notice.txt').read_text().strip().split('\n\n')
    assert before.count('ResponsePending: Stored response is queued') == 6
    assert before.count('# fail 2') == 2
    assert first.count('AssertionError: ResponsePending') == 2 and first.count('# pass 2') == 2
    assert final.count(' ... ok') == 2 and '\nOK\n' in final
    assert final.count('# pass 2') == 2 and final.count('# fail 0') == 2
    print('100 pairs, 80 scope stops before handoff, 100 cross-client resumes, one project read each')
