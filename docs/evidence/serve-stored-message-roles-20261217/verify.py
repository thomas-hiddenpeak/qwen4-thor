"""Check page decisions, precise error paths, test counts and native fixture identity."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ROOT, WIRE, pages


def verify():
    trace = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
    proof = json.loads((WIRE.parent / 'change-validation.json').read_bytes())
    assert sha256(WIRE.read_bytes()).hexdigest() == proof['artifacts'][str(WIRE.relative_to(ROOT))]
    assert trace['base'] == (HERE / 'base.txt').read_text().strip() == '0151453fd0a2f4c54f4f45de077fc40ae0169b22'
    contract = ROOT / 'tools/serve_protocol/check_contract.py'
    assert trace['original'] != trace['revised'] == sha256(contract.read_bytes()).hexdigest()
    expected = {}
    fields = {'missing': 'content', 'empty-parts': 'content_parts', 'name': 'name',
              'voice': 'audio', 'refusal': 'refusal', 'refusal-null': 'refusal'}
    for label, _, _, valid in pages():
        if valid:
            expected[label] = True
        else:
            role, kind = label.split('-', 1)
            expected[label] = ['data', int(role == 'assistant'), fields[kind]]
    assert len(expected) == 31 and sum(v is True for v in expected.values()) == 11
    versions = {'python-' + v for v in ('2.8.1', '2.33.0', '3.42.1', '3.55.1')}
    for stage, checks in [('before', dict.fromkeys(expected, True)), ('after', expected)]:
        assert trace[stage].keys() == versions
        for sdk, run in trace[stage].items():
            assert 'python-' + run['version'] == sdk and run['gets'] == len(expected)
            assert run['decisions'] == checks
    counts = {'stored_history': 16, 'candidate_inputs': 10, 'chat_audio': 9, 'contract': 17,
              'file_inputs': 4, 'generation_schema': 34, 'history_association': 22}
    assert sum(counts.values()) == 112
    for name, count in counts.items():
        log = trace['units']['test_' + name + '.py']
        assert log.count(' ... ok\n') == count and f'Ran {count} tests in ' in log
        assert log.rstrip().endswith('OK')
    assert trace['wire']['stored_chat_messages'] == 5
    print('112 contract tests. Four SDKs retained 44 valid pages and rejected 80 previously accepted pages.')


if __name__ == '__main__':
    verify()
