"""Thor. Exercise the shared store and real project read, with in-memory SDK transport."""
import asyncio
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
ORIGIN = ROOT/'docs/evidence/serve-project-terminal-loss-20261221'
spec = importlib.util.spec_from_file_location('recorded', ORIGIN/'matrix.py')
original = importlib.util.module_from_spec(spec)
spec.loader.exec_module(original)
lookup = original.lookup
PYTHON = ('2.8.1','2.33.0','3.42.1','3.55.1')
NODE = ('6.34.0','7.47.0')


async def exercise(node, asynchronous, beta, structured, node_first):
    f = original.sample(beta, structured, 'same')
    steps = {}
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, original.watch(f['settings']['record']) as poll:
        op = Path(tmp)/'operation'
        f['directory'] = str(op)

        async def invoke(tag, start=False):
            f['turn'] = 'start' if start else 'resume'
            if not start:
                f['answer']['metadata'] = lookup._load(op/'result')['answer']['body']['metadata']
            if node_first == start:
                peer = subprocess.run(['node',ORIGIN/'peer.mjs',node],input=json.dumps(f),
                                      stdout=subprocess.PIPE,text=True,timeout=20,check=True)
                step = json.loads(peer.stdout)
            else:
                step = await original.python_peer(f, asynchronous)
            reads = poll()
            assert reads == ([32,16] if start else []), (reads,tag)
            steps[tag] = dict(step,reads=reads,final=(op/'final').exists())

        await invoke('start',True)
        intent = lookup._load(op/'intent')
        assert intent['version']=='responses-release-v5'
        claim = lookup._load(op/'claim')
        assert claim['response_id']==f['call']['id']
        assert lookup._load(op/'answer-id')['id']==f['answer']['id']
        # Inject an authentic polling-record format into this disposable
        # task. The genuine queued -> GET path is exercised in unit tests.
        path = op/'call-id'
        pin = dict(id=claim['response_id'],operation=lookup.store.digest(intent['call']))
        assert not path.exists()
        for stage in ('stream','offline'):
            for name, value in [('id',dict(pin,id='resp_other')), ('operation',dict(pin,operation='f'*64))]:
                lookup._save(path,value)
                saved = {x.name:x.read_bytes() for x in op.iterdir()}
                await invoke(stage+'-'+name)
                for k,v in saved.items():
                    assert (op/k).read_bytes()==v, k
                if steps[stage+'-'+name]['result']=='lookup_unresolved':
                    assert set(saved)=={x.name for x in op.iterdir()}
                elif stage=='stream' and (op/'final').exists():
                    # On the old reader, keep its invalid proof separately.
                    # Re-exercise the same interrupted snapshot for each fault.
                    (op/'final').rename(Path(tmp)/('unexpected-'+name))
                path.rename(Path(tmp)/(stage+'-'+name))
            lookup._save(path,pin)
            await invoke(stage+'-match')
            assert lookup._load(op/'final')['answer']['previous_response_id']==pin['id']
            path.rename(Path(tmp)/(stage+'-match'))
        await invoke('no-pin')
    return steps


async def run(index,node):
    results = {}
    for beta in (False,True):
        for asynchronous in (False,True):
            node_first = bool(index%2) != asynchronous
            structured = bool(index//2) != beta
            mode = 'async' if asynchronous else 'sync'
            key = '/'.join(('node-'+mode if node_first else mode+'-node',
                            'beta' if beta else 'ordinary', 'json' if structured else 'text'))
            results[key] = await exercise(node,asynchronous,beta,structured,node_first)
    print(json.dumps(results))


def collect(plan,out):
    sdk = json.loads(plan.read_bytes())
    results = {}
    for i,v in enumerate(PYTHON):
        name = 'python-'+v
        node = 'node-'+NODE[i%2]
        proc = subprocess.run([sdk[name],'-IB',__file__,'--run',str(i),sdk[node]],
                              stdout=subprocess.PIPE,text=True,check=True,timeout=140)
        results[name] = json.loads(proc.stdout)
        print(name,node,len(results[name]),flush=True)
    with out.open('xb') as f:
        f.write(gzip.compress(json.dumps(results,sort_keys=True).encode(),mtime=0))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    if sys.argv[1]=='--run':
        asyncio.run(run(int(sys.argv[2]),sys.argv[3]))
    else:
        collect(*map(Path,sys.argv[1:]))
