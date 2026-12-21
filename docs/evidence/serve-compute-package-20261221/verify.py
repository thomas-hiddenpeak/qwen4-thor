"""Check the isolated client layouts, historical identity and SDK observations."""
from hashlib import sha256
import gzip
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-compute-selectors-20261221'


def read(name):
    return json.loads((HERE/name).read_bytes())


def check():
    host = read('thor.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    pub = read('../serve-combined-delivery-20261217/issued.json')['publication']
    assert pub['publication_revision'] == host['registered'] == 794
    assert pub['desired'] == host['desired'] == 'STOPPED'
    for role in ('primary', 'fallback'):
        live = host['packages'][role]
        assert live['bundle'] == pub[role] and len(live['files']) == 13
        assert 'tools/serve_responses/write_client.py' not in live['files']

    versions = read('layouts.json')
    cli = read('cli.json')
    control = read('control.json')
    helpers = read('../serve-compute-selectors-20261221/helpers.json')['after']
    assert len(helpers) == 9
    directory = 'tools/serve_responses/'
    program = directory+'program_client.py'
    complete = dict(helpers)
    complete[program] = sha256((ROOT/program).read_bytes()).hexdigest()
    assert len(complete) == 10
    terminal = {k:v for k,v in complete.items() if k.startswith(directory+'stream_client.')}
    assert versions['before']['source'] == '136089dd71321197d0a1bbf3e6f8f343ff79673ab8aaba252dc12f7f6abdf968'
    assert versions['after']['source'] == sha256((ROOT/'tools/serve_service/package.py').read_bytes()).hexdigest()
    assert set(versions) == {'before', 'first', 'after'}
    for phase, report in versions.items():
        assert report['host'] == host
        assert set(report['layouts']) == {'stream', 'compact'}
        for layout, case in report['layouts'].items():
            stream = layout == 'stream'
            copies = case['first']
            assert copies == case['repack']
            assert copies['terminal'] == (terminal if stream else {})
            if phase == 'before':
                expected = {directory+'compact_client.py': complete[directory+'compact_client.py']}
                if stream:
                    expected.update(terminal)
                    expected[program] = complete[program]
                assert copies['version'] == 1
                assert case['load'] == dict(node='missing compact_client.mjs',
                    python='missing write_client.py' if stream else 'missing stream_client.py')
            else:
                assert copies['version'] == 2
                assert case['load'] == dict(node='ok', python='ok')
                expected = helpers if phase == 'first' and not stream else complete
            assert copies['files'] == expected
            if phase != 'first':
                assert cli[phase+'/'+layout] == expected

    for tag, files in [('no_program', helpers), ('with_program', complete)]:
        assert control[tag]['files'] == {Path(p).name:v for p,v in files.items()}
    assert sorted(control['no_program']['changes']) == sorted(
        ['python-2.8.1', mode, 'key/'+agent+route+'/compact/original', 'window', 'reject']
        for mode in ('sync', 'async_') for agent in ('', 'agent/') for route in ('standard', 'beta'))
    assert control['with_program']['changes'] == []

    digest = sha256(gzip.decompress((PREV/'observed.json.gz').read_bytes())).hexdigest()
    proof = dict(result=digest, calls=2520, declarations={'node-6.34.0':'pass', 'node-7.47.0':'pass'})
    assert read('sdk.json') == {'compact':proof, 'stream':proof}
    audit = read('inventory.json')
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
    units = (HERE/'units.txt').read_text()
    assert 'Ran 23 tests' in units and units.rstrip().endswith('OK')
    print('Verified installed reader pins, legacy copies, two v2 layouts and 5040 in-memory SDK calls')


if __name__ == '__main__':
    check()
