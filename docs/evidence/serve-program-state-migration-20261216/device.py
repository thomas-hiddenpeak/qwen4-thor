"""Exercise both registered version directions on fresh private profile journals."""
import hashlib
import json
from pathlib import Path
import platform
import sys
import uuid

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / '.git').exists())
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import access_store, ledger, profile_evidence, profile_manager
from tools.serve_recovery import profile_migration as migration, profile_policy as policy, profile_store
from tools.serve_service.package import same_json


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def journal(directory, start, goals, permits):
    directory.mkdir(mode=0o700)
    uid = lambda: str(uuid.uuid4())
    binding = access_store.binding(directory, uid())
    boot = uid()
    stamp = lambda tick: ledger.Stamp(boot, tick * ledger.SECOND)
    initial = policy.initial(start['recovery_profiles'], stamp(0), start['recovery_profile_policy'])
    profile_store.initialize_bound(binding, initial)
    pending = policy.prepare(initial, 'light', 'sustained_memory_pressure', uid(), 7, stamp(1))
    current = profile_store.execute(binding, dict(sequence=1, op='commit', request_id=uid(),
                                                 expected_revision=0, candidate=pending))
    assert same_json(current, pending)
    steps = []
    for index, (goal, grant) in enumerate(zip(goals, permits, strict=True), 1):
        following = migration.candidate(current, grant, stamp(index * 10000))
        try:
            policy.transition(current, following)
        except ValueError:
            pass
        else:
            raise AssertionError('ordinary runtime writer could cross registries')
        key = uid()
        kind = profile_manager.migration_store({key: [grant]})
        with access_store.open_bound(binding, kind) as writer:
            assert not writer.transact(key, current['revision'], following)['replayed']
        with access_store.open_bound(binding, kind) as writer:
            assert writer.transact(key, current['revision'], following)['replayed']
            assert len(writer.head['state']['receipts']) == index + 1
        current = profile_store.execute(binding, dict(sequence=index+1, op='load'))
        assert same_json(current, following)
        profile_manager.matches(current, goal)
        for field in ('selected', 'configuration', 'profiles', 'pending', 'history', 'not_before_ns',
                      'completed_generation', 'light_since_ns'):
            assert same_json(current[field], pending[field]), field
        assert current['clock']['logical_ns'] == pending['clock']['logical_ns']
        assert policy.selected_for_launch(current) == 'light' and current['revision'] == index + 1
        steps.append(dict(grant=ledger.digest(grant), receipt_replayed=True, ordinary_writer_blocked=True,
                          revision=current['revision'], target=policy.selected_for_launch(current),
                          history=ledger.digest(current['history']), intent=ledger.digest(current['pending']),
                          not_before_ns=current['not_before_ns'], logical_ns=current['clock']['logical_ns'],
                          registry=current['registry_sha256'], entries=len(current['history'])))
    return steps


def run(directory):
    assert directory.is_absolute() and directory.is_relative_to(ROOT/'build')
    directory.mkdir(mode=0o700)
    issued = ROOT / 'docs/evidence/serve-storage-guard-release-20261216'
    packages = read(issued / 'registration/packages.json')
    roles = ('primary', 'fallback')
    paths = [Path(packages[r]['package']) for r in roles]
    def identity():
        return {r:dict(manifest=sha(p/'manifest.json'),
                       profiles={n:sha(p/('profile-'+n+'.json')) for n in ('primary','light')})
                for r,p in zip(roles,paths)}
    before = identity()
    assert all(before[r]['manifest']==packages[r]['manifest_sha256'] and
               before[r]['profiles']==packages[r]['profile_sha256'] for r in roles)
    manifests = [read(p/'manifest.json') for p in paths]
    observed = [profile_manager.evidence(p, m) for p, m in zip(paths, manifests)]
    candidate = read(ROOT/'docs/evidence/serve-program-inline-files-20261216/capabilities.json')['program']
    extra = {'inline_file_output','max_vm_output_bytes','program_state_versions','new_program_state_version'}
    migration.program_capabilities(dict(programmatic_tools=candidate,output_items=['program','program_output']))
    grants = []
    with profile_evidence.qualification_scope():
        for i, role in enumerate(roles):
            j = 1 - i
            for row in observed[i].values():
                prior = row['record']['capabilities']['responses']['programmatic_tools']
                assert same_json(prior, {k:v for k,v in candidate.items() if k not in extra})
            a,b = manifests[i],manifests[j]
            grant = migration.permit(a['recovery_profiles'], b['recovery_profiles'],
                observed[i], observed[j], a['recovery_profile_policy'], b['recovery_profile_policy'],
                automatic=True)
            migration.validate(grant)
            assert grant['automatic'] is True
            expected = read(issued/('migration-'+role+'.json'))['automatic_peer_sha256']
            assert ledger.digest(grant)==expected
            grants.append(grant)
    journals = {role:journal(directory/role,manifests[i],[manifests[1-i],manifests[i]],
                              [grants[i],grants[1-i]]) for i,role in enumerate(roles)}
    assert identity()==before
    print(json.dumps(dict(arch=platform.machine(),model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
              source=sha(Path(migration.__file__)),revision=792,profiles=before,journals=journals,
              model_starts=0,observed_unchanged=True),indent=2))


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
