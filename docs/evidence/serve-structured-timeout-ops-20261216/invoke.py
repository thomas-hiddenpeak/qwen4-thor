import os,sys,pathlib,runpy
d=pathlib.Path(__file__).resolve().parent
sys.path[:0]=[str(d/'input'),str(d.parents[1]),str(d/'evidence')]
from tools.serve_ops import diagnose,privacy
for m in diagnose,privacy:
    assert pathlib.Path(m.__file__).parent==d/'input/tools/serve_ops'
if sys.argv[1:] == ['plan']:
    from run_thor import checked_inputs,protected,step,origin,profile_contract,read,package,root,actor_dir
    from tools.serve_ops import contracts
    role,p=checked_inputs(); print(role['role'],role['manifest_sha256'],len(protected()))
    print(step.request_from_archive(origin)['model'])
    profile=read(p/'manifest.json')['recovery_profiles']['profiles']['light']
    data=read(root/'.q4t-work'/origin.name/'capacity-02/fallback/light/settings.wire')
    profile_contract.configuration(profile, contracts.configuration(data, version=5))
    print('model, previous host, client sources, fallback and previous light profile verified')
    sys.exit(0)
runpy.run_path(str(d/'evidence/run_thor.py'),run_name='__main__')
