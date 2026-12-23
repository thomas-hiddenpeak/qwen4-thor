"""Offline verification of the English METEOR migration and Thor exchange."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify():
    parity = read('parity.json')
    assert parity['lower']['inputs'] == 3336192
    assert parity['stems']['words'] == 153225 and parity['stems']['inputs'] == 177288
    assert parity['grade']['rows'] == 11832
    for name in ('grade', 'stems', 'lower'):
        part = parity[name]
        assert part['old'] == part['native'] and len(part['old']) == 64
        assert part.get('mismatches', 0) == 0

    checks = read('checks.json')
    assert checks['source'] == 'f2d2870bc3143479ddaa8fda36825c1d8c7d4f69'
    assert checks['tools'] == 'eaadcfcaefd69d7865601cc7be98024394408cd6'
    assert checks['lexicon'] == digest((ROOT.parents[2] / 'third_party/wordnet/meteor-3.0.zlib').read_bytes())
    assert checks['no_build_python'] and 'libicuuc' in checks['strict']
    assert checks['registered'] == dict(revision=796, desired='STOPPED', unchanged=True,
        binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    assert checks['reservation'] == dict(status='PASS', allocated=1606, consumed=1606, freed=1606)
    assert checks['final_quota'] == dict(charged_bytes=0, live_bytes=0, pending_bytes=0, unknown_bytes=0)
    assert checks['host'][-1] == '13 tests, 13 passed, 0 failed, 0 skipped'
    assert len(set(checks['host'][:-1])) == 13
    assert all(s.startswith('[PASS] ') for s in checks['host'][:-1])
    first = read('initial.json')
    case = 'hosted_python_worker_reads_skill_and_writes_scoped_result'
    assert '[FAIL] ' + case in first['cpu'] and '[PASS] ' + case in checks['host']
    assert first['lease']['status'] == 'COMMAND_FAILED'
    assert first['run']['exit'] == 0 and first['run']['ports_closed']
    assert not first['run']['passed'] and len(first['run']['calls']) == 1
    forbidden = first['run']['calls'][0]
    assert forbidden['status'] == 403 and forbidden['path'] == '/readyz'
    assert digest(first['body'].encode()) == forbidden['sha256']
    assert json.loads(first['body'])['error']['code'] == 'client_route_forbidden'
    run = read('business.json')
    process = read('worker.json')
    previous = read('pre-review.json')
    assert first['run']['engine'] == previous['business']['engine'] != run['engine']
    assert previous['business']['passed'] and previous['business']['ports_closed']
    assert previous['business']['scores'] == run['scores'][:4]
    assert previous['lease']['status'] == 'COMPLETED'
    assert run['engine'] == process['binary']
    cases = read('literal.json')
    assert len(cases) == 8
    assert [c['request']['input'] for c in cases if c['first'] != c['original']] == [
        'a*ding', 'a*ded', 'gadd*ding']
    for c in cases:
        assert c['original'] == c['final'] and c['final']['score'] == 0.5
        assert c['original']['work'] == c['first']['work']
    rows = process['cases']
    assert [row['name'] for row in rows] == ['lexical', 'over', 'wrong_type', 'extra', 'negative', 'duplicate']
    assert [row['status'] for row in rows] == [0, 0, 3, 3, 3, 3]
    assert all(r['observations'] > 0 and not r['python_seen'] for r in rows)
    assert rows[0]['result'] == dict(over_budget=False, score=0.9375, work=285)
    assert rows[1]['result'] == dict(over_budget=True, score=None, work=0)
    lease = read('lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    for observation, count in [(lease, 39), (previous['lease'], 38), (first['lease'], 36)]:
        assert observation['lease_inherited_by_child'] and not observation['performance_acceptance']
        monitor = observation['nvml_session']
        assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['worker_returncode'] == 0
        assert monitor['queries'] == monitor['completed_queries'] == count
    assert run['passed'] and run['exit'] == 0 and run['ports_closed']
    assert run['loads'] == first['run']['loads'] == 1
    wire = read('synthetic.json')
    assert [v['tag'] for v in run['calls']] == list(wire)
    bodies = {}
    for call in run['calls']:
        key = call['tag']
        data = wire[key]['body']
        assert digest(data.encode()) == call['sha256']
        assert call['status'] == dict(create=201, submit=201, foreign=404).get(key, 200)
        assert call['peer'] == (key in ('chat', 'foreign'))
        bodies[key] = json.loads(data)
    assert bodies['ready']['ready']
    assert bodies['foreign']['error']['code'] == 'object_not_found'
    criteria = wire['create']['request']['testing_criteria']
    assert [c['input'] for c in criteria[-2:]] == ['a*ding {{sample.output_text}}', 'a*ded {{sample.output_text}}']
    assert len(criteria) == 6 and all(x['evaluation_metric'] == 'meteor' for x in criteria)
    final = bodies['read-2']
    assert final['status'] == 'completed' and final['id'] == bodies['submit']['id']
    assert final['result_counts'] == dict(total=1, errored=0, passed=0, failed=1)
    assert final['per_model_usage'][0]['invocation_count'] == run['usage'] == 1
    base = '/v1/evals/' + bodies['create']['id'] + '/runs/' + final['id']
    assert {c['path'] for c in run['calls'] if c['tag'] in ('foreign', 'read-2')} == {base}
    assert next(c['path'] for c in run['calls'] if c['tag'] == 'outputs') == base + '/output_items'
    row, = bodies['outputs']['data']
    assert row['run_id'] == final['id'] and row['eval_id'] == final['eval_id'] == bodies['create']['id']
    assert row['sample']['output'][0]['content'].strip() == run['answer'] == '157'
    assert [x['score'] for x in row['results']] == run['scores'] == [
        0.9814814814814815, 0.9814814814814815, 0, 0.8518518518518519, 0.9375, 0.9375]
    assert [x['passed'] for x in row['results']] == run['decisions'] == [True, True, False, False, True, True]
    assert bodies['chat']['choices'][0]['message']['content'].strip() == run['chat'] == '42'
    print('PASS native METEOR reference, worker boundaries, 13 host tests and Thor Evals / Chat')


def replay(tools, driver):
    """Recreate the exact sample stream with the independent reference."""
    import random
    import struct
    import subprocess
    import platform

    if platform.python_version_tuple()[:2] != ('3', '12'):
        raise SystemExit('Replay requires the original Python 3.12 runtime')
    scripts = Path(tools).resolve() / 'tools'
    assert digest((scripts / 'meteor_ref.py').read_bytes()) == (
        '6bc7a1a04915b9202bebfe2c83768473add69a2da276dd10d991c424d4398fef')
    assert digest((scripts / 'meteor_porter.py').read_bytes()) == read('checks.json')['stemmer_reference']
    sys.path.insert(0, str(scripts))
    import meteor_ref

    def pipe(args, lines):
        return subprocess.run([Path(driver).resolve(), *args], input=lines,
                              stdout=subprocess.PIPE, timeout=120, check=True).stdout

    expected = read('parity.json')
    lexicon = meteor_ref.load_table(ROOT.parents[2] / 'third_party/wordnet/meteor-3.0.zlib')
    lower = hashlib.sha256()
    for i in range(0x110000):
        if 0xd800 <= i <= 0xdfff:
            continue
        c = chr(i)
        lower.update((c.lower()+'\0'+('AΣ'+c+'A').lower()+'\0'+('!'+c+'Σ.').lower()+'\0').encode())
    assert lower.hexdigest() == digest(pipe(['lower'], b'')) == expected['lower']['old']
    rng = random.Random(829312)
    words = [lexicon.word(i).decode() for i in range(lexicon.count)]
    extra = [
        'sky', 'skies', 'dying', 'tie', 'howe', 'inning', 'lying',
        'ties', 'testing', 'possibly', 'car', 'cars', 'auto', 'test',
        'automobile', 'CATS', 'today', 'move', 'lying', 'flies', 'fly',
        'news', 'dry', 'cat', '猫', '一', 'er', 'canning',
        'men', '中文', 'ski', 'doing', 'y'*254+'ed', 'İ', 'ΣΣ',
        'Α\u0301Σ', 'Straße', 'a'*200+'ed', 'a'*34+'by', '03', '4.0', 'blue',
        'project', 'paths', 'orange', 'plan', 'design', 'big', 'running',
        'runs', 'yES', 'men', 'ovens', 'man', 'worked', 'worked',
        'the', 'tables', 'apple', 'pupil', 'student', 'one', 'two',
    ]
    suffix = (
        'sses ies ss s ied eed ed ing y ational tional enci anci izer bli alli entli '
        'eli ousli ization ation ator alism iveness fulness ousness aliti iviti biliti '
        'fulli logi icate ative alize iciti ical ful ness al ance ence er ic able ible '
        'ant ement ment ent ion ou ism ate iti ous ive ize e ll '
    ).split()
    tail = [''.join(rng.choices('ayybbueio中文Σİg', k=rng.randrange(0, 22)))
            + rng.choice(suffix) for _ in range(24000)]
    samples = words + extra + tail
    stems = pipe(['stem'], ('\n'.join(samples)+'\n').encode()).decode().split('\n')[:-1]
    stemmer = meteor_ref.PorterStemmer()
    assert stems == [stemmer.stem(w.lower()) for w in samples]
    assert digest('\n'.join(stems).encode()) == expected['stems']['old']

    rows = []

    def add(a, b, budget=8*1024*1024):
        rows.append(dict(input=a, reference=b, meteor_work_budget=budget))

    for a, b in [
            ('blue car', 'blue auto'), ('project plan 231', 'project design 231'),
            ('project paths 231', 'project path 231'), ('green river', 'blue auto'),
            ('a b c a', 'c b a a'), ('A A A', 'A A'), ('A', ''), ('', ''),
            ('İ'*128, 'i'), ('İ'*129, 'i'), ('€'*257, '€'), ('a '*65536, ''),
            ('a '*65537, ''), ('b '*3000, 'b '*3000), ('a'*256, 'a'*256),
            ('ΜΈΣΟΣ', 'μέσος')]:
        add(a, b)
        add(a, b, 1)
    gaps = [' ', '    ', '\n', '\t', '\x1c', '\u3000', '\u00a0']
    for _ in range(10000):
        a, b = (rng.choices(extra, k=rng.randrange(1, 18)) for _ in range(2))
        b += rng.choices(a, k=rng.randrange(0, 17))
        rng.shuffle(b)
        add(rng.choice(gaps).join(a), rng.choice(gaps).join(b),
            rng.choice([100, 1024, 1 << 23, 1 << 23]))
    for _ in range(1800):
        word = rng.choice(words)
        synonyms = sorted(lexicon.synonyms(word))
        add(word, words[rng.choice(synonyms)] if synonyms else word+'s')
    data = b''.join((json.dumps(row, ensure_ascii=False)+'\n').encode() for row in rows)
    assert digest(data) == expected['grade']['requests']
    grades = hashlib.sha256()
    for row, line in zip(rows, pipe([], data).decode().splitlines(), strict=True):
        ref = meteor_ref.evaluate(row, lexicon)
        flag, cost, score = line.split()
        native = struct.pack('<BQd', int(flag), int(cost), float(score))
        assert native == struct.pack('<BQd', ref['over_budget'], ref['work'], ref['score'] or 0.)
        grades.update(native)
    assert grades.hexdigest() == expected['grade']['old']
    for case in read('literal.json'):
        row = case['request']
        assert meteor_ref.evaluate(row, lexicon) == case['original']
        flag, cost, score = pipe([], (json.dumps(row)+'\n').encode()).split()
        assert dict(over_budget=bool(int(flag)), work=int(cost), score=float(score)) == case['final']
    print('PASS independent replay of lowercase contexts, stems and grades')


if __name__ == '__main__':
    verify()
    if sys.argv[1:]:
        if len(sys.argv) != 4 or sys.argv[1] != '--replay':
            raise SystemExit('Expected --replay TOOLS_CHECKOUT DRIVER')
        replay(*sys.argv[2:])
