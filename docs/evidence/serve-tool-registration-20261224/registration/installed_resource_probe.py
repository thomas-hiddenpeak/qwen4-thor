"""Prepare two inert version configurations against one disposable empty cgroup."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

location = Path(__file__).resolve().parent
if location.name == 'registration' and location.parents[1].name == 'evidence':
    stage = location.parents[3]/'.q4t-work/serve-tool-delivery-20261223'
else:
    stage = location.parent
if stage.name != 'serve-tool-delivery-20261223' or not __debug__:
    raise ValueError('Required original campaign or assertions unavailable')
repo = stage.parents[1]
host = Path('/home/rm01/models/dev/qwen4-thor')
official = host/'build/service'
state = host/'build/service-native-state'
read = lambda p: json.loads(p.read_bytes())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def inspect(manager):
    sys.path.insert(0, str(official/'source'))
    from tools.serve_recovery import bundle, deployment, profile_evidence, resource_compat, version_launch
    binding = json.load(sys.stdin)
    packages = read(stage/'final-registration/packages.json')
    root = deployment.read_descriptor(state)
    assert root['service_id'] == binding['publication']['service_id']
    out = Path(tempfile.mkdtemp(prefix='resource-config-'+manager+'-', dir=stage))
    result = dict(roles={}, prepared=False)
    with profile_evidence.qualification_scope():
        for role in ('primary', 'fallback'):
            p = Path(packages[role]['package'])
            expected = packages[role]['manifest_sha256']
            bundle.verify(p, expected)
            result['roles'][role] = dict(manifest=expected, aware=resource_compat.aware(p))
        assert all(v['aware'] for v in result['roles'].values())
        assert Path(version_launch.__file__).resolve().is_relative_to((official/'source').resolve())
        commands = version_launch.configuration(state, root, out, resources=binding)
        if commands:
            for role in ('primary', 'fallback'):
                cfg = read(out/role/'controller.json')
                assert cfg['version'] == 6 and cfg['resources'] == binding
                worker = cfg['resource_worker']
                assert Path(worker['path']).samefile(official/'source/tools/serve_recovery/resource_memory.py')
                assert sha(Path(worker['path'])) == worker['sha256']
                assert Path(cfg['package']).samefile(packages[role]['package'])
                assert cfg['manifest_sha256'] == result['roles'][role]['manifest']
                cmd = commands['payloads'][role]['controller']
                assert Path(cmd[-1]).samefile(out/role/'controller.json')
                result['roles'][role].update(version=6, worker=worker['sha256'],
                                           launch_config_sha256=sha(out/role/'controller.json'))
            result['prepared'] = True
    print(json.dumps(result))


def verify():
    sys.path.insert(0, str(repo))
    from tools.serve_audit.refresh_release_handoff import verify_registration
    from tools.serve_recovery import resource_install, resource_kernel
    pub = read(stage/'final-registration/issued.json')['publication']
    assert pub['publication_revision'] == 796
    verify_registration(host/'build', pub, stopped_handoff=True)
    uid, gid = (int(os.environ[k]) for k in ('SUDO_UID','SUDO_GID'))
    assert os.geteuid()==0 and uid>0
    protected = read(stage/'final-registration/admission.json')['protected']
    assert len(protected)==13
    assert all(sha(state/k)==value for k,value in protected.items())
    before_runs = sorted(entry.name for entry in (state/'runs').iterdir())
    result = dict(model_actions=0)
    with tempfile.TemporaryDirectory(dir='/run',prefix='q4t-observer-resource-') as directory:
        top = Path(directory)
        top.chmod(0o755)
        installation = top/'installation'
        sid = read(state/'service.json')['service_id']
        resource_install.initialize(installation, sid, uid, gid, resource_kernel.policy(64,256,64))
        try:
            binding = dict(directory=str(installation),publication=resource_install.read_public(installation))
            kernel = Path('/sys/fs/cgroup', 'q4t-resource-'+binding['publication']['domain_id'])
            assert kernel.is_dir() and 'populated 0' in (kernel/'cgroup.events').read_text()
            for manager in ('issued',):
                run = subprocess.run([sys.executable,'-IB',str(Path(__file__).resolve()),manager],
                    input=json.dumps(binding),text=True,capture_output=True,user=uid,group=gid,
                    extra_groups=[],timeout=350)
                if run.returncode:
                    raise RuntimeError(run.stderr[-1800:])
                result[manager] = json.loads(run.stdout)
            assert 'populated 0' in (kernel/'cgroup.events').read_text()
            assert not (kernel/'cgroup.procs').read_text().strip()
        finally:
            resource_install.remove(installation)
        result['empty_domain_removed'] = not kernel.exists()
        assert result['empty_domain_removed']
    verify_registration(host/'build',pub,stopped_handoff=True)
    assert before_runs == sorted(entry.name for entry in (state/'runs').iterdir())
    result['unchanged_run_directory'] = True
    result['protected_files'] = len(protected)
    result['probe_sha256'] = sha(Path(__file__))
    assert all(sha(state/k)==value for k,value in protected.items())
    assert result['issued']['prepared']
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    if len(sys.argv)>1:
        inspect(sys.argv[1])
    else:
        verify()
