"""Replay projected calls independently of page boundaries and beta selection."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path
import gzip
import json
import subprocess
import sys

TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
NATIVE = 'serve-compaction-agents-20261221'
PROBES = 'serve-input-item-recovery-20261220'


def cases(root):
    prior = root/'docs/evidence'/NATIVE
    retained, wait = (json.loads((prior/name).read_bytes())['output'][:-1]
                      for name in ('retained.json','wait.json'))
    _, call, user, result = retained
    assert call['type'] == 'multi_agent_call' and result['type'] == 'multi_agent_call_output'
    for beta in (False, True):
        def page(name, items, ok=True, *, save=False, after='cursor', more=False, multi=True):
            value = dict(object='list', data=items, first_id=items[0]['id'],
                         last_id=items[-1]['id'], has_more=more)
            return dict(id='resp_items', name=('beta/' if beta else '')+name, code=200,
                        raw=json.dumps(value), ok=ok, beta=beta, multi=multi, save=save,
                        after=after, query=dict(limit=10, order='asc', include=[]))
        yield page('cursor', [dict(user, id='cursor')], save=True, after=None, more=True)
        yield page('retained', retained)
        # ProjectStoredItem adds the public assistant array. A sealed
        # prefix keeps the submitted form instead of this projection.
        child = wait[2]
        projected = dict(child, content=[dict(child['content'][0], logprobs=[])])
        yield page('wait', [*wait[:2], projected, wait[3]])
        yield page('unprojected', wait, False)
        yield page('wrong-mode', [call], multi=False, ok=False)
        yield page('null-owner', [dict(call, agent=None)])
        yield page('preserve', [dict(call, arguments=' {\n "x": [true, null, "🌱", {"index":1.00000000000000001}]} ')])
        yield page('exact', [dict(call, arguments='{"a":1e9999,"b":'+('1'*16384)+'}')])
        yield page('value-limit', [dict(call, arguments='{"x":['+'0,'*65532+'0]}')])
        yield page('depth64', [dict(call, arguments='{"a":'+'['*63+'0'+']'*63+'}')])
        yield page('ordinary-rejected-text', [dict(type='function_call', call_id='c', name='q',
                   id='fn', status='completed', arguments='rejected by tool')], multi=False)
        for label, item in [('call',call),('result',result)]:
            for key, ident, valid in [('limit','🌱'*64,True), ('long','a'*257,False),
                                      ('bytes','a'+'🌱'*64,False), ('empty','',False), ('surrogate',chr(0xd800),False)]:
                yield page(label+'-'+key,[user, dict(item, call_id=ident)],valid)
        for key, text in [
            ('array','[]'), ('malformed','{'), ('string','"{}"'), ('number','2'), ('null','null'),
            ('duplicate','{"x":1,"x":2}'), ('escaped','{"x":[{"k":1,"\\u006b":2}]}'),
            ('nan','{"x":NaN}'), ('surrogate','{"x":"\\ud800"}'), ('bad-key','{"\\udc00":1}'),
            ('over-limit','{"x":['+'0,'*65533+'0]}'), ('oversize','{"a":'+('1'*16385)+'}'), ('depth65','{"a":'+'['*64+'0'+']'*64+'}')]:
            yield page(key,[user, dict(call, arguments=text)],False)
        # Reuse the position of the last valid page after rejected reads.
        yield page('split-call', [call], save=True, more=True)
        yield page('split-result', [user,result], after=call['id'])


def collect(root, sdk, source, rows):
    paths = json.loads(sdk.read_bytes())
    folder = root/'docs/evidence'/PROBES
    payload = json.dumps(rows).encode()

    def run(tag):
        command = ([paths[tag],'-IB',folder/'probe.py',source] if tag.startswith('python-')
                   else ['node',folder/'probe.mjs',source,paths[tag]])
        return json.loads(subprocess.check_output(command,input=payload,timeout=60))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS),strict=True))


def check(rows, results, before):
    assert set(results) == set(TAGS) and len({r['name'] for r in rows}) == len(rows)
    total = Counter()
    for tag, data in results.items():
        modes = ['node'] if tag.startswith('node-') else ['sync','async_']
        auth = ['key'] if tag == 'python-2.8.1' else ['key','workload']
        assert data['version'] == tag.split('-')[1] and set(data) == {'version',*modes}
        for mode in modes:
            assert len(data[mode]) == len(rows)*len(auth)
            for row in rows:
                query = [['order','asc'],['limit','10']]
                if row['beta']:
                    query.append(['beta','true'])
                if row['after']:
                    query.append(['after',row['after']])
                header = 'responses_multi_agent=v1' if row['multi'] else None
                trace = [['GET','/gateway/v1/responses/resp_items/input_items',sorted(query),'0',header]]
                expected = json.loads(row['raw']) if row['ok'] or before and row['multi'] and not row['name'].endswith('unprojected') else 'reject'
                for identity in auth:
                    observed = data[mode][identity+'/'+row['name']]
                    assert observed['trace'] == trace, (tag,mode,row['name'],observed['trace'])
                    assert observed['outcome'] == expected, (tag,mode,row['name'],str(observed['outcome'])[:90])
                    total['valid' if row['ok'] else 'rejected' if expected=='reject' else 'missed'] += 1
    print(total)
    return total


if __name__ == '__main__':
    root,sdk,source,out = map(Path,sys.argv[1:5])
    rows = list(cases(root))
    data = collect(root,sdk,source,rows)
    out.write_bytes(gzip.compress(json.dumps(data,sort_keys=True).encode(),mtime=0))
    check(rows,data,sys.argv[5]=='before')
