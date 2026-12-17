"""Cross-check the five request validators, both native probes and the TLS exchange."""
import gzip
from hashlib import sha256
import base64
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def check_device(data):
    lease, thor = read('lease.json'), read('thor.json')
    events, queries, live = data['events'], data['queries'], data['after']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert thor['registered_state']==pub['desired']=='STOPPED'
    assert thor['revision']==live['registered_revision']==pub['publication_revision']==794
    assert live['registered_engine']==pub['engine'] and live['manifest']==pub['primary']
    assert len(live['protected'])==pub['protected_files']==13 and live['protected_unchanged']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['worker_returncode']==0
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==46
    assert all(q['status']=='OK' and q['pids'] in ([],[live['pid']]) for q in queries)
    assert thor['lease_released'] and thor['credentials_removed'] and thor['policy_removed']
    assert not thor['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==2
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    prior = HERE.parent/'serve-chatkit-browser-retry-20261218'
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {'src/server/responses_state.cpp'}
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==9
    for k in changed:
        assert sha256((ROOT/k).read_bytes()).hexdigest()==after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in native['objects']
    link = read('units-link.json')
    assert link['engine']==native['engine'] and link['linked']['libq4t_server.a']==native['server']
    for name, value in link['inputs'].items():
        assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==value
    ingress = read('ingress.json.gz')
    assert ingress['binary']==live['ingress']
    assert ingress==read('ingress.json.gz',prior)
    assert len(ingress['objects'])==22
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for obj in ingress['objects'].values()
               for k,v in obj['inputs'].items())


def host():
    report = read('reports.json.gz')
    logs = report['logs']
    assert not any('warning:' in v for v in logs.values())
    assert logs['build.log'].rstrip().endswith('ready '+read('native.json')['engine'])
    assert logs['units-build.log'].strip()=='units '+read('units-link.json')['binary']
    assert logs['units.log'].endswith('6 tests, 6 passed, 0 failed, 0 skipped\n')
    assert {'[PASS] '+name for name in logs['targets.txt'].splitlines()}=={line for line in logs['units.log'].splitlines() if line.startswith('[PASS]')}
    assert len(report['commands'])==8
    total=0
    for cmd in report['commands']:
        if 'tools/ci/selected_unit.py' not in cmd:
            continue
        log=logs[cmd[-1]]
        total+=int(re.search(r'Ran (\d+) tests',log)[1])
        assert log.rstrip().endswith('OK')
    assert total==107 and not logs['--check']
    audit=json.loads(logs['--self-check'])
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks']==41
    initial = json.loads(logs['initial-inventory.log'])
    assert initial['errors']==["sources_sha256 requires renewed review: ['src/server/responses_state.cpp']"]
    assert logs['preflight.log'].startswith('qualified source, build, Responses media sources')


def compare():
    data = read('differential.json.gz')
    native = read('native.json')
    for k, prefix in [('previous_link','prior'),('link','')]:
        link = data[k]
        assert link['engine']==native[prefix or 'engine']
        assert link['linked']['libq4t_server.a']==native['prior_server' if prefix else 'server']
        assert link['inputs']=={'probe.cpp':sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    assert data['link']['binary']!=data['previous_link']['binary']
    before, after = [data[k].splitlines()[1:] for k in ('results.log','results-after.log')]
    assert len(before)==len(after)==18
    for i, (old, new) in enumerate(zip(before,after),1):
        for line, accepted in [(old, i in {2,5,6,7,8,9,10,11,12,14,15,16}),
                                (new, i in {5,9,14,16})]:
            verdict, status, detail = line.split('\t')
            assert verdict[:5]==('11111' if accepted else '00000')
            assert status==('ok' if accepted else 'invalid_request')
            assert detail.startswith(' ' if accepted else 'items[0].content[0]')
        assert old[5:].split('\t')[0]==new[5:].split('\t')[0]
        assert old.split(' input_')[-1]==new.split(' input_')[-1]


def verify_http(live):
    wire = read('wire.json.gz')
    replies = {k[:-5]:json.loads(v) for k,v in wire.items() if k.endswith('.wire')}
    requests = {k[:-8]:json.loads(v) for k,v in wire.items() if k.endswith('.request')}
    business = live['business']
    assert business['status']=='PASS' and not business['errors']
    assert business['model_pid']==live['pid'] and business['ingress_pid']>0 and business['ingress_pid']!=live['pid']
    rows = {r['name']:r for r in business['requests']}
    assert len(rows)==len(business['requests'])==len(replies)==21 and set(rows)==set(replies)
    assert len(requests)==15 and set(requests)=={k for k,v in rows.items() if v['method']=='POST'}
    root = '/v1/conversations'
    cid = replies['create']['id']
    items = root+'/'+cid+'/items'
    invalid = {k:'items[1].content[0]'+suffix for k,suffix in [
        ('no-image',''),('two-sources',''),('bad-id','.file_id'),('credentials','.image_url'),
        ('bad-file','.file_data'),('bad-image','.image_url')]}
    for key in invalid:
        assert rows[key]['path']==items
        assert requests[key]['items'][0]['content']=='must never be committed'
    assert rows['create-invalid']['path']==root
    invalid['create-invalid']='items[0].content[0]'
    for key,suffix in [('response',''),('count','/input_tokens'),('compact','/compact')]:
        key+='-invalid'
        assert rows[key]['path']=='/v1/responses'+suffix
        assert requests[key]['input']==requests['create-invalid']['items']
        invalid[key]='input[0].content[0]'
    for key,row in rows.items():
        assert row['tenant']==('beta' if key in ('foreign','chat') else 'alpha')
        assert row['status']==(400 if key in invalid else 404 if key=='foreign' else 200)
        if key in invalid:
            err = replies[key]['error']
            assert row['code']==err['code']=='invalid_request' and row['param']==err['param']==invalid[key]
    assert replies['start']==replies['unchanged'] and len(replies['start']['data'])==1
    assert rows['foreign']['path']==rows['start']['path']==rows['unchanged']['path']==items
    assert replies['foreign']['error']['code']=='object_not_found'
    saved = replies['append-file']
    file = saved['data'][0]['content'][0]
    assert file==requests['append-file']['items'][0]['content'][0]
    assert requests['use-file']['input'][0]==dict(type='item_reference',id=saved['first_id'])
    pub = read('issued.json',HERE.parent/'serve-combined-delivery-20261217')['publication']
    payload = base64.b64decode(file['file_data'].split(',',1)[1],validate=True)
    assert json.loads(payload)=={k:pub[k] for k in ('publication_revision','desired')}
    image = requests['append-image']['items'][0]['content'][0]['image_url']
    assert image.startswith('data:image/png;base64,')
    assert replies['masked']==replies['append-image']['data'][0]
    assert rows['masked']['path']==items+'/'+replies['masked']['id']
    assert rows['include']['path']==rows['masked']['path']+'?include%5B%5D=message.input_image.image_url'
    assert replies['masked']['content'][0]['image_url'] is None
    assert replies['include']['content'][0]['image_url']==image
    assert replies['delete']==dict(id=cid,object='conversation.deleted',deleted=True)
    answer, chat = replies['use-file'], replies['chat']['choices'][0]
    text = ''.join(p['text'] for m in answer['output'] if m['type']=='message'
                   for p in m['content'] if p['type']=='output_text')
    assert answer['status']=='completed' and chat['finish_reason']=='stop'
    assert text.strip()==chat['message']['content'].strip()==str(pub['publication_revision'])
    assert business['answers']==dict(file='794',chat='794')


if __name__=='__main__':
    observed = read('observation.json.gz')
    check_device(observed)
    build(observed['after'])
    host()
    compare()
    verify_http(observed['after'])
    print('PASS 18 native pairs, 90 schema decisions, 6 native tests, 107 CPU tests, 21 TLS requests')
