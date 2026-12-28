"""Verify the public record, both SDK traces and the retained client identities."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = 'docs/evidence/native-device-20261228/issued.json'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def check_cases():
    observed = read(HERE / 'observed.json')
    source = ROOT / SOURCE
    lines = source.read_text().splitlines()
    citation = f'[{SOURCE}:L4-L7]'
    expected = dict(path=SOURCE, citation=citation, sha256=digest(source), start_line=4,
                    end_line=7, truncated=False,
                    text='\n'.join(f'{i}: {lines[i - 1]}' for i in range(4, 8)))
    assert read(source)['publication']['desired'] == 'STOPPED'
    assert read(source)['publication']['publication_revision'] == 798
    prefix = 'http://127.0.0.1:1/v1/'
    attempts = [prefix + 'capabilities'] + [prefix + 'chat/completions'] * 2
    assert len(observed['cases']) == 6
    for version in ['6.34.0', '7.47.0']:
        for stream, mode in [(False, 'normal'), (True, 'normal'), (True, 'followup-cut')]:
            case, = (c for c in observed['cases'] if c['sdk'] == version
                     and c['stream'] is stream and c['mode'] == mode)
            assert case['source'] == expected and case['requests'] == attempts
            assert case['starts'] == case['results'] == 1 and case['retry'] is False
            first, second = case['bytes_captured']
            assert all(type(n) is int and 0 < n <= 8 * 1024 * 1024 for n in (first, second))
            if mode == 'normal':
                assert case['state'] == 'COMPLETED'
                assert case['answer'] == '资料已读取 ' + citation
                if stream:
                    full_size = second
            else:
                assert case['state'] == 'REQUEST_OUTCOME_UNKNOWN'
                assert case['answer'] is None and second < full_size
    return observed['tools']


def check_delivery(commit, checkout):
    proof = read(HERE / 'delivery.json')
    assert proof['tools'] == commit == '06b20eca9ed826381940ba6a60586ec62da07a20'
    assert proof['engine_base'] == '1376674513d5ca0f551d30a4dc91206e5d3e9f9a'
    assert proof['removed_sha256'] == 'a7cdb2ccb4e2b66fa8082842af1194005a789723d983d2493961d9c99251ac2f'
    assert not (ROOT / 'tools/serve_protocol/query_project.py').exists()
    if checkout:
        checkout = checkout.resolve(strict=True)
        for name, expected in proof['files'].items():
            path = checkout / name
            assert path.is_file() and not path.is_symlink()
            assert path.resolve().is_relative_to(checkout) and digest(path) == expected, name
    assert proof['files']['LICENSE'] == digest(ROOT / 'LICENSE')
    loader = 'tools/serve_protocol/sdk.mjs'
    assert proof['files'][loader] == digest(ROOT / loader)
    commands = ('js_client.py', 'sdk.mjs', 'run_sdk.mjs', 'query_project.py')
    assert all(len(proof['files']['tools/serve_protocol/' + name]) == 64 for name in commands)
    previous = HERE.parent / 'serve-tool-usage-20261228'
    assert proof['files']['batch-evals.sha256'] == digest(previous / 'batch-evals.sha256')
    assert len((previous / 'batch-evals.sha256').read_text().splitlines()) == 18
    assert set(proof['archives']) == {'reader', 'followup', 'title', 'lookup'}
    for key, suffix, count in [('reader', '', 8), ('followup', '-followup', 10), ('title', '-title', 16)]:
        old = read(HERE.parent / f'serve-tool-usage{suffix}-20261228' / 'readback.json')
        assert proof['archives'][key] == dict(files=count, sha256=old['final_archive_sha256'])
    assert proof['archives']['lookup'] == dict(
        files=14, sha256='c98d9ea2a8ec0b7d4749bb831c492872a88508ec1ad2d0f30f06d995700a83e3')
    cases = proof['sdk_tests']
    assert set(cases) == {'6.34.0', '7.47.0'}
    assert len(set(cases['6.34.0'])) == 19 and cases['6.34.0'] == cases['7.47.0']
    assert 'test_cut_after_tool_execution_does_not_repeat_the_read' in cases['7.47.0']
    assert 'test_invalid_second_call_stops_the_entire_batch' in cases['7.47.0']


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with checks enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', type=Path, help='also check files in a trusted tools checkout')
    check_delivery(check_cases(), parser.parse_args().tools)
    print('Verified six public record replays, four archive identities and two SDK test lists')
