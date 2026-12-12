"""Check the six client receipts against one original Thor response and its journal."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent/'serve-program-python-20261212'
VERSIONS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}


def main():
    matrix = json.loads((HERE/'matrix.json').read_bytes())
    wire = json.loads(gzip.decompress((ORIGINAL/'execution-wire.json.gz').read_bytes()))
    assert wire['initial'] == wire['replay']
    for part in ('stored','replay'):
        assert matrix[part+'_sha256'] == hashlib.sha256(wire[part].encode()).hexdigest()
    resource = json.loads(wire['stored'])
    frames = [json.loads(line[6:]) for line in wire['replay'].splitlines() if line.startswith('data: ')]
    assert len(frames) == 36 and [e['sequence_number'] for e in frames] == list(range(36))
    assert frames[-1]['type'] == 'response.completed' and frames[-1]['response'] == resource
    child, = [v for v in resource['output'] if v['type'] == 'code_interpreter_call']
    result, = [v for v in resource['output'] if v['type'] == 'program_output']
    program, = [v for v in resource['output'] if v['type'] == 'program']
    assert child['id'].startswith('ci_p_') and not {'caller','call_id'}.intersection(child)
    assert program['call_id'] == result['call_id'] and result['result'] == child['outputs'][0]['logs'].strip()
    reused = json.loads((ORIGINAL/'sdk.json').read_bytes())
    levels = matrix['entries']
    assert set(levels) == VERSIONS and matrix['model_starts'] == 0
    for key, row in levels.items():
        sample = row['default_reader']
        assert key.endswith('-'+sample['version']) and sample['id'] == resource['id']
        assert sample['frames'] == len(frames) and sample['answer'] == result['result']
        assert sample['child'] == child['id'] and sample['container'] == child['container_id']
        kind, version = key.split('-',1)
        assert row['reused_default'] == (version == reused[kind]['version'])
        if row['reused_default']:
            assert sample == reused[kind]
        if kind == 'node':
            assert 'strict' not in row
            continue
        strict = row['strict']
        recent = version in ('3.42.1','3.55.1')
        assert sample['parsed_type'] == 'ResponseCodeInterpreterToolCall' and strict['version'] == version
        assert strict['frames'] == 36 and strict['declared_program_output'] is recent
        assert strict['missing_parent_call_rejected']
        assert strict['shipped'] == dict(resource=True,frames_accepted=36,rejected=[])
        raw = strict['official']
        gaps = [] if recent else [0,1,2,3,11,12,35]
        assert raw['resource'] is recent and raw['frames_accepted'] == 36-len(gaps)
        assert [x['sequence'] for x in raw['rejected']] == gaps
        for case in raw['rejected']:
            assert frames[case['sequence']]['type'] == case['event'] and case['error_types']
    print('Verified six default readers, four Python strict readers and their malformed parent controls.')


if __name__ == '__main__':
    main()
