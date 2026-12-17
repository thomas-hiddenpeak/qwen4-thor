"""Replay native captures and vary file identities without contacting a provider."""
from copy import deepcopy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-file-search-receipts-20261216'
sys.path.insert(0, str(PRIOR))
from cases import cases as captured


def cases():
    fixtures = captured()
    rows = {k: fixtures[k] for k in ('included-json', 'hidden-json', 'included-sse',
                                     'hidden-sse', 'thor-json', 'thor-get', 'thor-stream')}
    def add(key, item, valid=False):
        assert key not in rows
        rows[key] = dict(deepcopy(item), valid=valid)

    def flow(key, case, visible):
        add(key+'-sse', case)
        select = ['file_search_call.results'] if visible else []
        add(key+'-resume', dict(case, events=case['events'][2:], get=select, resume=True))
        add(key+'-lookup', dict(case, events=case['events'][:-1], get=select, fallback=True))

    # Alter the end position and text together. Every SSE snapshot and the
    # SDK's final resource still agree, so only identity checks can reject it.
    for label, file_id in [('wrong-prefix','vs_a'),('dot','file_..'),
                           ('unicode','file_文'), ('valid-max','file_'+'a'*123),
                           ('over','file_'+'a'*124)]:
        old=fixtures['hidden-sse']
        ref=old['response']['output'][1]['content'][0]['annotations'][0]
        raw=json.dumps(old,ensure_ascii=False).replace(ref['file_id'],file_id)
        raw=raw.replace('"index": '+str(ref['index']), '"index": '+str(ref['index']-len(ref['file_id'])+len(file_id)))
        changed=json.loads(raw)
        assert changed['response']==changed['events'][-1]['response']
        add('hidden-'+label,dict(changed,events=None,request=dict(changed['request'],stream=False)),label=='valid-max')
        if label=='wrong-prefix':
            flow('hidden-'+label,changed,False)
    for flag in [False,True]:
        changed=deepcopy(fixtures['included-sse'])
        for resource in [changed['response'],changed['events'][-1]['response']]:
            hits=resource['output'][0]['results']
            other=dict(hits[0],text='Another indexed chunk',attributes=None)
            if not flag:
                other['filename']='another.md'
            hits.append(other)
        changed['events'][6]['item']=deepcopy(changed['response']['output'][0])
        add('two-chunks' if flag else 'two-names',dict(changed,events=None,request=dict(changed['request'],stream=False)),flag)
        if not flag:
            flow('two-names',changed,True)
        more=deepcopy(fixtures['included-json'])
        items=more['response']['output']
        items.insert(1,dict(items[0],id='fs_other',results=[other]))
        add('limit-one' if flag else 'limit-one-conflict',more)
        for top in (more['response'],more['request']):
            top['max_tool_calls']=2
        add('two-calls' if flag else 'two-calls-conflict',more,flag)
        partial=deepcopy(fixtures['hidden-json'])
        items=partial['response']['output']
        second=deepcopy(items[1])
        second['id']='msg_again'
        if not flag:
            second['content'][0]['annotations'][0]['filename']='another.md'
        items.append(second)
        add('two-hidden' if flag else 'hidden-conflict',partial,flag)
    return rows
