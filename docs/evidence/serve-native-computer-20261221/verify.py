"""Offline verification of the native and SDK computer action path."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-mcp-mixed-resume-20261221'
CLIENT = HERE.parent/'serve-computer-actions-20261221'
COMBINED = HERE.parent/'serve-combined-delivery-20261217'


def load(filename, folder=HERE):
    raw = (folder/filename).read_bytes()
    return json.loads(gzip.decompress(raw) if filename.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def original_digest(name):
    # Restore the six pre-review source files in memory only. Both historical
    # and revised receipts are checked, including the original test fixtures.
    edits = load('first-revision.json')
    assert edits['commit'] == '8c1951ba6daea468dc07b9cf0e40d6280fc179bb'
    if name not in edits['reverse_edits']:
        return digest(ROOT/name)
    lines = (ROOT/name).read_text().splitlines(True)
    for start, end, original in edits['reverse_edits'][name]:
        assert 0 <= start <= end <= len(lines)
        lines[start:end] = original
    return sha256(''.join(lines).encode()).hexdigest()


def build():
    old, engine = load('native.json.gz', PRIOR), load('native.json.gz')
    prior, current = load('sources.json.gz', PRIOR), load('sources.json.gz')
    assert (old['engine'],old['protocol'],old['server']) == (
        engine['prior'],engine['prior_protocol'],engine['prior_server'])
    assert old['protocol'] != engine['protocol']
    assert len(current)==engine['sources']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==engine['source_manifest']
    assert set(current)-prior.keys()=={'src/server/responses_computer.h','src/server/responses_computer.cpp'}
    assert not prior.keys()-current.keys()
    assert engine['changed']=={k:[prior.get(k),v] for k,v in current.items() if prior.get(k)!=v}
    for name, pair in engine['changed'].items():
        assert original_digest(name)==pair[1]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in engine['objects']
    for name, base in [('before',old),('after',engine),('units',engine)]:
        link = load(name+'-link.json')
        assert link['engine']==base['engine'] and link['manifest']==base['source_manifest']
        assert link['linked']['libq4t_server.a']==base['server']
        for path, expected in link['inputs'].items():
            assert (original_digest(path) if '/' in path else digest(HERE/path))==expected
    assert load('before-link.json')==load('before-link.json',CLIENT)
    assert digest(HERE/'inputs.jsonl')==digest(CLIENT/'inputs.jsonl')
    old_rows, new_rows = [(HERE/file).read_text().splitlines() for file in ('before.txt','after.txt')]
    assert len(old_rows)==len(new_rows)==16 and old_rows[:4]==new_rows[:4]
    for i in (4,5,6,8,9,10):
        assert old_rows[i].startswith('tools[0] Responses input requires')
        assert new_rows[i]=='OK {"type":"function","function":{"name":"q4t_builtin_computer"}} 1'
    assert old_rows[-1].startswith('input[0] Responses input requires') and new_rows[-1]=='INPUT 2'
    required = (HERE/'required.txt').read_text().splitlines()
    assert len(set(required))==len(required)==22
    assert sum('computer' in name for name in required)==6
    passed = (HERE/'units.txt').read_text().splitlines()
    assert passed[-1]=='22 tests, 22 passed, 0 failed, 0 skipped'
    assert sorted(passed[:-1])==sorted('[PASS] '+name for name in required)
    return engine


def business(engine):
    lease = load('lease.json')
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries']>0
    thor = load('thor.json.gz')
    publication = load('issued.json',COMBINED)['publication']
    assert thor['status']=='PASS' and thor['registered']==publication['engine']
    assert thor['revision']==publication['publication_revision']==794
    assert thor['protected_unchanged'] and len(thor['protected'])==publication['protected_files']==13
    assert thor['elapsed']<510 and thor['starts']==1 and thor['ports_free'] and thor['model_exit']==0
    assert (thor['engine'],thor['protocol'])==(engine['engine'],engine['protocol'])
    assert len(thor['checks'])==25 and all(ok is True for ok in thor['checks'].values())
    proof = load('readback.json', CLIENT)
    assert thor['client']==proof['final_archive_sha256']
    for name,h in proof['files'].items():
        assert digest(ROOT/name)==h
    records = {row['name']:row for row in thor['requests']}
    assert len(records)==len(thor['requests'])==24
    assert sum(row['create'] for row in records.values())==9
    for name,row in records.items():
        assert row['status']==(400 if name in ('missing','mismatched','wrong-owner') else 200)
    for label,expected in [('modern','RED'),('preview','BLUE')]:
        parent = records[label]['response']
        assert parent['status']=='completed'
        modern = label=='modern'
        suffix = '' if modern else '?beta=true'
        assert records[label]['path']=='/v1/responses'+suffix
        item, = parent['output']
        assert item['type']=='computer_call' and item['status']=='completed'
        assert item['pending_safety_checks']==[] and item['id']!=item['call_id']
        assert item['actions' if modern else 'action']==(
            [dict(type='screenshot')] if modern else dict(type='screenshot'))
        assert ('action' if modern else 'actions') not in item
        assert records[label+'-stored']['response']['output']==parent['output']
        cut = records[label+'-disconnect']
        tail = records[label+'-resume']
        assert cut['cut'] and cut['events'][-1]['type']=='response.output_item.added'
        assert not {'action','actions'}.intersection(cut['events'][-1]['item'])
        assert 'starting_after=2' in tail['path']
        events = cut['events']+tail['events']
        assert [e['sequence_number'] for e in events]==list(range(5))
        assert [e['type'] for e in events]==['response.'+s for s in (
            'created','in_progress','output_item.added','output_item.done','completed')]
        assert events[-2]['item']==item and events[-1]['response']['output']==[item]
        if modern:
            assert records[label]['events']==events
        count,answer,replay = [records[label+'-'+name] for name in ('count','answer','replay')]
        assert count['path']=='/v1/responses/input_tokens'+suffix
        assert count['response']['input_tokens']>0
        assert count['request']['input']==answer['request']['input']
        assert answer['request']['previous_response_id']==count['request']['previous_response_id']==parent['id']
        submitted, = answer['request']['input']
        assert submitted['type']=='computer_call_output' and submitted['call_id']==item['call_id']
        source=submitted['output']
        assert source['type']=='computer_screenshot'
        if modern:
            assert source['image_url'].startswith('data:image/png;base64,') and 'file_id' not in source
        else:
            assert source['file_id']==records['upload']['response']['id'] and 'image_url' not in source
        body = answer['response']
        assert body['previous_response_id']==parent['id'] and body['status']=='completed'
        assert body['output'][-1]['content'][0]['text']==expected
        assert answer['keyed'] and replay['keyed']
        assert replay['request']==dict(answer['request'],q4t_replay_only=True)
        assert replay['response']['id']==body['id'] and replay['response']['output']==body['output']
        for view in ('page','selected'):
            result = records[label+'-'+view]['response']['data'][-1]
            assert result['type']==submitted['type'] and result['call_id']==item['call_id']
            assert result['output']==(dict(type='computer_screenshot') if modern and view=='page' else source)
    assert records['wrong-owner']['response']['error']['param']=='input[0].call_id'
    proposal = records['review']['response']['output'][0]
    assert proposal['actions']==[dict(type='move',x=7,y=9)]
    check, = proposal['pending_safety_checks']
    assert check['id'] and check['code']=='confirm_computer_actions'
    for name in ('missing','mismatched'):
        assert records[name]['response']['error']['param']=='input[0].acknowledged_safety_checks'
        assert records[name]['request']['input'][0]['call_id']==proposal['call_id']
    assert records['after']['response']['output'][-1]['content'][0]['text'].strip()=='42'
    return thor


def sdks(thor):
    observed,first = load('sdk.json.gz'),load('sse-guard.json.gz')
    runner = runpy.run_path(str(HERE/'sdk.py'))
    cases = runner['cases'](thor)
    assert tuple(observed)==tuple(first)==runner['TAGS'] and len(cases)==21
    n=0
    for tag, row in observed.items():
        assert row['tag']==tag
        for mode in (('sync','asynchronous') if tag.startswith('python-') else ('node',)):
            results=row[mode]
            assert results.keys()==cases.keys()
            for name,(reads,status,terminal,pos) in results.items():
                n+=1
                assert status==('completed' if name.endswith('/real') else 'rejected')
                kind=cases[name]['mode']
                if kind=='guard':
                    assert not reads and pos==2 and not terminal
                elif kind in ('get','key-json'):
                    assert reads==[False]
                elif kind=='lookup' and status=='completed':
                    assert reads==[True,False]
                else:
                    assert reads==[True]
                    assert terminal==(status=='completed')
                    if terminal:
                        assert pos==4
            for name in ('preview/stream/real','preview/numeric/real'):
                assert first[tag][mode][name][:2]==[[],'rejected']
    assert n==210
    print('22 native tests, 24 HTTP requests, 210 SDK checks passed. No desktop control or installation.')


if __name__=='__main__':
    assert __debug__
    first = build()
    original = business(first)
    sdks(original)
    runpy.run_path(str(HERE/'revised.py'))['verify'](first,original)
