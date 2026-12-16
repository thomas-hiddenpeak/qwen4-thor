"""Check original native/validator comparisons without a model or SDK install."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-responses-read-memory-20261216'
HISTORY = HERE.parent / 'serve-preflight-20261103/cpu/template-diff/cases.json'
OBS = json.loads(gzip.decompress((HERE / 'results.json.gz').read_bytes()))
CASES = runpy.run_path(str(HERE / 'cases.py'))


def check_builds():
    identity = json.loads((PREVIOUS / 'native.json').read_bytes())
    source = json.loads(gzip.decompress((PREVIOUS / 'sources.json.gz').read_bytes()))
    assert len(source) == identity['sources'] == 1152
    for name, item in OBS['builds'].items():
        src = ROOT / 'tools/serve_protocol/contract_probe.cpp' if name == 'probe' else HERE / (name + '.cpp')
        assert item['test_sources'] == {src.name: sha256(src.read_bytes()).hexdigest()}
        assert item['previous'] == identity['prior']
        assert item['linked']['libq4t_server.a'] == identity['server']
        assert item['changed'] == {k: v[1] for k, v in identity['changed'].items()}
    for name, (old, new) in OBS['inputs'].items():
        assert new != old and sha256((ROOT / name).read_bytes()).hexdigest() == new
    for suite, count in [('history_association', 17), ('stored_history', 8), ('request_fields_contract', 8)]:
        key = 'test_' + suite
        assert OBS['exits'][key] == 0
        log = OBS['logs'][key + '.log']
        assert f'Ran {count} tests in ' in log and log.strip().endswith('OK')
    assert OBS['exits']['--check'] == 0


def compare():
    native, matrix = OBS['native'], OBS['observed']
    base = [key for key, _, _ in CASES['cases']()]
    parts = [key for key, _ in CASES['pieces']()]
    extra = [(key, mode) for key, mode, _ in CASES['extras']()]
    rows = lambda k: native[k].splitlines()
    main = dict(zip(base, [json.loads(r)['accepted'] for r in rows('native.json.gz')], strict=True))
    files = dict(zip(parts, map(json.loads, rows('parts-native.json.gz')), strict=True))
    other = {}
    for scope in ['response', 'probe']:
        names = [k for k, kind in extra if (kind == 'response') == (scope == 'response')]
        raw = rows('extra-' + scope + '.gz')
        values = [r == 'accepted' for r in raw] if scope == 'response' else [json.loads(r)['accepted'] for r in raw]
        other.update(dict(zip(names, values, strict=True)))
    for suffix, expected, count, passed, misses in [
            ('', main, 128, 44, 28), ('-parts', files, 21, 4, 3), ('-extra', other, 72, 26, 22)]:
        assert len(expected) == count and sum(expected.values()) == passed
        for side in ('before', 'after'):
            observed = matrix[side + suffix]
            assert expected.keys() == observed.keys()
            drift = []
            for key, accept in expected.items():
                check = observed[key]
                assert check['native'] is accept
                if suffix:
                    votes = check['hits']
                    assert len(votes) == (2 if suffix == '-extra' else 4 if key.startswith('after.') else 8)
                else:
                    votes = [v for name, v in check.items() if name != 'native']
                    assert len(votes) == (3 if key.startswith(('chat.', 'completion.')) else 2)
                assert all(type(v) is bool for v in votes)
                if not all(v is accept for v in votes):
                    assert not accept and all(votes)
                    drift.append(key)
            assert len(drift) == (misses if side == 'before' else 0)
    assert main['chat.text.lf'] and main['chat.arbitrary-argument.lf']
    assert files['filename.utf8'] and not files['filename.lf']
    assert other['response.model-utf8'] and not other['response.model-long-utf8']


def history():
    previous, current = (OBS['reused'][key] for key in ['prev', 'current'])
    old, new = [json.loads(d['result.json']) for d in [previous, current]]
    assert old['probe_sha256'] == new['probe_sha256'] == OBS['builds']['probe']['sha256']
    assert not old['passed'] and old['cases'] == 41
    assert [r['id'] for r in old['failures']] == ['reused-shape-tool-name']
    assert new['passed'] and new['cases'] == 12 and new['accepted'] == 9 and new['rejected'] == 3
    assert not new['failures']
    prior = [row for row in json.loads(HISTORY.read_bytes()) if 'reject_param' in row]
    targets = json.loads(current['cases.json'])
    out = list(map(json.loads, OBS['rendered'].splitlines()))
    prefix = ('<|im_start|>system\n# Response encoding\n\nWrite the answer in the requested text, JSON, '
              'or tool format. Ordinary answers have no surrounding tags. If your answer is a refusal, '
              'enclose its reason between <q4t_refusal> and </q4t_refusal>.')
    end = '<|im_end|>\n'
    instruction = '只回复数字。'
    user = '<|im_start|>user\n只回复数字710003。' + end
    suffix = '<|im_start|>assistant\n<think>\n'
    errors = {'developer-media': 'messages[0].content[0].image_url',
              'unknown-instruction-part': 'messages[0].content[0].unknown', 'unknown-role': 'messages[0].role'}
    for old_row, sample, rendered in zip(prior, targets, out, strict=True):
        name = old_row['id']
        assert sample['id'] == 'reused-shape-' + name
        assert json.loads(sample['fixture']['raw']) == old_row['request']
        assert sample['expected'] == sample['shape_expected'] == (name not in errors)
        if name in errors:
            assert rendered['error']['param'] == errors[name]
            continue
        expected = prefix + end
        if name.startswith(('repeated-', 'mixed-')):
            expected = prefix + '\n\n' + instruction + end + '<|im_start|>system\n' + instruction + end + user
        elif name.startswith('late-'):
            expected += user + '<|im_start|>system\n' + instruction + end
        elif name == 'tool-name':
            expected += user + '<|im_start|>user\n<tool_response>\nname="lookup"\nx\n</tool_response>' + end
        else:
            participant = {'user-name': 'alice', 'empty-name': ''}[name]
            expected += f'<|im_start|>user name="{participant}"\n只回复数字710003。' + end
        assert rendered['prompt'] == expected + suffix


if __name__ == '__main__':
    check_builds()
    compare()
    history()
    print('221 native comparisons matched, 53 previous discrepancies, 12 historical templates, 33 unit tests.')
