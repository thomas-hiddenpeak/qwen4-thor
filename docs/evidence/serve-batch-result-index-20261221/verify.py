"""Reconstruct expected byte references independently and compare both client implementations."""
from base64 import b64encode
from copy import deepcopy
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-sdk-batch-receipts-20261218'
sys.path[:0] = [str(HERE),str(ROOT)]
from cases import fixtures, digest
from tools.serve_responses.batch_results import index_batch_results


def expected(case):
    order = [json.loads(line)['custom_id'] for line in case['input_bytes'].splitlines()]
    job = case['batch']
    rows = {}
    for source in case['files']:
        info, data = source['file'], source['chunks']
        lane = 'output' if info['id']==job['output_file_id'] else 'error'
        offset = 0
        for raw in data.splitlines(keepends=True):
            entry = json.loads(raw)
            response = entry['response'] or {}
            body = response.get('body',{})
            custom = entry['custom_id']
            assert custom not in rows
            rows[custom] = dict(index=order.index(custom),custom_id=custom,id=entry['id'],
                batch_id=case['batch_id'],batch_status=job['status'],file_id=info['id'],
                lane=lane,offset=offset,bytes=len(raw),sha256=digest(raw),
                request_id=response.get('request_id'),status_code=response.get('status_code'),
                response_status=body.get('status'),error_code=(body.get('error') or entry['error'] or {}).get('code'))
            offset += len(raw)
        assert offset==info['bytes']
    assert set(order)==set(rows)
    return [rows[k] for k in order]


def python(rows):
    def pieces(data):
        for start in range(0,len(data),37):
            yield data[start:start+37]
    def index(case, feed):
        options = deepcopy(case)
        options['input_bytes'] = feed(options['input_bytes'])
        for file in options['files']:
            file['chunks'] = feed(file['chunks'])
        try:
            return index_batch_results(**options)
        except ValueError:
            return None
    return {k:[index(v,bytes),index(v,pieces)] for k,v in rows.items()}


def node(rows):
    data = json.dumps(rows,default=lambda b:b64encode(b).decode('ascii')).encode()
    return json.loads(subprocess.check_output(['node',HERE/'read.mjs'],input=data,timeout=30))


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def verify(observed, ok, bad):
    assert len(ok)==26 and len(bad)==82 and not set(ok).intersection(bad)
    assert set(observed)=={'python','node','lookup'}
    before = read(HERE/'initial.json.gz')
    for lang in ('python','node'):
        values = observed[lang]
        old = before[lang]
        assert set(old)==set(ok)|set(bad)
        assert sum(r is None for key in ok for r in old[key])==6
        assert sum(r is not None for key in bad for r in old[key])==52
        assert set(values)==set(ok)|set(bad)
        for name,case in ok.items():
            assert values[name]==[expected(case)]*2,(lang,name)
        for name in bad:
            assert values[name]==[None,None],(lang,name)
    result = observed['python']
    def statuses(key):
        return [(r['status_code'],r['response_status'],r['error_code']) for r in result[key][0]]
    assert statuses('chat')==[(200,None,None),(502,None,'structured_output_incomplete')]
    assert statuses('cancel')==[(200,'cancelled',None)]
    assert statuses('inner-failed')==[(200,'failed','server_error')]
    assert statuses('embedding-cancel')==[(409,None,'explicit_cancel')]
    assert statuses('row-error')[1]==(None,None,'batch_cancelled')
    assert [code for code,_,_ in statuses('program')]==[400,200,400,200,200]
    lookup = observed['lookup']
    assert lookup==read(PREV/'results.json.gz')['new']
    assert len(lookup)==6 and sum(len(rows) for item in lookup.values()
                                  for k,rows in item.items() if k!='version')==1150
    print('Batch index: 104 accepted, 328 rejected, 1150 unchanged SDK lookup results')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    ok,bad = fixtures()
    rows = {**ok,**bad}
    if len(sys.argv)==3:
        folder,lookup = map(Path,sys.argv[1:])
        result = dict(python=python(rows),node=node(rows),lookup={
            f.stem:json.loads(f.read_bytes()) for f in lookup.glob('*.json')})
        verify(result,ok,bad)
        (folder/'observations.json.gz').write_bytes(gzip.compress(
            json.dumps(result,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    else:
        assert len(sys.argv)==1
        result = read(HERE/'observations.json.gz')
        verify(result,ok,bad)
        assert python(rows)==result['python']
