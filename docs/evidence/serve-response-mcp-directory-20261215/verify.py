"""Check real wire provenance, both issued readers and every SDK verdict and cursor."""
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parent / 'serve-reader-provider-release-20261215'
VERSIONS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}


def read(path):
    return json.loads(path.read_bytes())


def main():
    source = runpy.run_path(str(HERE / 'replay.py'))['cases']()
    positives = {'approval', 'approved', 'denied', 'lost-tool-receipt', 'complete',
                 'resume', 'resume_terminal', 'recover', 'recover_pending', 'direct'}
    assert len(source) == 33 and {k for k, v in source.items() if v['valid']} == positives
    before, after = read(HERE / 'bundled.json'), read(HERE / 'current.json')
    digest = sha256(json.dumps(source).encode()).hexdigest()
    assert before['input_sha256'] == after['input_sha256'] == digest
    issued = read(RELEASE / 'issued.json')
    packages = RELEASE / 'registration/packages.json'
    assert sha256(packages.read_bytes()).hexdigest() == issued['qualification']['packages_sha256']
    assert issued['publication']['publication_revision'] == 786
    pair = read(packages)
    assert set(pair) == {'primary', 'fallback'}
    assert set(before['readers']) == set(after['readers']) == {'stream_client.py', 'stream_client.mjs'}
    receipt = read(HERE / 'change-validation.json')
    for name, old in before['readers'].items():
        path = 'tools/serve_responses/' + name
        for role, pkg in pair.items():
            assert pkg['manifest_sha256'] == issued['publication'][role]
            assert pkg['client_files'][path] == old
        assert old != after['readers'][name] == receipt['inputs'][path]
    for result in (before, after):
        assert set(result['results']) == VERSIONS
        for sdk, rows in result['results'].items():
            assert rows.keys() == source.keys()
            for label, row in source.items():
                frames = [json.loads(s[6:]) for s in row['stream'].splitlines() if s.startswith('data: {')]
                ok = result is before or label in positives
                cursor = frames[-1]['sequence_number'] if frames else None
                if result is after and frames and (not ok or row['mode'] == 'lookup'):
                    cursor = row['start'] if row['start'] is not None else 1
                assert rows[label] == [ok, cursor], (sdk, label, rows[label])
    py, node = [(HERE / f'{lang}.txt').read_text() for lang in ('python', 'node')]
    assert 'Ran 92 tests' in py and py.strip().endswith('OK') and 'test_mcp_directory_filters' in py
    assert 'MCP listing SSE failure' in node and 'ℹ pass 87\nℹ fail 0' in node and 'ℹ skipped 0' in node
    print('rev786 pair matched. Six SDKs, 10 valid and 23 invalid cases each, 179 reader tests.')


if __name__ == '__main__':
    main()
