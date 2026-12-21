"""Replay Chat decisions between the native client, AsyncOpenAI and Node."""
import asyncio
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = ROOT/'docs/evidence/serve-chat-lookup-errors-20261221'
spec = importlib.util.spec_from_file_location('source', HERE/'matrix.py')
source = importlib.util.module_from_spec(spec)
spec.loader.exec_module(source)
lookup = source.lookup
CASES = ('refusal', 'empty-refusal', 'length', 'filter', 'partial-call',
         'recover-refusal', 'malformed', 'remote')


def data(structured, case):
    rec = source.sample(structured, 'empty')
    if case == 'remote':
        return rec
    rows = [json.loads(s[6:]) for s in rec.wire['tool-lookup'].split('\r\n\r\n')[:-2]]
    assert len(rows) == 4 and rows[-1]['usage'] and not rows[-1]['choices']
    delta = rows[1]['choices'][0]
    finish = 'stop'
    if 'refusal' in case:
        delta['delta'] = {'refusal': '' if case == 'empty-refusal' else 'fixture service detail'}
    elif case == 'partial-call':
        delta['delta']['tool_calls'][0]['function']['arguments'] = '{'
        finish = 'length'
    else:
        delta['delta'] = {'content':'partial'}
        if case != 'malformed':
            finish = 'length' if case == 'length' else 'content_filter'
    rows[-2]['choices'][0]['finish_reason'] = finish
    stream = ''.join('data: '+json.dumps(s)+'\r\n\r\n' for s in rows)+'data: [DONE]\r\n\r\n'
    rec.wire['tool-lookup'] = stream
    rec.wire['tool-first'] = stream.split('data: [DONE]')[0] if case == 'recover-refusal' else stream
    return rec


async def pair(node, asynchronous, structured, node_first, case):
    rec = data(structured, case)
    trace = {}
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, source.watch(rec.options['record']) as poll:
        op = Path(tmp)/'query'
        for label in (['start','resume','reopen'] if case == 'recover-refusal' else ['start','resume']):
            start = label == 'start'
            turn = 'start' if start else 'resume'
            if node_first == (label != 'resume'):
                request = dict(directory=str(op),settings=rec.options,caps=rec.caps,turn=turn,
                               wire=rec.wire,requests=rec.requests)
                wire = subprocess.run(['node',HERE/'peer.mjs',node],input=json.dumps(request),
                                      stdout=subprocess.PIPE,text=True,check=True,timeout=20)
                step = json.loads(wire.stdout)
            else:
                step = await source.python_peer(rec,op,turn,asynchronous)
            reads = poll()
            intent = lookup._load(op/'intent')
            if start:
                original = intent
            assert original == intent and intent['version'] == 'chat-release-v4'
            assert all(k == intent['call']['key'] if name.startswith('tool')
                       else k == intent['answer_key'] for name,k in step['methods'])
            step['methods'] = [name for name,_ in step['methods']]
            end = (op/'call-end').exists()
            if end:
                assert (op/'result').exists()
                for name in ('call-end','result'):
                    assert b'fixture service detail' not in (op/name).read_bytes()
            current = {p.name:p.read_bytes() for p in op.iterdir()}
            if not start and saved:
                assert current == previous
            previous, saved = current, end
            trace[label] = dict(step,reads=reads,decision=end,claim=(op/'claim').exists(),
                                final=(op/'final').exists())
    return trace


async def exercise(i, node):
    groups = {}
    for structured in (False, True):
        for asynchronous in (False, True):
            node_first = bool(i//2) != asynchronous
            mode = 'async' if asynchronous else 'sync'
            key = '/'.join(('node-'+mode if node_first else mode+'-node','json' if structured else 'text'))
            groups[key] = {case:await pair(node,asynchronous,structured,node_first,case) for case in CASES}
    print(json.dumps(groups))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    if sys.argv[1]=='--run':
        asyncio.run(exercise(int(sys.argv[2]),sys.argv[3]))
    else:
        sdk = json.loads(Path(sys.argv[1]).read_bytes())
        results = {}
        for i, version in enumerate(('2.8.1','2.33.0','3.42.1','3.55.1')):
            name = 'python-'+version
            node = ('node-6.34.0','node-7.47.0')[i%2]
            proc = subprocess.run([sdk[name],'-IB',__file__,'--run',str(i),sdk[node]],
                                  stdout=subprocess.PIPE,text=True,check=True,timeout=160)
            results[name] = json.loads(proc.stdout)
            print(name,node,len(results[name])*len(CASES),flush=True)
        with Path(sys.argv[2]).open('xb') as output:
            output.write(gzip.compress(json.dumps(results,sort_keys=True).encode(),mtime=0))
