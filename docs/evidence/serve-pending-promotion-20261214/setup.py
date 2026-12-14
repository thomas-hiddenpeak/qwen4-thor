"""Build one private service test fixture from an unchanged qualified engine."""
import sys, json, os, shutil, hashlib, pathlib
from pathlib import Path
os.umask(0o077)
ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import bundle
from tools.serve_service import package
stage = ROOT / 'build/serve-pending-promotion-20261214'
src = ROOT / 'docs/evidence/serve-inference-contract-release-20261214'
record = json.loads((src/'registration/packages.json').read_bytes())['primary']
path = Path(record['package'])
orig = bundle.verify(path, record['manifest_sha256'])
assert package.sha(path/'engine/q4t') == record['binary']
base = Path(orig['repository'])/'.q4t-work'/stage.name
base.mkdir(mode=0o700, exist_ok=True)
candidate = base/'fixture'
shutil.copytree(path, candidate, symlinks=True)
def replace(file, raw):
    mode = file.stat().st_mode & 0o777
    file.unlink()
    file.write_bytes(raw)
    file.chmod(mode)
paths = {}
for name in ['profile_memory','profile_controller','resource_compat','resource_client']:
    rel = 'tools/serve_recovery/'+name+'.py'
    f = candidate/'source'/rel
    assert package.sha(f) == orig['files']['source/'+rel]
    replace(f,(ROOT/rel).read_bytes())
    orig['files']['source/'+rel] = paths[rel] = package.sha(f)
cfg = orig['recovery_profile_policy']
cfg.update(cooldown_seconds=60,minimum_light_seconds=60,recovery_seconds=30)
replace(candidate/'manifest.json',(json.dumps(orig,indent=2)+'\n').encode())
seal = package.sha(candidate/'manifest.json')
replace(candidate/'bin/q4t',bundle.launcher(seal, orig['python']['path']))
assert bundle.verify(candidate,seal)==orig
required = {k:q['startup_required_bytes'] for k,q in orig['recovery_profiles']['qualifications'].items()}
plan = dict(package=str(candidate),original=record['manifest_sha256'],fixture=seal,
            engine=record['binary'],source=paths,required=required,policy=cfg,
            limits=dict(starts=2, public_chats=3, seconds=440, max_hold_mib=7168,
                        target_mib=113664, floor_mib=111616,chunk_mib=64),
            lease=str(ROOT/'.q4t-work'/stage.name/'lease'))
(stage/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
print(plan['required'],seal)
