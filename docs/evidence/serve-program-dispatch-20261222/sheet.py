"""Reuse the private L2 capture with exact byte checks. Emit only fixed observations and checksums."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import gzip
import json
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent/'serve-program-sheets-20261220'/'https.json.gz'
PREV = HERE.parent/'serve-parent-history-20261222'
TAGS = runpy.run_path(str(HERE/'collect.py'))['TAGS']


def signatures():
    rows = json.loads(gzip.decompress(ORIGINAL.read_bytes()))[0]['business']['requests']
    return {key:{field:next(t[field] for t in rows if t['name']==key) for field in ('request','reply')}
            for key in ('first','second','stored','replay')}


def check(data):
    assert data.keys()=={'new','old','signatures'} and data['signatures']==signatures()
    count = json.loads((HERE.parent/'serve-combined-delivery-20261217'/'issued.json').read_bytes())['declared_methods']
    assert count==219
    for side in ('old','new'):
        assert data[side].keys()==set(TAGS)
        for tag,record in data[side].items():
            modes = {'node'} if tag.startswith('node') else {'sync','asynchronous'}
            assert record.keys()==modes|{'tag'} and record['tag']==tag
            for mode in modes:
                assert record[mode]==dict(first='release.csv',second='ack' if side=='new' else 'missing',
                                          stored=count,replay=count)


def run(sdk,root,private):
    pins = signatures()
    rows = {}
    for name,record in pins.items():
        body,raw = [(private/(name+'.'+ext)).read_bytes() for ext in ('request','wire')]
        assert sha256(body).hexdigest()==record['request'] and sha256(raw).hexdigest()==record['reply']
        rows[name] = [json.loads(body),raw.decode()]
    first = json.loads(rows['first'][1])
    second = json.loads(rows['second'][1])
    before = [dict(role='user',content=rows['first'][0]['input']),*first['output']]
    after = before+rows['second'][0]['input']+second['output']
    assert after+rows['stored'][0]['input']==rows['replay'][0]['input']
    assert not rows['replay'][0]['store']
    history = dict(first=None,second=dict(inherited=dict(previous_response_id=first['id'],items=before)),
                   stored=dict(inherited=dict(previous_response_id=second['id'],items=after)),replay=None)
    data = dict(signatures=pins)
    for side,folder in (('old',PREV),('new',HERE)):
        record = json.loads((folder/'readback.json').read_bytes())
        archive = root/(side+'-q4t-chat-responses-handoff.tar.gz')
        assert sha256(archive.read_bytes()).hexdigest()==record['final_archive_sha256']
        for path,digest in record['files'].items():
            assert sha256((root/side/path).read_bytes()).hexdigest()==digest
        if side=='new':
            proof = dict(request=rows['first'][0],response_id=first['id'],response=first)
            for key in ('second','stored','replay'):
                history[key] = dict(history[key] or {},program_dispatches=[proof])
        payload = json.dumps([rows,history,side=='new']).encode()

        def probe(tag):
            cmd = [sdk[tag],'-IB',HERE/'sheet_read.py',root/side] if tag.startswith('python-') else [
                'node',HERE/'sheet_read.mjs',root/side,sdk[tag]]
            record = json.loads(subprocess.check_output(cmd,input=payload,timeout=45))
            assert record['tag']==tag
            return tag,record

        with ThreadPoolExecutor(3) as pool:
            data[side] = dict(pool.map(probe,TAGS))
    check(data)
    return data


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    sdk,root,private,out = map(Path,sys.argv[1:])
    result = run(json.loads(sdk.read_bytes()),root,private)
    out.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print('verified four wire records through ten SDK modes per package')
