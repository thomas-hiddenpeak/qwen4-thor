"""Check the immutable legacy verdicts, new SDK cases and the stage evidence boundaries."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    report = json.loads((HERE / 'result.json').read_bytes())
    graph = ROOT / 'src/server/contracts/openai_item_types_v1.json'
    raw = (ROOT / report['input_file']).read_bytes()
    fixture = json.loads(raw)
    assert report['old_graph'] != fixture['graph_sha256'] == sha(graph.read_bytes()) == report['graph_regenerated']
    assert fixture['sdk_version'] == '7.47.0' and fixture['compiler_version'] == '5.9.3'
    assert fixture['http_source'] == report['official_openapi']
    assert fixture['concrete_checks'] == report['independent_compiler_assignments'] == 3275
    values = {v['name']: v for v in fixture['vectors']}
    shell = set(report['new_examples'])
    legacy = {name: item for name, item in values.items() if name not in shell}
    legacy_bytes = json.dumps(legacy, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    assert sha(legacy_bytes) == report['old_row_digest'] and len(legacy) == 665
    assert set(item['shape'] for name, item in values.items() if name in shell) == {'shell_auto', 'shell_reference'}
    assert len(shell) == 14 and len(values) == len(fixture['vectors']) == 679
    assert sum(item['accepted'] for item in values.values()) == 98
    assert sum(values[name]['accepted'] for name in shell) == 4
    assert sum(item.get('http_accepted') is True and not item['accepted'] for item in values.values()) == 3
    assert sum(item['union_accepted'] and not item['accepted'] for item in values.values()) == 13
    assert 'Item vectors: 679 matched, 0 differed, 3 HTTP-only' in report['native_contract']
    assert report['previous_host'] == {'passed': 4219, 'total': 4220}
    owned = gzip.decompress((HERE / 'qualified-inputs.json.gz').read_bytes())
    boundary = report['unchanged_inputs']
    assert sha(owned) == boundary['source_list_sha256'] and len(set(json.loads(owned))) == boundary['source_count']
    for name in ('tools/serve_responses/item_shape_vectors.mjs', 'tests/server_responses_item_shape_test.cpp',
                 'tools/ci/check_change.py', 'tools/ci/responses_item_contract.py', report['input_file']):
        assert name not in json.loads(owned)
    assert all(p['protocol_inputs'] == 1139 and p['service_sources'] == 170 and p['client_sources'] == 13
               and p['helper_sources'] == 86 for p in boundary['packages'].values())
    assert boundary['operator'] == {'day': 757, 'cold': 752}
    print('Verified all 665 retained compiler results and 14 additional shell environment cases.')


if __name__ == '__main__':
    main()
