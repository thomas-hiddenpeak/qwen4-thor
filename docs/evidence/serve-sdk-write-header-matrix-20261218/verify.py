"""Verify the six SDK observations, application bindings and immutable baseline."""
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit import stored_write_matrix as m


def read(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def inputs(versions):
    env = json.loads((m.EVIDENCE/m.PREWARM/'issued-six-sdk-wire.json').read_bytes())
    live = m.bound_record(m.EVIDENCE, m.AGENTS, 'observation.json.gz')['after']['business']
    requests = m.bound_record(m.EVIDENCE, m.AGENTS, 'requests.json.gz')
    wire = m.bound_record(m.EVIDENCE, m.AGENTS, 'wire.json.gz')
    facts = {r['name']: r for r in live['requests']}
    agents = read('agents.json.gz')
    for sdk in versions:
        warm, = [r for r in env[sdk]['requests'] if r['method']=='POST' and
                 r['path']==m.ENVIRONMENTS and r['role']=='owner' and r['status']==201]
        for result in agents[sdk]['reports'].values():
            warm_bytes=json.dumps(warm['body'],separators=(',',':'),ensure_ascii=False).encode()
            assert result['prewarm']['attempts'][0]['body_sha256']==hashlib.sha256(warm_bytes).hexdigest()
            assert result['prewarm']['outcome']=='201/'+warm['reply']['id']
            for case, tag in [('create','create-1'), ('update','update-1'), ('tool','result-1'),
                              ('unseen','new-key'), ('cancel','cancel-1')]:
                row=facts[tag]
                pair=result[case]['attempts']
                assert pair[0]['path']==row['path'] and pair[0]['key']==row['key']
                assert [a['count'] for a in pair]==['0','1']
                body=requests[tag+'.request']
                assert pair[0]['body_sha256']==hashlib.sha256(body.encode()).hexdigest()
                request=json.loads(body)
                if case=='tool':
                    assert wire[tag+'.wire']=='' and row['status']==202
                    assert json.loads(request['events'][0]['output'])==dict(publication_revision=794)
                    assert result[case]['outcome']=='202/accepted'
                else:
                    err=json.loads(wire[tag+'.wire'])['error']
                    assert row['status']==409 and row['retry']==['false']
                    assert result[case]['outcome']=='409/'+err['code']
    return agents


def check_transports(agents):
    obs=read('transport.json.gz')
    assert 'Unexpected end of JSON input' in (HERE/'node-6.34.0.err').read_text()
    assert 'failed node-6.34.0' in obs['first'] and obs['first'].count('passed ')==5
    assert obs['second']=='passed node-6.34.0\n'
    change="      if (c.status === 202) h['content-length'] = '0';\n"
    assert (HERE/'agent.mjs').read_text().replace(change,'')==obs['before']
    assert obs['already_accepted']==agents['node-7.47.0']
    for mode,first in [('native',[]),('optional',['0'])]:
        entry=obs['empty'][mode]
        assert entry['version']=='6.34.0' and entry['attempts']==[first,['1']]
        assert entry['received']==[dict(length='0',status=202,type='application/json')]*2
        assert f"{mode} {entry['attempts']} 0" in obs['output']


if __name__=='__main__':
    observed=inputs(m.sdk_index(m.EVIDENCE))
    check_transports(observed)
    prefix=(m.EVIDENCE/m.CONVERSATION_DELETE/'matrix.csv').read_bytes()
    data=(HERE/'matrix.csv').read_bytes()
    assert data.startswith(prefix)
    assert data==m.with_applications(observed=observed).encode()
    rows=list(csv.DictReader(io.StringIO(data.decode())))
    assert len(rows)==1140 and all(r['method']=='POST' for r in rows[998:])
    assert len({(r['method'],r['path'],r['sdk']) for r in rows if r['method']!='GET'})==120
    assert sum(r['operation'].startswith('automatic_retry_') for r in rows[998:])==60
    assert sum(r['method']=='POST' and r['source']=='cpu_tls_sdk' for r in rows[998:])==12
    assert len([r for r in rows[998:] if r['evidence']==m.EVAL])==70
    assert not any(r['retry_counts'] for r in rows[998:] if r['evidence'] in (m.BATCH,m.EVAL))
    tests=(HERE/'tests.log').read_text()
    assert 'Ran 14 tests' in tests and tests.rstrip().endswith('OK')
    print('Verified 20 writes across 6 SDKs, 998 retained rows, 142 additions and the Node empty reply.')
