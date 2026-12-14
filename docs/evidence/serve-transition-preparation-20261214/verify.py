"""Check package-independent review, sealed readback and unresolved directions."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_preflight as preflight


def read(name):
    return json.loads((HERE/name).read_bytes())


def digest(name):
    return hashlib.sha256((HERE/name).read_bytes()).hexdigest()


def projection(result, before, after):
    assert result['format'] == 'q4t-task-transition-preview-v1'
    assert result['candidate_packages_verified'] is False
    assert result['mode'] == 'incremental'
    assert set(result['manifests']) == {'previous'}
    main, reserve = before
    assert main.keys() == reserve.keys() == after.keys()
    assert len(main) == result['source_count'] == 1152
    assert result['changes'] == {k:v for k,v in after.items() if main[k] != v}
    separate = {k:v for k,v in reserve.items() if main[k] != v}
    assert len(separate) == 3 and separate == result['retained_fallback_inputs']
    assert not separate.keys() & result['changes'].keys()
    bindings = result['bindings']
    for label, pair in (('previous',before),('candidate',(after,after | separate))):
        for key, inputs in zip(('primary','fallback'), pair):
            assert bindings[label][key]['protocol_sha256'] == preflight.protocol_hash(inputs)
    report = preflight.transition_report(bindings, result['manifests'])
    assert all(result[k] == v for k,v in report.items())
    assert len(report['transitions']) == 6


assert 'Ran 25 tests' in (HERE/'tests.log').read_text()
assert (HERE/'tests.log').read_text().endswith('OK\n')
assert 'Sealed task identities differ from preview' in (HERE/'refusal.log').read_text()
assert 'File differs from its recorded digest' in (HERE/'pin.log').read_text()
with tarfile.open(HERE.parent/'serve-task-pair-continuity-20261214/records.tar.gz') as archive:
    def maps(prefix):
        return tuple(json.load(archive.extractfile(prefix+name+'.json')) for name in ('main','reserve'))
    old, issued = maps('old-'), maps('')
observed = read('sealed.json')
prior = read('../serve-inference-contract-release-20261214/registration/installed-task-transitions.json')
assert observed.pop('preview_sha256') == digest('replay.json')
assert observed == prior and observed['needs_review'] == 0
historical = read('replay.json')
projection(historical, old, issued[0])
assert historical['manifests']['previous'] == observed['manifests']['previous']
assert len(historical['changes']) == 19
separate = read('separate.json')
assert separate['mode'] == 'independent' and separate['candidate_packages_verified'] is False
for key in ('contract','registry_sha256','bindings','transitions','needs_review'):
    assert historical[key] == separate[key] == observed[key]
current = read('current.json')
inputs = json.loads(gzip.decompress((HERE.parent/'serve-realtime-headroom-20261214/sources.json.gz').read_bytes()))
projection(current, issued, inputs)
assert current['manifests']['previous'] == observed['manifests']['candidate']
assert current['bindings']['previous'] == observed['bindings']['candidate']
assert len(current['changes']) == 20 and current['needs_review'] == 6
assert all(v['status']=='needs_review' and v['reason']=='protocol_unsupported'
           for v in current['transitions'])
assert current['bindings']['candidate']['primary']['protocol_sha256'] == read(
    '../serve-realtime-headroom-20261214/native.json')['candidate_protocol']
print('Historical incremental and independent projections match all six sealed directions.')
print('The new primary and projected fallback have six unreviewed directions.')
