"""Exercise answer polling state across a cut stream, restart and offline proof."""
import asyncio
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = ROOT/'docs/evidence/serve-project-terminal-loss-20261221'
spec = importlib.util.spec_from_file_location('source', HERE/'matrix.py')
source = importlib.util.module_from_spec(spec)
spec.loader.exec_module(source)
lookup = source.lookup


async def exercise(node, asynchronous, beta, structured, node_first):
    f = source.sample(beta,structured,'same')
    trace = {}
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, source.watch(f['settings']['record']) as poll:
        directory = Path(tmp)/'query'
        f['directory'] = str(directory)
        final, pin = directory/'final', directory/'answer-id'

        async def invoke(name):
            first = name=='start'
            f['turn'] = 'start' if first else 'resume'
            if not first:
                f['answer']['metadata'] = lookup._load(directory/'result')['answer']['body']['metadata']
            if node_first==first:
                proc = subprocess.run(['node',HERE/'peer.mjs',node],input=json.dumps(f),
                                      stdout=subprocess.PIPE,text=True,timeout=20,check=True)
                step = json.loads(proc.stdout)
            else:
                step = await source.python_peer(f,asynchronous)
            opened = poll()
            assert opened==([32,16] if first else [])
            trace[name] = dict(step,reads=opened,final=final.exists())

        await invoke('start')
        valid = lookup._load(pin)
        assert valid['id']==f['answer']['id']
        assert lookup._load(directory/'intent')['version']=='responses-release-v5'
        pin.rename(Path(tmp)/'original')
        original = {p.name:p.read_bytes() for p in directory.iterdir()}
        for label, value in [('null',None),('different','resp_other')]:
            lookup._save(pin,dict(valid,id=value))
            saved = pin.read_bytes()
            await invoke(label)
            assert saved==pin.read_bytes()
            # The old reader can publish a proof yet reject the immediate
            # offline reopen in both peers. Keep that proof outside the task.
            if final.exists():
                assert lookup._load(final)['answer']['response_id']==valid['id']
                final.rename(Path(tmp)/('unexpected-'+label))
            pin.rename(Path(tmp)/('bad-'+label))
            assert {p.name:p.read_bytes() for p in directory.iterdir()}==original

        # Review follow-up on the candidate. Simulate interrupted publication
        # with a validly shaped ID that disagrees with the stored stream.
        tip, pending = directory/'answer-tip', directory/'answer-tip.next'
        tip.rename(pending)
        lookup._save(pin,dict(valid,id='resp_other'))
        snapshot = {p.name:p.read_bytes() for p in directory.iterdir()}
        await invoke('pending-conflict')
        assert {p.name:p.read_bytes() for p in directory.iterdir()}==snapshot
        (Path(tmp)/'original').replace(pin)
        await invoke('pending-correct')
        assert not pending.exists() and tip.read_bytes()==original['answer-tip']
        assert final.exists()
        final.rename(Path(tmp)/'verified-final')
        pin.rename(Path(tmp)/'original')
        assert {p.name:p.read_bytes() for p in directory.iterdir()}==original

        # Preserve the independent missing-file comparison on both versions.
        await invoke('missing')
        assert pin.read_bytes()==(Path(tmp)/'original').read_bytes()
        assert final.exists()
        final_bytes = final.read_bytes()
        assert final_bytes==(Path(tmp)/'verified-final').read_bytes()
        pin.rename(Path(tmp)/'recovered')
        lookup._save(pin,dict(valid,id=None))
        await invoke('offline-null')
        (Path(tmp)/'recovered').replace(pin)
        await invoke('offline-correct')
        assert final.read_bytes()==final_bytes
    return trace


async def run(i,node):
    rows = {}
    for beta in (False,True):
        for asynchronous in (False,True):
            node_first = bool(i%2) != asynchronous
            structured = bool(i//2) != beta
            mode = 'async' if asynchronous else 'sync'
            key = '/'.join(('node-'+mode if node_first else mode+'-node',
                            'beta' if beta else 'ordinary','json' if structured else 'text'))
            rows[key] = await exercise(node,asynchronous,beta,structured,node_first)
    print(json.dumps(rows))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    if sys.argv[1]=='--run':
        asyncio.run(run(int(sys.argv[2]),sys.argv[3]))
    else:
        sdk = json.loads(Path(sys.argv[1]).read_bytes())
        results = {}
        for i, version in enumerate(('2.8.1','2.33.0','3.42.1','3.55.1')):
            name = 'python-'+version
            node = ('node-6.34.0','node-7.47.0')[i%2]
            proc = subprocess.run([sdk[name],'-IB',__file__,'--run',str(i),sdk[node]],
                                  stdout=subprocess.PIPE,text=True,check=True,timeout=120)
            results[name] = json.loads(proc.stdout)
            print(name,node,len(results[name]),flush=True)
        with Path(sys.argv[2]).open('xb') as file:
            file.write(gzip.compress(json.dumps(results,sort_keys=True).encode(),mtime=0))
