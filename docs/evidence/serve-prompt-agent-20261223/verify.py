"""Verify named registration, replay after deletion and the retained SDK traces."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
fixtures = runpy.run_path(str(HERE/'cases.py'))
adapter = runpy.run_path(str(HERE.parent/'serve-prompt-references-20261223'/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect']
VERSIONS = adapter['VERSIONS']
collect.__globals__['HERE'] = HERE.parent/'serve-registered-program-20261223'


def packed(name):
    return json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))


def load(name):
    return json.loads((HERE/name).read_bytes())


def native():
    old = packed('../serve-compaction-agents-20261221/review-native')
    built = packed('native')
    assert built['prior']==old['engine'] and built['prior_server']==old['server']
    assert built['protocol']!=old['protocol'] and built['prior_protocol']==old['protocol']
    sources = gzip.decompress((HERE/'sources.json.gz').read_bytes())
    assert sha256(sources).hexdigest()==built['source_manifest']
    files = json.loads(sources)
    assert len(files)==built['sources']
    assert set(built['changed'])=={'src/server/chat_http.cpp','src/server/prompt_template.cpp',
        'src/server/prompt_registry.cpp','src/server/prompt_internal.h','include/q4t/server/prompt_registry.h'}
    for name,digest in files.items():
        assert sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
    for stage,base in [('first',old),('units',built)]:
        link = load(stage+'-link.json')
        assert link['engine']==base['engine'] and link['manifest']==base['source_manifest']
        for lib,digest in base['libraries'].items():
            assert link['linked'][lib]==digest
        for name,digest in link['inputs'].items():
            assert sha256(((HERE if name=='entry.cpp' else ROOT)/name).read_bytes()).hexdigest()==digest
    first = (HERE/'first-test.txt').read_text()
    assert first.count('invalid_prompt Value is outside the item enum input[0].type')==2
    assert first.count('[FAIL] prompt_agent_history_')==2
    required = (HERE/'units-list.txt').read_text().splitlines()
    assert len(set(required))==len(required)==13
    assert (HERE/'units.txt').read_text().splitlines()==[
        *('[PASS] '+s for s in required),'13 tests, 13 passed, 0 failed, 0 skipped']
    summaries=load('checks.json')
    assert summaries['units'][0].startswith('Ran 156 tests ') and summaries['units'][1:]==['OK','# pass 171','# fail 0']
    assert summaries['schema'][0].startswith('Ran 14 tests ') and summaries['schema'][1:]==['OK']
    return built


def device(built):
    pub = load('../serve-combined-delivery-20261217/issued.json')['publication']
    first,second,last = (packed(s) for s in ('first','restart','clients'))
    for name,data,number in [('first',first,18),('restart',second,11),('clients',last,2)]:
        lease = load(name+'-lease.json')
        failed = name=='first'
        assert lease['status']==('COMMAND_FAILED' if failed else 'COMPLETED')
        assert lease['child_returncode']==int(failed) and lease['lease_inherited_by_child']
        assert lease['compute_backend']=='nvml'
        assert data['status']==('INCOMPLETE' if failed else 'PASS')
        assert data['engine']==built['engine'] and data['protocol']==built['protocol']
        assert data['registered']==pub['engine'] and data['revision']==pub['publication_revision']==794
        assert data['starts']==1 and data['model_exit']==0 and data['ports_free'] and data['elapsed']<570
        assert data['protected_unchanged'] and data['protected']==first['protected']
        assert len(data['protected'])==pub['protected_files']
        assert len(data['requests'])==number
    session=load('clients-lease.json')['nvml_session']
    assert session['status']=='OK' and session['worker_reaped'] and session['completed_queries']==session['queries']>0
    a,b,c = ({r['name']:r for r in d['requests']} for d in (first,second,last))
    assert 'AttributeError' in (HERE/'first-driver.txt').read_text()
    for key in ('version-count','default-count','duplicate-call','query-only-count'):
        assert a[key]['status']==400 and a[key]['body']['error']['param']=='prompt'
    for key in ('unselected-new','unselected-append','other-selector','no-realtime','unselected-default'):
        assert a[key]['status']==400 and a[key]['body']['error']['param']=='input[1].type'
    assert a['no-authority']['status']==400 and a['no-authority']['body']['error']['param']=='definition.request.multi_agent'
    assert a['stale']['status']==409 and a['stale']['body']['error']['code']=='prompt_revision_conflict'
    assert a['version-1']['body']==a['version-1-again']['body']==b['restore-1']['body']
    assert a['version-2']['body']==b['restore-2']['body']
    for k,t in [('new','restore-1'),('append','restore-2')]:
        assert a[k]['headers']['OpenAI-Beta']=='responses_multi_agent=v1'
        assert a[k]['request']['definition']==b[t]['body']['definition']
    assert b['query-only']['status']==400 and b['query-only']['body']['error']['param'].startswith('input')
    assert b['duplicate']['status']==400 and b['duplicate']['body']['error']['param']=='input[4].call_id'
    assert b['delete-template']['status']==200 and b['gone']['status']==404
    assert b['input-after-delete']==c['input-after-delete'] and b['gone']==c['gone']
    for key in ('v1-count','v2-count'):
        assert 'prompt' not in b[key]['request'] and b[key]['body']['input_tokens']==187
    for item,number in [(a['stored'],'2'),(b['pinned-after-restart'],'1'),(b['stored-after-delete'],'2')]:
        body=item['body']
        assert item['status']==200 and body['status']=='completed' and not body.get('multi_agent')
        assert body['prompt']['version']==number and body['usage']['input_tokens']==187
        assert [v['type'] for v in body['output']]==['message']
        assert body['output'][0]['content'][0]['text'].strip()=='794'
    assert all(second['checks'].values())
    assert set(last['sdk'])==set(VERSIONS)
    for version,value in last['sdk'].items():
        assert value==dict(sdk=version,sent=['GET'],rid=a['stored']['body']['id'],version='2',answer='794')
    print('Two registration versions, two generations, deletion, restart and six SDK GETs verified')


def verify():
    device(native())
    cases = fixtures['cases']()
    data = packed('final')
    assert len(cases)==52 and sha256(canonical(cases)).hexdigest()==data['samples']
    assert set(data['results'])==set(VERSIONS)
    counts=Counter()
    for variant,logs in data['results'].items():
        assert logs['version']==variant.split('-')[1]
        modes=['node'] if variant.startswith('node-') else ['sync','async_']
        assert set(logs)=={'version',*modes}
        for mode in modes:
            assert len(logs[mode])==4*len(cases)
            for key,sample in cases.items():
                _,position,rule=key.split('/')
                for flags in ('00','01','10','11'):
                    ok=flags[1]=='1' and rule=='success'
                    conflict=flags[1]=='1' and rule.endswith('page')
                    expected=sample['calls'] if ok else sample['failure_at'] if conflict else 0
                    answer,accepted,requests=logs[mode][flags+'/'+key]
                    assert accepted is ok and len(requests)==expected
                    assert answer==(sample['expected'] if ok else 'invalid')
                    counts['answer' if ok else 'page' if conflict else 'preflight']+=1
                    for i,(method,url,header) in enumerate(requests):
                        uri=urlsplit(url)
                        assert not (uri.scheme or uri.netloc or uri.fragment)
                        assert header=='responses_multi_agent=v1'
                        path='/v1/responses/'+sample['rid']
                        query={'beta':'true'} if flags[0]=='1' else {}
                        replay=not i and sample['mode']=='key'
                        if replay:
                            path='/v1/responses'
                        elif i:
                            path+='/input_items'
                            query.update(order='asc',limit=str(sample['limit']))
                            if i>1:
                                query['after']=sample['pages'][i-2]['last_id']
                        elif sample['mode']=='resume':
                            query.update(stream='true',starting_after=str(sample['after']))
                        assert method==('POST' if replay else 'GET')
                        assert path==uri.path and sorted(parse_qsl(uri.query,keep_blank_values=True))==sorted(query.items())
                        counts[method]+=1
    assert counts==dict(answer=120,page=360,preflight=1600,GET=2120,POST=160)
    print('SDK replay',dict(counts))
    return [(cases,data)]


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    groups=verify()
    if len(sys.argv)==2:
        for samples,expected in groups:
            assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),samples)==expected
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass an SDK path map under a lease')
