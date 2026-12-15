"""Recheck Thor preflight, retained Chat bodies, wire bytes and counterexamples."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_soak import native_report as report, native_contract as contract


def replay(records):
    plan = dict(requests=contract.requests('qwen3.8-flash-next'),
                sources={contract.DOCUMENT: report.sha(ROOT / contract.DOCUMENT)})
    rejected = 0
    work = ROOT / 'build'
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        directory = Path(scratch)
        identifiers, tokens = set(), set()
        for index, record in enumerate(records):
            prefix = f'cycle-{index+1:04d}'

            def node(stem):
                return directory / (prefix + '-' + stem + '.json')

            for n, label in enumerate(contract.LABELS):
                item = record[label]
                raw = item['wire'].encode()
                assert hashlib.sha256(raw).hexdigest() == item['sha256']
                (directory / (prefix + '-' + label + '-wire.bin')).write_bytes(raw)
                assert 'cancel_token' not in item['request']
                synthetic = f'{index*5+n+1:064x}'
                node(label + '-request').write_text(json.dumps(
                    dict(item['request'], cancel_token=synthetic)))
            node('tool-executed').write_text(json.dumps(record['execution']))
            result = report.chat_cycle(directory, plan, prefix, identifiers, tokens)
            assert tuple(result) == contract.LABELS

            def negative(stem, mutate, reason='differs from plan'):
                nonlocal rejected
                path = node(stem)
                original = path.read_bytes()
                obj = json.loads(original)
                mutate(obj)
                path.write_text(json.dumps(obj))
                try:
                    report.chat_cycle(directory, plan, prefix, set(), set())
                except ValueError as exc:
                    assert reason in str(exc), str(exc)
                    rejected += 1
                else:
                    raise AssertionError('accepted ' + stem)
                finally:
                    path.write_bytes(original)

            negative('json-request', lambda v: v.update(temperature=False))
            negative('sse-request', lambda v: v.update(stream=False))
            negative('schema-request', lambda v: v.pop('response_format'))
            negative('tool-request', lambda v: v.update(tool_choice='auto'))
            negative('tool-request', lambda v: v.update(max_completion_tokens=256))
            negative('answer-request', lambda v: v['messages'].pop(0))
            negative('answer-request', lambda v: v['messages'][-1].update(content='{}'))
            negative('answer-request', lambda v: v['messages'][-1].update(tool_call_id='wrong'))
            negative('tool-executed', lambda v: v.update(executions=True), 'tool execution differs')
            token = report.read(node('json-request'))['cancel_token']
            negative('sse-request', lambda v: v.update(cancel_token=token), 'reused soak')
        assert len(identifiers) == len(tokens) == 75
    assert rejected == 150


def verify():
    host = report.read(HERE / 'thor.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model'] and host['free'] >= 12 << 30
    first = report.read(HERE / 'preflight.json')
    entry = report.read(HERE / 'preflight-clean.json')
    assert {k for k in entry if first[k] != entry[k]} == {
        'source', 'changed_sources', 'check_only_copy'}
    assert first['changed_sources'].keys() == entry['changed_sources'].keys()
    assert [k for k, v in entry['changed_sources'].items()
            if first['changed_sources'][k] != v] == ['tools/serve_soak/test_native_soak.py']
    assert entry['source_count'] == 769 and entry['protected_checked'] == 4
    assert entry['original_handoff_unchanged'] and entry['mode'] == 'check' and entry['exit_code'] == 0
    previous = HERE.parent / 'serve-runtime-safety-release-20261215' / 'registration' / 'operator-readback.json'
    assert entry['result'] == report.read(previous)['result']
    assert entry['result']['model_actions'] == 0 and entry['result']['source_verified']
    assert len(entry['changed_sources']) == 6
    for name, sha in entry['changed_sources'].items():
        assert report.sha(ROOT / name) == sha
    audit = report.read(HERE / 'audit.json')
    assert set(audit['negative_plans']) == {
        'no_schema', 'no_stream', 'tool_optional', 'no_requests', 'bool_as_number'}
    for item in audit['negative_plans'].values():
        assert item['old_validate_plan'] == 'accepted' and item['check'] == 1
        assert 'Chat workload' in item['error']
    assert len(audit['short']) == len({x['plan_sha256'] for x in audit['short']}) == 5
    for item in audit['short']:
        assert item['chat_requests'] == 15 and item['cycles'] == 3 and item['new_model_actions'] == 0
    initial, retry = [(HERE / f'targeted-0{n}.log').read_text() for n in (1, 2)]
    assert initial.count(' ... ok\n') == 41 and initial.count(' ... ERROR\n') == 1
    assert 'FileNotFoundError:' in initial and 'final-resources.json' in initial
    assert retry.split(' ... ok')[0] + ' ... ERROR' in initial and retry.endswith('OK\n')
    clean = gzip.decompress((HERE / 'clean-original.log.gz').read_bytes()).decode()
    assert clean.count('FileNotFoundError:') == 13 and 'FAILED (errors=13)' in clean
    current = (HERE / 'clean-current.log').read_text()
    assert current.count(' ... ok\n') == 27 and current.endswith('OK\n')
    records = json.loads(gzip.decompress((HERE / 'records.json.gz').read_bytes()))
    assert len(records) == 15
    replay(records)
    print('Thor read-only check, 42 unit cases, 5 altered plans, 75 Chat wires and 150 negative cases verified.')


if __name__ == '__main__':
    verify()
