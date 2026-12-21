"""Offline SDK reads of Thor resources and stored SSE cuts."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def cases(result):
    received = {r['name']:r for r in result['requests']}
    rows = {}
    for label in ('modern','preview'):
        request = received[label]['request']
        saved = received[label+'-stored']['response']
        cut = received[label+'-disconnect']['events']
        full = cut + received[label+'-resume']['events']
        for mode in ('get','stream','lookup','numeric'):
            frames = (full[len(cut):] if mode=='numeric' else
                      full[:-1] if mode=='lookup' else full)
            for conflict in (False,True):
                selected = deepcopy(frames)
                resource = deepcopy(saved)
                change = {'actions':[]} if label=='modern' else {'action':dict(type='move',x=320,y=1)}
                if conflict:
                    if mode=='get':
                        resource['output'][0].update(change)
                    else:
                        changed, = (e['item'] for e in selected if e['type']=='response.output_item.done')
                        changed.update(change)
                wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in selected)
                key = label+'/'+mode+('/conflict' if conflict else '/real')
                rows[key] = dict(rid=saved['id'],after=len(cut)-1 if mode=='numeric' else None,
                                 beta=label=='preview',mode=mode,body=request,calls=[],
                                 saved=json.dumps(resource),wire=wire)
        if label=='preview':
            rows['preview/resume-guard/guard'] = dict(rows['preview/numeric/real'],mode='guard')
        for source in ('answer','replay'):
            original = received[label+'-answer']
            response = received[label+'-'+source]['response']
            rows[label+'/'+source+'/real'] = dict(
                rid=response['id'], after=None, beta=label=='preview',
                mode='get' if source=='answer' else 'key-json',
                body=original['request'],calls=[],saved=json.dumps(response),wire='')
    return rows


if __name__ == '__main__':
    sdk_path, evidence, work = map(Path,sys.argv[1:])
    sdk = json.loads(sdk_path.read_bytes())
    prior = evidence/'serve-computer-actions-20261221'
    proof = json.loads((prior/'readback.json').read_bytes())
    result = json.loads((work/'device/result.json').read_bytes())
    assert sha256((work/'new.tar.gz').read_bytes()).hexdigest()==proof['final_archive_sha256']==result['client']
    for path,h in proof['files'].items():
        assert sha256((work/'new'/path).read_bytes()).hexdigest()==h
    data = json.dumps(cases(result)).encode()

    def execute(tag):
        cmd = ([sdk[tag],'-IB',Path(__file__).with_name('read.py'),work/'new'] if tag.startswith('python-') else
               ['node',Path(__file__).with_name('read.mjs'),work/'new',sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=data,timeout=60))

    with ThreadPoolExecutor(3) as pool:
        answers = dict(zip(TAGS,pool.map(execute,TAGS)))
    with (work/'sdk.json.gz').open('xb') as out:
        out.write(gzip.compress(json.dumps(answers).encode(),mtime=0))
