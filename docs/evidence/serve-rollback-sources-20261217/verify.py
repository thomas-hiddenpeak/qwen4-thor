"""Check both frozen source identities, exact role edits and CPU store handoffs."""
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent/'serve-storage-guard-release-20261216'
BATCH = HERE.parent/'serve-batch-write-recovery-20261217'
sys.path.insert(0, str(ROOT))
from tools.ci import release_preflight as pre


def read(name, where=HERE):
    data = (where/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def proof():
    pub = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    plan = read('native-plan.json')
    pair = read('roles.json.gz')
    checks = read('checks.json.gz')
    compare = read('sealed-comparison.json')
    preview = plan['preview']
    dist = read('distribution.json')
    tip = (HERE/'base.txt').read_text().strip()
    assert tip == dist['source_commit'] == dist['client_commit'] == plan['source_commit']
    assert plan['format'] == 'q4t-native-source-plan-v2'
    assert pub['publication_revision'] == plan['publication_revision'] == dist['publication_revision'] == 792
    assert preview['candidate_packages_verified'] is False and preview['mode'] == 'independent'
    assert not preview['retained_fallback_inputs']
    assert preview['needs_review'] == len(preview['transitions']) == 6
    assert all(row['status']=='needs_review' for row in preview['transitions'])
    assert len(plan['changes']) == 182 and len(preview['changes']) == 62
    updated = preview['updated_fallback_inputs']
    assert {k: v['edits'] for k,v in updated.items()} == {
        'src/server/eval_model_grading.cpp':3, 'src/server/eval_model_grading.h':1,
        'src/server/eval_runs.cpp':2}
    assert 'Changed role-specific source requires separate role trees' in checks['before.log']
    assert '<<<<<<< registered-fallback' in checks['header-conflict.txt']
    assert 'No module named' in checks['offline-path.log'] and 'cutils.h: No such file' in checks['link-first.log']
    assert 'Ran 22 tests' in checks['tests.log'] and checks['tests.log'].strip().endswith('OK')
    assert len(checks['syntax']) == 3
    drivers = read('drivers.json.gz')
    original_harness = drivers['handoff.cpp']
    # The readable copy is reflowed. Keep the exact translation unit that was linked.
    assert ''.join(original_harness.split())==''.join((HERE/'handoff.cpp').read_text().split())
    for name,source in drivers.items():
        if name.endswith('.py'):
            compile(source,name,'exec')
    manifests = {r: read(r+'-sources.json.gz') for r in pair}
    assert manifests['primary'] == read('sources.json.gz', BATCH)
    assert set(pair) == set(packages) == {'primary','fallback'}
    assert manifests['primary'].keys() == manifests['fallback'].keys()
    assert {k for k,v in manifests['primary'].items() if manifests['fallback'][k]!=v} == updated.keys()
    for row in checks['syntax']:
        assert row['exit']==0 and not row['output'] and '-Werror' in row['command']
        assert row['sha'] == manifests['fallback'][row['file']]
    for name, item in updated.items():
        a, b = (pair[r]['files'][name] for r in ('primary','fallback'))
        p, f = (dict(before=k['before'].encode(), after=k['after'].encode()) for k in (a,b))
        assert pre._carry_edits(p['before'],f['before'],p['after']) == (f['after'],item['edits'])
        assert (ROOT/name).read_bytes() == p['after']
        for phase in ('before','after'):
            assert plan['changes'][name][phase] == dict(mode='100644',sha256=digest(p[phase]))
            assert item[phase] == dict(mode='100644',sha256=digest(f[phase]))
    assert 'PassingModelScore' not in pair['fallback']['files']['src/server/eval_model_grading.h']['after']
    assert 'ValidateModelCriteria(const io::Json& criteria);' in pair['fallback']['files']['src/server/eval_model_grading.h']['after']
    assert pair['fallback']['verify']['source_commit'] == plan['roles']['fallback']['reviewed_commit']
    previous = read('unit.json.gz', BATCH)['candidate-link']
    ids = set()
    for role, record in pair.items():
        row, registered, sealed = plan['roles'][role], packages[role], compare[role]
        report, build = record['verify'], record['linked']
        assert report['role'] == sealed['role'] == role
        assert report['parent'] == row['parent'] == registered['native_source']
        assert report['plan_sha256'] == digest((HERE/'native-plan.json').read_bytes())
        assert report['sha256'] == row['candidate_sha256'] != row['previous_sha256']
        assert row['previous_files']==5864 and report['files']==report['exported_files']==row['files']==5886
        commit = record['commit'].encode()
        assert hashlib.sha1(b'commit '+str(len(commit)).encode()+b'\0'+commit).hexdigest() == report['source_commit']
        assert record['commit'].splitlines()[:2] == ['tree '+record['tree'],'parent '+report['parent']]
        inputs, original = manifests[role], record['original']
        assert len(inputs)==1156 and len(original)==1152
        assert {k for k in inputs if inputs[k]!=original.get(k)} == preview['changes'].keys()
        assert pre.protocol_hash(original)==registered['protocol']==sealed['registered_protocol']
        assert pre.protocol_hash(inputs)==sealed['candidate_protocol']==preview['bindings']['candidate'][role]['protocol_sha256']
        for name, files in record['files'].items():
            assert digest(files['before'].encode())==original[name]
            assert digest(files['after'].encode())==inputs[name]
        assert sealed['manifest']==pub[role]==registered['manifest_sha256']==dist['roles'][role]['manifest']
        assert sealed['candidate_engine'] is None and sealed['program_identity']=='changed'
        assert set(sealed['registered_capacity_records'])=={'primary','light'}
        schemas = {k for k,v in sealed['schemas'].items() if v['changed']}
        assert schemas=={'schemas/'+k+'.json' for k in ('message','completion_request','application','openapi')}
        files, changes = (dist['roles'][role][key] for key in ('files','changes'))
        assert len(files)==203 and len(changes)==12
        assert sum(k.startswith('engine/clients/') for k in changes)==9
        for k, old in changes.items():
            path = k.removeprefix('engine/').split('/',1)[1]
            assert digest((ROOT/path).read_bytes())==files[k]!=old
        assert build['binary'] in checks['link-first.log' if role=='primary' else 'link.log']
        assert build['linked']==previous['linked']
        assert build['objects']['entry.cpp.o']==previous['objects']['entry.cpp.o']
        assert build['sources']['handoff.cpp']==digest(original_harness.encode())
        assert len(build['sources'])==(1 if role=='primary' else 7)
        for k,pin in build['sources'].items():
            if k!='handoff.cpp':
                assert inputs['src/server/'+k]==pin
        rows=[]
        for log in record['checks']:
            assert '1 passed, 0 failed, 0 skipped' in log
            rows.append(json.loads(log.splitlines()[0],parse_float=Decimal))
        first, second, third = rows
        assert first['status']==201 and second==third==dict(first,status=200)
        assert first['count']==1 and first['other']==409 and first['effective']==[0,1]
        assert first['half_passed'] is False
        unit, exact = first['stored']
        assert ('range' in unit)==(role=='primary') and unit.get('range',[0,1])==[0,1]
        assert unit['pass_threshold']==Decimal('0.50000000000000001')
        assert exact['range']==[Decimal('1.00000000000000001'),Decimal('1.00000000000000002')]
        ids.add(first['run'])
    assert len(ids)==2
    print('Checked 2 independent source trees, 6 preserved edits, 22 preflight tests and 2 three-process CPU handoffs')


if __name__=='__main__':
    proof()
