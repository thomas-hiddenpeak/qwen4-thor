"""Reproduce an interrupted Chat receipt on Thor using recorded, offline SDK transports."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path.cwd()
SOURCE = ROOT/'tools/examples/response_project_receipt.py'
HERE = ROOT/'docs/evidence/serve-chat-lookup-errors-20261221'
fixture = runpy.run_path(str(HERE/'matrix.py'))
current = fixture['lookup']
CHANGES = ('same','decimal','metadata','usage','details','tier','report','charges')
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def module(path):
    if path=='current':
        return current
    spec = importlib.util.spec_from_file_location('previous_lookup',path)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    assert previous._CHAT_FORMAT=='chat-release-v4'
    return previous


def sample(typed,change):
    rec = fixture['sample'](typed,'late')
    rec.wire['tool-first'] = rec.wire['tool-lookup']
    for step in ('answer-first','answer-lookup'):
        reply = json.loads(rec.wire[step])
        if change in ('charges','report'):
            report = dict(type='error',code='unavailable',message='local fixture detail')
            reply.update(moderation=dict(input=report.copy(),output=report.copy()),
                         q4t_moderation_usage=dict(input_tokens=1,output_tokens=1,model_steps=1))
        if step=='answer-lookup':
            counts = reply['usage']
            if change=='usage':
                counts['completion_tokens'] += 1
                counts['total_tokens'] += 1
            if change=='details':
                counts['completion_tokens_details'] = dict(text_tokens=1)
            if change=='tier':
                reply['service_tier'] = 'flex'
            if change=='report':
                reply['moderation']['input']['message'] = 'different detail'
            if change=='charges':
                reply['q4t_moderation_usage']['input_tokens'] += 1
            if change=='decimal':
                reply['usage'] = {k:float(v) for k,v in counts.items()}
            if change=='metadata':
                reply['metadata'] = dict(topic='updated')
        rec.wire[step] = json.dumps(reply)
    return rec


def interrupted(writer, directory, kind, change):
    lib = module(writer)
    rec = sample(kind=='typed',change)
    op = Path(directory)
    save = lib._save

    def publish(path,value):
        if path.name=='final':
            intent = lib._load(op/'intent')
            assert rec.calls==[('tool-first',intent['call']['key']),('answer-first',intent['answer_key'])]
            assert (op/'answer-tip').is_file() and not path.exists()
            print(json.dumps([k for k,_ in rec.calls]),flush=True)
            os._exit(73)
        save(path,value)

    lib._save = publish
    lib.ChatReleaseLookup(op,rec.api,**rec.options).start(capabilities=rec.caps)
    raise AssertionError('missed interruption')


def attempt(reader, directory, kind, change, restore):
    rec = sample(kind=='typed',change)
    op = Path(directory)
    if restore=='yes':
        rec.wire['answer-lookup'] = rec.wire['answer-first']
    if reader=='async':
        result = asyncio.run(fixture['python_peer'](rec,op,'resume',True))
    else:
        lib = module(reader)
        job = lib.ChatReleaseLookup(op,rec.api,**rec.options)
        try:
            proof = job.resume(capabilities=rec.caps)
            assert job.resume(capabilities=None)==proof
            code = proof['publication_revision']
        except Exception as error:
            code = lib.release_lookup_error_code(error)
            if code is None:
                raise
        result = dict(result=code,methods=rec.calls,version=lib._CHAT_FORMAT)
    print(json.dumps(result))


def exercise(sdk,previous,changed,typed,change,index):
    kind = 'typed' if typed else 'plain'
    rec = sample(typed,change)
    revision = 794 if typed else 792
    writer = 'current' if changed else previous
    version = 'chat-release-v5' if changed else 'chat-release-v4'
    with TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, fixture['watch'](rec.options['record']) as poll:
        op = Path(tmp)/'operation'
        cmd = ['-IB',__file__]
        cut = subprocess.run([sys.executable,*cmd,'write',writer,op,kind,change],
                             stdout=subprocess.PIPE,timeout=15)
        assert cut.returncode==73 and poll()==[32,16]
        intent = current._load(op/'intent')
        assert intent['version']==version and not (op/'final').exists()
        before = {p.name:p.read_bytes() for p in op.iterdir()}
        assert b'local fixture detail' not in before['answer-history']
        assert set(before)=={'intent','claim','result','received','answer-history','answer-tip'}

        def resume(version,restore=False,reopen=False):
            if version.startswith('node-'):
                if restore:
                    rec.wire['answer-lookup'] = rec.wire['answer-first']
                packet = dict(directory=str(op),settings=rec.options,caps=rec.caps,turn='resume',
                              wire=rec.wire,requests=rec.requests)
                output = subprocess.check_output(['node',HERE/'peer.mjs',sdk[version]],
                                                 input=json.dumps(packet).encode(),timeout=20)
            else:
                runtime,reader = ((sdk[version],'async') if version.startswith('python-') else
                                  (sys.executable,previous if version=='old' else 'current'))
                output = subprocess.check_output([runtime,*cmd,'resume',reader,op,kind,change,
                                                   'yes' if restore else 'no'],timeout=20)
            data = json.loads(output)
            if version in VERSIONS:
                assert data['version']==version.split('-')[1]
            assert data['methods']==([] if reopen else [['answer-lookup',intent['answer_key']]]),data
            assert not poll()
            now = {p.name:p.read_bytes() for p in op.iterdir()}
            assert all(now[k]==v for k,v in before.items())
            if data['result']==revision:
                assert set(now)==set(before)|{'final'}
                proof = current._load(op/'final')['answer']
                assert proof['sha256']==rec.options['sha256'] and proof['publication_revision']==revision
            else:
                assert before==now
            return dict(client=version,result=data['result'],requests=len(data['methods']),reads=0)

        steps = [resume(VERSIONS[index%6] if changed else 'old')]
        if changed and change not in ('same','decimal','metadata'):
            assert steps[0]['result']=='lookup_unresolved',steps
            steps.append(resume(VERSIONS[(index+3)%6],restore=True))
        assert steps[-1]['result']==revision,steps
        steps.append(resume('current' if changed else 'old',reopen=True))
        assert steps[-1]['result']==revision
        return dict(writer=version,kind=kind,change=change,reads=1,sent=json.loads(cut.stdout),
                    exit=cut.returncode,steps=steps)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    action,*args = sys.argv[1:]
    if action=='write':
        interrupted(*args)
    elif action=='resume':
        attempt(*args)
    else:
        assert action in ('old','new')
        sdk,previous,out = map(Path,args)
        plan = json.loads(sdk.read_bytes())
        result = []
        for typed in (False,True):
            for change in CHANGES:
                result.append(exercise(plan,str(previous),action=='new',typed,change,len(result)))
        out.write_text(json.dumps(result,indent=2)+'\n')
