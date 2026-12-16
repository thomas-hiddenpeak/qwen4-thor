"""Check the frozen CPU-only Chat admission observations or inspect one case."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RESULT_FIELDS = ('schema', 'chat_schema', 'preflight_schema', 'chat_bundle', 'preflight_bundle')


def read():
    return json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))


def check(data):
    assert __debug__
    build = data['build']
    assert sha256(data['protocol'].encode()).hexdigest() == build['protocol_header_sha256']
    assert data['result']['passed'] is True and len(data['result']['binary_sha256']) == 64
    assert all(flag in build['argv'] for flag in ('-Wall', '-Wextra', '-Werror'))
    assert {f for f in build['argv'] if f.endswith('.cpp')} == set(build['sources'])
    for path, digest in build['sources'].items():
        assert sha256((ROOT / path).read_bytes()).hexdigest() == digest, path
    rows = data['rows']
    assert len(rows) == len({r['raw'] for r in rows}) == 826
    assert Counter((r['group'], r['schema']) for r in rows) == {
        ('messages', True): 115, ('messages', False): 501,
        ('calls', True): 30, ('calls', False): 180,
    }
    cases = {}
    for row in rows:
        assert row['names'] and json.loads(row['raw'])['messages']
        assert row['native'] == row['preflight']
        ok = row['native']['accepted']
        assert type(ok) is bool and all(row[key] is ok for key in RESULT_FIELDS)
        if ok:
            assert row['native'] == {'accepted': True}
        else:
            error = row['native']['response']['error']
            assert error['code'] == 'invalid_request' and error['type'] == 'invalid_request_error'
            assert error['message']
        for name in row['names']:
            assert name not in cases
            cases[name] = row
    assert len(cases) == 869
    for name in ('tools-content-null', 'legacy-content-omit', 'assistant-content-null',
                 'legacy-tool_calls-array', 'function-content-null', 'custom-custom-input-string',
                 'function-function-arguments-bad-text'):
        assert cases[name]['schema'] is True
    for name, path in {
        'assistant-content-omit': 'messages[1].content',
        'user-reasoning-null': 'messages[0].reasoning',
        'result-tool_call_id-null': 'messages[2].tool_call_id',
        'native-function-arguments-bad-text': 'messages[1].tool_calls[0].function.arguments',
        'flat-outer-arguments-bad-text': 'messages[1].tool_calls[0].arguments',
        'custom-custom-input-null': 'messages[1].tool_calls[0].custom.input',
        'user-part0-type-null': 'messages[0].content[0].type',
    }.items():
        assert cases[name]['native']['response']['error']['param'] == path
    return cases


def replay(binary, row):
    # Deliberately opt in to one locally built probe. The default CI check never executes it.
    raw = row['raw']
    lines = ''.join(json.dumps(dict(kind=kind, raw=request)) + '\n' for kind, request in
                    [('chat', raw), ('preflight', '{"request":' + raw + '}')])
    result = subprocess.run([binary.resolve(strict=True)], input=lines, text=True,
                            capture_output=True, check=True, timeout=10)
    assert not result.stderr
    assert [json.loads(line) for line in result.stdout.splitlines()] == [row['native'], row['preflight']]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--case')
    cli.add_argument('--probe', type=Path, help='Compare one case with a trusted local CPU probe')
    args = cli.parse_args()
    if args.probe and not args.case:
        cli.error('--probe requires --case')
    if not __debug__:
        cli.error('Run without optimization to enable evidence checks')
    cases = check(read())
    if args.case:
        if args.case not in cases:
            cli.error('Unknown case')
        row = cases[args.case]
        if args.probe:
            replay(args.probe, row)
        print(json.dumps(row, ensure_ascii=False, indent=2))
    else:
        print('PASS 869 cases, 826 unique requests, 145 admitted and 681 denied across seven checks')


if __name__ == '__main__':
    main()
