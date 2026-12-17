"""Check the pinned SDK outcomes and the exact client archive inputs offline."""
from collections import Counter
from pathlib import Path
from hashlib import sha256
import gzip
import json
import sys

here=Path(__file__).resolve().parent
root=here.parents[2]
sys.path[:0]=[str(here),str(root)]
from cases import cases
from tools.ci.client_handoff import FILES


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)


def check(data):
    previous=read(here.parent/'serve-reader-implicit-arguments-20261217/readback.json')
    new=read(here/'readback.json')
    assert previous['final_archive_sha256']==new['previous_archive_sha256']!=new['final_archive_sha256']
    assert new['files']=={k:sha256((root/k).read_bytes()).hexdigest() for k in FILES}
    assert [k for k in FILES if previous['files'][k]!=new['files'][k]]==new['changed']==list(FILES[-3:])
    assert 'Ran 206 tests' in data['tests']['py'] and data['tests']['py'].strip().endswith('OK')
    assert all(marker in data['tests']['mjs'] for marker in ['# pass 198\n','# fail 0\n','# skipped 0\n'])
    source=cases()
    assert data['wire']==sha256(json.dumps(source,sort_keys=True).encode()).hexdigest()
    rows=source['rows']
    assert len({r['name'] for r in rows})==len(rows)==40
    assert Counter(r['status'] for r in rows)=={200:30,409:6,503:3,0:1}
    assert Counter(r['expect'] for r in rows)['protocol']==15
    assert Counter(r['expect'] for r in rows)['ok']==15
    sdks={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert data['clients'].keys()==sdks
    nodes={k for k in sdks if k.startswith('node')}
    assert data['initial'].keys()==nodes
    assert data['types'].splitlines()==['Version 5.9.3']+[k+' PASS' for k in sorted(nodes)]
    total=0
    for sdk,results in data['clients'].items():
        if sdk in nodes:
            assert 'include%5B%5D=file_search_call.results&include%5B%5D=web_search_call.results' in data['initial'][sdk]
            assert '/items?include%5B%5D=web_search_call.results' in data['initial'][sdk]
        assert results.keys()==({'node'} if sdk in nodes else {'sync','async'})
        for outcomes in results.values():
            assert outcomes==[[r['name'],r['expect'],1] for r in rows]
            total+=len(outcomes)
    assert total==400


if __name__=='__main__':
    check(read(here/'results.json.gz'))
    print('PASS 4 keyed writes, 6 SDKs, 400 simulated POSTs, 404 reader tests, 2 TypeScript clients')
