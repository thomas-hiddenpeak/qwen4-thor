"""Lose and restore the optional file only in a newly staged engine on one strict lease."""
import gzip
from http.client import HTTPConnection, HTTPSConnection
import importlib.util
import json
import os
from pathlib import Path
import ssl
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
prior = HERE.parent/'serve-responses-audio-20261212'
sys.path.insert(0,str(prior))
spec = importlib.util.spec_from_file_location('thor_fixture', prior/'device.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)

def run(port, ca, keys, unused_sdks, dest):
    engine = Path(sys.argv[sys.argv.index('--engine')+1]).resolve(strict=True)
    assert engine.is_relative_to(ROOT/'build/serve-shell-package-20261212')
    meta=json.loads((engine.parent/'manifest.json').read_bytes())
    assert (engine.parent/'acceptance.json').is_file()
    assert json.loads((engine.parent/'acceptance.json').read_bytes())['status']=='PASS_CPU_FIXTURE'
    assert meta['hosted_shell']['engine_sha256']==driver.sha(engine)
    worker = engine.parent/'hosted-shell/shell.js'
    relocated = dest/'shell.js.held'
    assert not relocated.exists() and driver.sha(worker)==meta['hosted_shell']['files']['shell.js']
    # Thor's kernel omits task/children. PPid and the staged executable
    # distinguish the process started by this driver from its own workers.
    pids = []
    for path in Path('/proc').iterdir():
        if not path.name.isdigit():
            continue
        try:
            if not (path/'exe').samefile(engine):
                continue
            ppid = (path/'stat').read_bytes().rsplit(b') ', 1)[1].split()[1]
            args = (path/'cmdline').read_bytes().split(b'\0')
            if (int(ppid) == os.getpid() and args[1:2] == [b'serve']
                    and b'--operations-port' in args):
                pids.append(path)
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    assert len(pids) == 1, pids
    owner = pids[0]
    birth=driver.journal.process_start(int(owner.name))
    cmd=(owner/'cmdline').read_bytes().split(b'\0')
    op=int(cmd[cmd.index(b'--operations-port')+1])
    ctx=ssl.create_default_context(cafile=ca)
    wire={}
    def query(label, method, path, body=None, expected=200, operations=False):
        c=(HTTPConnection('127.0.0.1',op,timeout=6) if operations else
           HTTPSConnection('127.0.0.1',port,context=ctx,timeout=125))
        headers={} if operations else {'Authorization':'Bearer '+keys['alpha']}
        if body is not None: headers['Content-Type']='application/json'
        try:
            c.request(method,path,json.dumps(body) if body else None,headers)
            r=c.getresponse()
            raw=r.read(3<<20)
            wire[label]=dict(status=r.status,body=raw.decode())
            assert r.status==expected,(label,r.status,raw[:650])
            return json.loads(raw)
        finally:c.close()
    try:
        before=query('before','GET','/v1/capabilities')
        model=before['model']
        assert before['responses']['shell']['hosted']['executor']=='native'
        worker.rename(relocated)
        try:
            after=query('missing','GET','/v1/capabilities')
            assert after['responses']['shell']['environments']==['local']
            query('ready_without_shell','GET','/readyz',operations=True)
            message='Return only the number equal to six times seven.'
            chat=query('chat_without_shell','POST','/v1/chat/completions',dict(model=model,
                 messages=[dict(role='user',content=message)],temperature=0,reasoning_effort='none',max_completion_tokens=96))
            assert chat['choices'][0]['message']['content'].strip()=='42'
            options=dict(model=model,input='Use the hosted shell to run printf RESTORED. Answer with its output.',
                         tool_choice={'type':'shell'},tools=[{'type':'shell'}],max_tool_calls=1,
                         reasoning={'effort':'none'},temperature=0,max_output_tokens=220,store=False)
            err=query('shell_without_asset','POST','/v1/responses',options,expected=503)
            assert err['error']['param']=='tools[0].environment'
        finally:
            relocated.rename(worker)
        restored=query('restored','GET','/v1/capabilities')
        assert restored['responses']['shell']==before['responses']['shell']
        answer=query('restored_execution','POST','/v1/responses',options)
        result=next(i for i in answer['output'] if i['type']=='shell_call_output')
        assert answer['status']=='completed' and result['output']==[
            {'stdout':'RESTORED','stderr':'','outcome':{'type':'exit','exit_code':0}}]
        assert (owner/'exe').samefile(engine) and driver.journal.process_start(int(owner.name))==birth
        return dict(pid=int(owner.name),start_ticks=birth,asset_sha256=driver.sha(worker),
                    fixture_manifest=driver.sha(engine.parent/'manifest.json'),case_count=len(wire))
    finally:
        (dest/'wire.json.gz').write_bytes(gzip.compress(json.dumps(wire,ensure_ascii=False).encode(),mtime=0))

driver.run=run
if __name__ == '__main__':
    index = sys.argv.index('--out') + 1
    sys.argv[index] = str(Path(sys.argv[index]).resolve())
    driver.main()
