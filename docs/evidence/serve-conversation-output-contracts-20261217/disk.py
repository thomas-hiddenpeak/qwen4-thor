"""Run in scratch storage with a second native process for each reopen."""
import json, shutil, subprocess, sys, tempfile
from contextlib import contextmanager
from pathlib import Path

here = Path(__file__).resolve().parent
work = here.parents[2] / 'build' / here.name
mode = sys.argv[1]
assert mode in ('before', 'after', 'repair')
records = []
call_id = 'call_lookup'
tool = dict(type='namespace', name='project', description='Look up records',
            tools=[dict(type='function', name='lookup', output_schema=dict(
                type='array', items=dict(type='integer', minimum=0), minItems=1))])
request = dict(input='query', reasoning=dict(effort='none'), tools=[tool])
root = '/v1/conversations'
key = 'client-op-a'
bad = dict(type='function_call_output', id='fco_first', call_id=call_id, output='"wrong"')
good = dict(bad, output='[792]')
message = dict(role='user', content='continue')

@contextmanager
def session(path):
    exe = work / ('before' if mode == 'before' else 'after')
    child = subprocess.Popen([exe, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def run(name, op, path='', **args):
        print(json.dumps(dict(op=op, path=path, **args)), file=child.stdin, flush=True)
        reply = json.loads(child.stdout.readline())
        value = reply.get('value') or {}
        result = dict(name=name, status=reply['status'], code=reply['code'], param=value.get('param',''))
        if op == 'read' and not reply['code']:
            result.update(revision=value['revision'])
        if op == 'GET' and path.endswith('/items') and not reply['code']:
            result['count'] = len(value['data'])
        records.append(result)
        print(result, reply['message'], flush=True)
        return value
    try:
        yield run
    finally:
        child.stdin.close()
        assert child.wait(timeout=8) == 0
        child.stdout.close()

def resume(run, name, ident):
    run(name,'resume',body=dict(request,conversation=ident,input='read the number'))

if mode == 'repair':
    seed = json.loads((work/'before-store.json').read_bytes())
    path = Path(tempfile.mkdtemp(prefix='repair-', dir=work))/'objects'
    shutil.copytree(seed['path'], path)
    ident = seed['id']
    items = root+'/'+ident+'/items'
    with session(path) as run:
        run('old-list','GET',items)
        resume(run,'old-resume',ident)
        other = run('unrelated','POST',items,body=dict(items=[message]))
        run('drop-unrelated','DELETE',items+'/'+other['first_id'])
        run('remove','DELETE',items+'/fco_first')
        run('replace','POST',items,body=dict(items=[dict(good,id='fco_fixed')]))
        resume(run,'corrected-resume',ident)
else:
    path = Path(tempfile.mkdtemp(prefix=mode+'-', dir=work))/'objects'
    with session(path) as run:
        call = run('emit','emit',body=request)['output'][0]
        ref = dict(type='item_reference',id=call['id'])
        ident = run('create','POST',root,body=dict(items=[ref]))['id']
        items = root+'/'+ident+'/items'
        run('initial','read',id=ident)
        run('append','POST',items,key=key,body=dict(items=[bad]))
        run('receipt','POST',items,key=key,body=dict(items=[bad],q4t_replay_only=True))
    (work/(mode+'-store.json')).write_text(json.dumps(dict(path=str(path),id=ident)))
    with session(path) as run:
        run('reopen','read',id=ident)
        run('item','read',id=bad['id'],item=True)
        run('list','GET',items)
        run('other','GET',items,scope='client:other')
        if mode=='before':
            resume(run,'resume',ident)
        else:
            run('retry','POST',items,key=key,body=dict(items=[good]))
            run('replay','POST',items,key=key,body=dict(items=[good],q4t_replay_only=True))
            run('after-replay','read',id=ident)
            run('after-list','GET',items)
            resume(run,'resume',ident)
(work/(mode+'.json')).write_text(json.dumps(records,indent=2)+'\n')
