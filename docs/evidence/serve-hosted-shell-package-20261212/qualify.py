"""Exercise production prepare/repack on Thor using explicitly non-issuable fixture metadata."""
import argparse
import copy
import gzip
import json
import os
from pathlib import Path
import shutil
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
from tools.serve_service import package as engine
from tools.serve_service.test_service import PackageTests
from tools.serve_recovery import profile_migration as migration

def read(path):
    return json.loads(path.read_bytes())

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('native','runtime','out'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    native, runtime, out=(p.resolve() for p in (args.native,args.runtime,args.out))
    out.mkdir(parents=True,exist_ok=False,mode=0o700)
    fixture=PackageTests()
    fixture.root=out
    _, release, model=fixture.fixture()
    binary=native/'q4t'
    original=HERE.parent/'serve-hosted-shell-output-20261212'
    observed=read(original/'execution.json')
    assert engine.sha(binary)==observed['engine']
    caps=json.loads(json.loads(gzip.decompress((original/'wire.json.gz').read_bytes()))['capabilities'])
    assert engine.declares_hosted_shell(caps)
    before=copy.deepcopy(caps)
    old=dict(executor='client',environments=['local'],automatic_execution=False,
             result_item='shell_call_output')
    before['responses']['shell']=old
    before['responses']['output_items'].remove('shell_call_output')
    old_sem=migration.semantic_capabilities(before)
    new_sem=migration.semantic_capabilities(caps)
    assert old_sem!=new_sem and migration.explicit_extension(old_sem,new_sem)
    assert not migration.explicit_extension(new_sem,old_sem)
    report={'binary':engine.sha(binary),'fixture':True,'migration':'explicit_extension_only',
            'observed_protocol':observed['protocol'],'negative':{}}
    def refused(label, invoke):
        try:
            invoke()
        except (ValueError,RuntimeError,OSError) as ex:
            report['negative'][label]=type(ex).__name__+': '+str(ex).replace(str(out),'OUTPUT')
        else: raise AssertionError(label)
    for name,transform in {'missing_result':lambda r:r['output_items'].remove('shell_call_output'),
        'enabled_network':lambda r:r['shell']['hosted'].update(network='allowlist'),
        'local_runs_server':lambda r:r['shell']['local'].update(automatic_execution=True)
        }.items():
        bad=copy.deepcopy(caps);transform(bad['responses'])
        refused(name,lambda: migration.semantic_capabilities(bad))
    missing_call=copy.deepcopy(caps)
    missing_call['responses']['output_items'].remove('shell_call')
    refused('missing_call', lambda: engine.declares_hosted_shell(missing_call))
    refused('local_package_with_asset', lambda: engine.select_hosted_shell(
        binary, {'chat_protocol': before}, runtime))
    metadata=read(release)
    metadata['binary_sha256']=engine.sha(binary)
    metadata['release_declarations']['binary_sha256']=metadata['binary_sha256']
    declarations=Path(metadata['release_declarations']['directory'])
    portable=read(declarations/'capabilities.json')
    portable['responses']=dict(shell=caps['responses']['shell'],
                               output_items=caps['responses']['output_items'])
    metadata['chat_protocol']['responses']=portable['responses']
    engine.save(declarations/'capabilities.json',portable)
    metadata['release_declarations']['files']['capabilities.json']=engine.sha(declarations/'capabilities.json')
    source=out/'tested-source.json'
    shutil.copyfile(native/'generated/q4t/server/chat_protocol_sources.json',source)
    metadata.update(tested_source_manifest=str(source),tested_source_manifest_sha256=engine.sha(source))
    engine.save(release,metadata)
    selected=out/'engine'
    receipt=engine.prepare(binary,release,model,selected,hosted_shell_dir=runtime)
    manifest=engine.verify(selected,receipt['manifest_sha256'])
    binding=manifest['hosted_shell']
    report.update(binding=binding,package_manifest=receipt['manifest_sha256'],
                  initial=engine.hosted_shell_health(selected/'hosted-shell',binding))
    assert report['initial']=='verified' and binding['engine_sha256']==observed['engine']
    assert binding['files']==read(original/'asset.json')['runtime']
    # The original build's source manifest may be archived after distribution.
    source.unlink()
    assert engine.select_hosted_shell(selected/'q4t',metadata)[0]==binding
    # A later build reusing the original path must not shadow sealed provenance.
    source.write_bytes(b'{}')
    repack=out/'repack'
    receipt2=engine.prepare(selected/'q4t',selected/'q4t.release.json',model,repack)
    report['repacked']=engine.verify(repack,receipt2['manifest_sha256'])['hosted_shell']==binding
    assert report['repacked']
    work=out/'test-input'
    shutil.copytree(selected/'hosted-shell',work)
    used=work/'licenses/NOTICE'
    correct=used.read_bytes()
    used.chmod(0o600);used.write_bytes(b'changed notice')
    refused('notice_changed',lambda:engine.prepare(binary,release,model,out/'rejected',hosted_shell_dir=work))
    assert not (out/'rejected').exists()
    used.unlink();used.symlink_to(runtime/'licenses/NOTICE')
    refused('notice_symlink',lambda:engine.select_hosted_shell(binary,metadata,work))
    used.unlink();os.mkfifo(used)
    refused('notice_fifo',lambda:engine.select_hosted_shell(binary,metadata,work))
    used.unlink();used.write_bytes(correct)
    other=copy.deepcopy(metadata)
    copied=work/'engine-sources.json'
    wrong=read(copied)
    wrong['src/server/contracts/shell_workspace.sha256']='e'*64
    copied.chmod(0o600)
    copied.write_text(json.dumps(wrong))
    other['tested_source_manifest_sha256']=engine.sha(copied)
    refused('different_engine_pin',lambda:engine.select_hosted_shell(binary,other,work))
    source.unlink()
    # The sealed metadata continues to verify on restart if the optional asset
    # is later lost. Packagers must still reject an incomplete distribution.
    asset=repack/'hosted-shell/shell.js'
    asset.unlink()
    assert engine.verify(repack,receipt2['manifest_sha256'])['hosted_shell']==binding
    report['lost_module']=engine.hosted_shell_health(repack/'hosted-shell',binding)
    assert report['lost_module']=='unavailable'
    refused('repack_missing_runtime',lambda:engine.prepare(repack/'q4t',repack/'q4t.release.json',model,out/'incomplete'))
    bad=copy.deepcopy(manifest);bad['hosted_shell']['engine_sha256']='b'*64
    engine.save(repack/'manifest.json',bad)
    refused('changed_sealed_binding',lambda:engine.verify(repack,engine.sha(repack/'manifest.json')))
    # The device fixture checks the real build's native protocol source map.
    # This link is for the fixture only and is not a package component.
    (selected/'generated').symlink_to(native/'generated',target_is_directory=True)
    report['model']=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode()
    report['arch']=os.uname().machine
    (out/'qualification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('initial','repacked','lost_module','arch','migration')}))
if __name__=='__main__':main()
