"""Verify the package, the original HTTP results, and isolated migration evidence."""
from hashlib import sha256
import gzip,json,sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(ROOT)]
from tools.ci.client_handoff import FILES
from tools.project_tasks import engine,migration,store
from cases import cases


def read(name):
    blob=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(blob) if str(name).endswith('.gz') else blob)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def check(results):
    assert set(results)=={'python','node-6.34.0','node-7.47.0'}
    inputs=cases()
    assert len(inputs)==28
    for rows in results.values():
        assert len(rows)==len(inputs)
        for row,item in zip(rows,inputs,strict=True):
            assert row['name']==item['label'] and row['calls']==['GET']
            outcome='42' if item['label'].endswith('-exact') else 'missing' if item['status']==404 else 'invalid'
            assert row['outcome']==outcome


def main():
    meta=read('readback.json')
    prev=read('../serve-agent-result-readers-20261216/readback.json')
    assert meta['previous_archive_sha256']==prev['final_archive_sha256']
    assert meta['files']=={k:sha(ROOT/k) for k in FILES}
    assert meta['changed']==[k for k in FILES if prev['files'][k]!=meta['files'][k]]==[FILES[1],FILES[3]]
    d=read('thor.json')
    assert d['arch']=='aarch64' and 'Thor' in d['model'] and not d['model_starts']
    assert d['standalone']==meta['final_archive_sha256'] and d['isolated_sqlite']
    assert d['reader_digest']==store.digest(engine.sources())
    assert read('../serve-http-framing-20261216/thor.json')['reader_digest']==d['writer']
    release=read(ROOT/migration.REGISTRY)['releases'][-1]
    assert store.digest(release['runtime_sources'])==d['writer']
    assert release['archive_sha256']==sha(HERE/'pr739-source.tar.gz')
    assert release['source_commit']==(HERE/'base.txt').read_text().strip()==read('sources.json')['739']
    assert {p for p,h in engine.sources().items() if h!=release['runtime_sources'][p]}=={migration.REGISTRY,FILES[1]}
    checked=d['checked']
    assert checked['verified_snapshot'] and checked['repeated_tool_reads']==0
    assert checked['explicit_known_result_model_calls']==1 and checked['altered_source']=='runtime_unsupported'
    assert set(checked['tasks'])=={'completed','tool_result','tool_returned','wire'}
    assert checked['tasks']['completed']['after']=='COMPLETED'
    assert checked['tasks']['tool_returned']['after']=='TOOL_UNKNOWN'
    results=read('results.json')
    check(results)
    for kind in results:
        for field,val in [('calls',['POST']),('outcome','wrong')]:
            bad=read('results.json')
            bad[kind][0][field]=val
            try:
                check(bad)
            except AssertionError:
                continue
            raise AssertionError('Accepted altered read evidence')
    logs=read('tests.json.gz')
    for f,n in [('first-test_chat_client',120),('first-test_bridge',16),('first-test_client_receipts',23),
                ('test_tasks',26),('test_migration',18)]:
        log=logs[f+('.py' if f.startswith('first') else '')+'.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    js=logs['first-test_chat_client.mjs.log']
    assert '# pass 124' in js and '# skipped 0' in js and '# fail 0' in js
    assert 'generated contract drift' in logs['first---check-semantics.log'] and not logs['semantics.log']
    assert 'SyntaxError' in logs['node-6.34.0-initial.log']
    print('PASS 283 client and bridge checks, 44 task tests, 84 archived reads, 4 isolated task upgrades.')


if __name__=='__main__':
    main()
