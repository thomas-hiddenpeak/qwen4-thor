"""Thor host contract for pre-qualification assembly. No model or root mutation."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit('Assertions required')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def put(path, value):
    path.write_text(json.dumps(value, sort_keys=True, separators=(',', ':'))+'\n')
    return sha(path)


def run(*args, fail=False):
    result = subprocess.run(args, capture_output=True, timeout=40, env={'PATH': '/nonexistent'})
    if fail:
        assert result.returncode == 1 and not result.stdout and result.stderr, result.returncode
        assert b'/home/' not in result.stderr and b'api_key' not in result.stderr
        return result.stderr
    assert not result.returncode and not result.stderr, (result.returncode, result.stderr[:120])
    return json.loads(result.stdout)


def legacy(exe, approved):
    """Use the installed acceptance decisions and compare exact pins in both orders."""
    pair = read(approved)
    root = Path(pair[0]['root']['package'])
    model = read(root/'engine/manifest.json')['model_dir']
    for first in range(2):
        options = ['--model-dir',model]
        for i, prefix in ((first,'--'), (1-first,'--fallback-')):
            descriptor = pair[i]['root']
            receipt = pair[1-i]['fallback_acceptance']['release']
            options += [prefix+'package', descriptor['package'],
                        prefix+'manifest-sha256', descriptor['manifest_sha256'],
                        prefix+'release', receipt['path'], prefix+'release-sha256',receipt['sha256']]
        record = run(exe,'service','qualify-release',*options)
        for i, role in ((first,'forward'),(1-first,'reverse')):
            assert record['qualification'][role] == {
                k:v for k,v in pair[i]['registry'].items() if k not in ('cycle_id','format')}
        assert record['deployment_authorized'] is record['model_actions'] is False
    return root


def preflight(out, root, images, rejected):
    """Negative fixtures. Never manufacture replacement business receipts."""
    files = images['control']['files'].copy()
    files['images.json'] = sha(out/'images.json')
    old = read(root/'manifest.json')
    base = read(root/'engine/manifest.json')
    exe = out/'bin/q4t'
    for key in ('gateway-policy.json','profile-primary.json','profile-light.json'):
        files[key] = put(out/key, {})
    manifest = {k:v for k,v in old.items() if k != 'python'}
    service = out/'manifest.json'
    manifest.update(version=29, profile='q4t-service-recovery-v29',
                    images_sha256=files['images.json'], files=files,
                    lock_path=str(out.parent/'unused-lease'))
    live = images['live_workers']
    engine = out/'engine'
    contents = dict(live['files'], q4t=live['engine_sha256'])
    # Do not copy any client credentials, model files or live service state.
    contents['client-policy.json'] = put(engine/'client-policy.json',{})
    for name in ('q4t.release.json','acceptance.json'):
        original=root/'engine'/name
        assert sha(original) == base['files'][name]
        (engine/name).write_bytes(original.read_bytes())
        contents[name] = sha(engine/name)
    payload = dict(version=12,live_workers=live,files=contents,settings=base['settings'],
                   model_dir=base['model_dir'],model_files=base['model_files'],
                   protocol_sha256=base['protocol_sha256'])
    identity = manifest['recovery_profiles']['identity']
    identity['binary_sha256'] = contents['q4t']

    def reject(label, expected, row=manifest, data=payload):
        entry = dict(row,engine_manifest_sha256=put(engine/'manifest.json',data))
        reason = run(exe,'service','verify-profiles','--package',out,'--manifest-sha256',
                     put(service, entry),'--model-dir',base['model_dir'],fail=True)
        assert expected in reason,(label,reason[:145])
        rejected.append(label)

    bad = b'invalid managed program binding'
    reject('legacy release decision',b'engine release and qualification decision disagree')
    reject('legacy engine version',bad,data=dict(payload,version=11))
    reject('legacy service version',bad,dict(manifest,version=28,profile=old['profile']))
    reject('legacy interpreter',bad,dict(manifest,python=old['python']))
    reject('unexpected controller',bad,dict(manifest,files=dict(files,**{'bin/q4t-guardian':'0'*64})))
    reject('unknown engine path',bad,data=dict(payload,files=dict(contents,**{'x.py':'0'*64})))
    reject('changed worker',bad,data=dict(payload,files=dict(contents,**{'q4t-live-sip':'0'*64})))
    extra=out/'source'
    extra.mkdir()
    reject('extra source tree',b'invalid recovery package input')
    extra.rmdir()
    # Use an incomplete, read-only argument list so execution cannot reach
    # an installation even if identity checks unexpectedly accept the image.
    for valid in (True, False):
        actor=dict(manifest)
        if not valid:
            actor['files']=dict(files,**{'bin/q4t':'1'*64})
        why=run(exe,'service','managed-replay','--package',out,'--manifest-sha256',
                put(service,actor),fail=True)
        assert (b'managed operator differs' in why) != valid
    rejected.append('wrong dispatcher')
    missing=out.parent/'no-installation'
    for valid in (True,False):
        actor=dict(manifest)
        if not valid:
            actor['files']=dict(files,**{'bin/q4t-guardian':'2'*64})
        why=run(out/'bin/q4t-guardian','--managed-replay',missing,
                '00000000-0000-4000-8000-000000000001',out,put(service,actor),fail=True)
        assert (b'managed operator differs' in why) != valid
        assert not missing.exists()
    rejected.append('wrong Guardian')


def exercise(tool, control, control_pin, engine, engine_pin, approved, work):
    out = work/'assembly'
    args = [control_pin,control,engine_pin,engine]
    result=run(tool,'assemble',*args,out)
    verify=[tool,'verify-images',*args,out]
    assert run(*verify)==result
    images=read(out/'images.json')
    assert result==dict(images_sha256=sha(out/'images.json'),deployment_authorized=False,
                        model_actions=False)
    assert images['control_manifest_sha256']==control_pin==sha(control/'manifest.json')
    assert images['engine_images_sha256']==engine_pin==sha(engine/'manifest.json')
    assert images['control']==read(control/'manifest.json')
    assert images['live_workers']==read(engine/'manifest.json')
    assert images['controller_sha256']==sha(out/'bin/q4t-guardian')
    assert images['dispatcher_sha256']==sha(out/'bin/q4t')
    rejected=[]

    def deny(label,*cmd):
        run(*(cmd or verify),fail=True)
        rejected.append(label)

    deny('overwrite',tool,'assemble',*args,out)
    deny('wrong engine pin',tool,'verify-images',control_pin,control,'0'*64,engine,out)
    deny('wrong control pin',tool,'verify-images','0'*64,control,engine_pin,engine,out)
    deny('nested',tool,'assemble',*args,out/'engine/sub')
    assert not (out/'engine/sub').exists()
    for folder in ('bin','engine'):
        extra=out/folder/'unexpected.py'
        extra.write_text('not executable')
        deny('extra '+folder)
        extra.unlink()
        for file in sorted((out/folder).iterdir()):
            name=str(file.relative_to(out))
            assert file.read_bytes().startswith(b'\x7fELF')
            backup=work/'saved'
            file.rename(backup)
            deny('missing '+name)
            file.write_bytes(b'#!/bin/false\n')
            file.chmod(0o700)
            deny('replaced '+name)
            file.unlink()
            file.hardlink_to(backup)
            deny('alias '+name)
            file.unlink()
            backup.rename(file)
    pin=out/'images.json'
    original=pin.read_bytes()
    put(pin,dict(images,controller_sha256='0'*64))
    deny('edited inventory')
    pin.write_bytes(original)
    assert run(*verify)==result
    root=legacy(out/'bin/q4t',approved)
    preflight(out, root, images, rejected)
    return dict(images=images, result=result, rejections=rejected,
                legacy_directions=2, verifier=sha(tool))


if __name__=='__main__':
    assert os.geteuid()
    os.umask(0o077)
    _,binary,c,cp,e,ep,approved,output=sys.argv
    target=Path(output).absolute()
    assert target.parent.resolve().is_relative_to(Path.cwd()/'.q4t-work')
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
        record=exercise(Path(binary).absolute(),Path(c).absolute(),cp,Path(e).absolute(),
                        ep,Path(approved),Path(temporary))
        with target.open('x') as f:
            json.dump(record,f,indent=2)
    print('PASS', len(record['rejections']), 'rejections and both legacy directions')
