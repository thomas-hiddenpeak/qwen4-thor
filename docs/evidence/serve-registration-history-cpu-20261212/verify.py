"""Validate the recorded pilot, or repeat it against the retained packages on Thor."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RELEASE = HERE.parent / 'serve-chat-uploads-release-20261212'


def read(path):
    return json.loads(path.read_bytes())


def verify(result, inputs):
    sample = read(RELEASE / 'registration/retention-profile.json')['sample']
    previous_reader = read(HERE.parent / 'serve-response-tool-event-readers-20261209/sealed-readers.json')
    correction = read(RELEASE / 'schema-correction.json')['programs']
    assert inputs['first']['registration'] == sample['cycle']
    assert inputs['first']['registration_sha256'] == sample['archive_sha256']
    assert inputs['first']['manifest_sha256'] == result['first_manifest'] == sample['bundle_calls'][0]['manifest']
    assert inputs['second']['manifest_sha256'] == result['second_manifest'] == previous_reader['roles']['primary']['parent']
    assert result['first_manifest'] != result['second_manifest']
    assert inputs['other_program']['sha256'] == result['other_program'] == correction['fallback']['binary']
    assert result['program'] != result['other_program']
    assert set(result['capacity_files']) == {'primary', 'light'}
    assert len(set(result['capacity_files'].values())) == 2
    separate, shared = (result[k] for k in ('per_package_scope', 'shared_read_only_scope'))
    for mode in (separate, shared):
        assert len(mode['packages']) == 2
        assert all(r['capacity'] == 2 and r['program_binding'] == 1 and r['seconds'] > 0 for r in mode['packages'])
    a, b = separate['packages']
    c, d = shared['packages']
    assert a['history'] == b['history'] == c['history'] > 0 and d['history'] == 0
    assert separate['controls'] == shared['controls'] == {
        'program': 'qualified profiles do not belong to this engine/assets/capacity',
        'capacity': 'qualified profiles do not belong to this engine/assets/capacity',
        'same_path_changed_bytes': 'profile receipt does not match retained observations',
        'rebound_failed_environment': 'profile differs from the qualified delivery handoff'}
    assert result['scratch_removed'] and result['model_starts'] == result['live_state_writes'] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, help='Repeat the pilot using the retained input directories and existing scratch directory')
    args = parser.parse_args()
    inputs = read(HERE / 'inputs.json')
    verify(read(HERE / 'result.json'), inputs)
    if args.work is not None:
        with tempfile.TemporaryDirectory(dir=args.work) as work:
            output = Path(work) / 'result.json'
            command = [sys.executable, '-IB', str(HERE / 'measure.py')]
            for key in ('first', 'second'):
                command.extend(('--' + key, inputs[key]['package'],
                                '--' + key + '-sha256', inputs[key]['manifest_sha256']))
            subprocess.run([*command, '--other-program', inputs['other_program']['path'],
                            '--work', work, '--output', str(output)], cwd=ROOT, check=True, timeout=300)
            verify(read(output), inputs)
    print('Verified identical capacity inputs, separate program and capacity checks, and four matching negative outcomes.')


if __name__ == '__main__':
    main()
