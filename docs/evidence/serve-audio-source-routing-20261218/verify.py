"""Check decoder routing, real speech requests and SDK decisions without a device."""
import base64
import re
import sys
import gzip
from hashlib import sha256
import json
from pathlib import Path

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
    assert len(queries)==lease['nvml_session']['completed_queries']>0
    assert all(q['status']=='OK' and q['pids'] in ([],[live['pid']]) for q in queries)
    assert thor['lease_released'] and thor['credentials_removed'] and thor['policy_removed']
    assert not thor['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==7
    assert sum('released=0 outcome=error' in line for line in live['trace'])==3
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    prior = HERE.parent/'serve-vector-ingestion-recheck-20261218'
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {'src/server/file_audio.cpp', 'src/server/file_audio_protocol.h',
               'src/server/file_audio_worker.cpp'}
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==11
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


def digest(data):
    return sha256(data).hexdigest()


def host():
    reports = read('reports.json.gz')
    logs = reports['logs']
    audit = json.loads(logs['final-audit.log'])
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks']==41
    assert audit['reviewed_source_anchors']==1460
    assert not logs['final-contract.log'] and 'generated contract drift' in logs['check----check-semantics.log']
    native = read('native.json')
    assert 'ready '+native['engine'] in logs['final-build.log']
    assert reports['initial']['engine']==reports['initial_native']['engine']
    assert reports['initial_native']['prior']==native['prior']
    for name, prefix in [('before','prior'),('after','engine')]:
        link = read(name+'-link.json')
        assert link['engine']==native[prefix]
        assert link['linked']['libq4t_server.a']==native['prior_server' if name=='before' else 'server']
        assert link['inputs']=={name+'.cpp': digest((HERE/'observations.cpp').read_bytes())}
    passed = set()
    for name, targets, count in [('units','targets',70),('codec','codec-targets',30)]:
        raw = logs[name+'.log']
        cases = re.findall(r'^\[PASS\] (\S+)',raw,re.M)
        assert cases==logs[targets+'.txt'].splitlines() and len(set(cases))==count
        assert raw.endswith(f'{count} tests, {count} passed, 0 failed, 0 skipped\n')
        passed.update(cases)
    assert len(passed)==71
    suites = [cmd[-1] for cmd in reports['commands'] if cmd[-1].endswith(('.py','.mjs'))]
    assert len(set(suites))==len(suites)==10
    js, = [logs[p] for p in suites if p.endswith('.mjs')]
    assert '# pass 139\n# fail 0\n# cancelled 0\n# skipped 0' in js
    assert sum(int(re.search(r'Ran (\d+) tests in [\d.]+s\n\nOK\n$',logs[p])[1])
               for p in suites if p.endswith('.py'))==284
    rows = lambda key: [r.split() for r in logs[key].splitlines()]
    old, final = rows('preliminary.txt'), rows('final.txt')
    assert len(old)==12 and len(final)==26
    assert [Path(r[0]).name for r in final]==(
        'tone.mp3 tag.mp3 tone.aac tag.aac tone.flac tag.flac h264.mp4 vp8.webm h264.mkv '
        'audio-only.mkv tone.m4a tone.webm asr_zh.wav voice.aac voice.flac voice.mp3 '
        'tagged.aac tagged.flac tagged.mp3 movie.mp4 movie.webm two.mkv tone.opus '
        'first-flac.mka flac.ogg flac.m4a').split()
    assert [r[0] for r in old]==[r[0] for r in final[:12]]
    assert old[3][1:4]==['4','400','invalid_file_audio']
    assert old[5][1:5]==['4','200','-','1152'] and old[5][5]!=old[4][5]
    assert final[3][1]=='5' and final[5][1]=='2'
    assert final[5][4]=='16000' and final[12][4]=='67263'
    assert all(r[2:4]==['408','request_deadline_exceeded'] for r in old[6:9])
    assert all(r[2:5]==['400','invalid_file_audio','0'] for r in final[6:9])
    assert [int(r[2]) for r in final]==[200]*6+[400]*3+[200]*17
    assert all(r[7:]==['1','1','0'] for r in old+final)
    assert all(old[k][4:6]==final[k][4:6] for k in (0,1,2,4,9,10,11))
    for a,b in [(0,1),(2,3),(4,5),(12,14),(13,16),(14,17),(15,18),
                (2,19),(20,22),(12,21),(4,23),(4,24),(4,25)]:
        assert final[a][4:6]==final[b][4:6] and int(final[a][4])>0
    assert logs['original_parse_failure'] and logs['with_parser_eos']
    for key in ('inspect/selection.before','inspect/two-before.txt','inspect/mixed.before'):
        assert rows(key)[-1][2:4]==['400','invalid_file_audio']
    assert any(row[0].endswith('/two.mkv') and row[2]=='400' for row in rows('fixture-probes.txt'))
    assert digest((ROOT/final[23][0]).read_bytes())=='763c689cacbb83a30b52b37f711dda673d13582c22a2f3e22e5ed2fdc0eeb111'


def payloads(wire):
    # Reconstruct each multipart body from the shared recordings and the exact framing.
    fixtures = read('fixtures.json')
    assert digest((ROOT/'tests/fixtures/asr/asr_zh.wav').read_bytes())==fixtures['source']
    clips = {k:base64.b64decode(v,validate=True) for k,v in read('multipart.json.gz').items()}
    for key,ext in [('wrong-codec','flac'),('spoken','mp3')]:
        part = wire[key+'.request']['messages'][0]['content'][1]['input_audio']
        assert part['format']=='mp3'
        data = base64.b64decode(part['data'],validate=True)
        assert data[:6]==b'ID3\4\0\x10' and data[26:36]==b'3DI'+data[3:10]
        clips['tagged.'+ext], clips['voice.'+ext] = data, data[36:]
    clips['tagged.aac'] = clips['tagged.flac'][:36]+clips['voice.aac']
    for key,data in clips.items():
        assert fixtures['files'][key]==dict(bytes=len(data),sha256=digest(data))
    media = {base+'-'+ext:(base+'.'+ext,'audio/'+ext,clips[base+'.'+ext])
             for base in ('voice','tagged') for ext in ('aac','flac')}
    media['two'] = ('two.mkv','audio/x-matroska',clips['two.mkv'])
    for ext,name in [('mp4','h264.mp4'),('webm','vp8.webm')]:
        media['video-'+ext] = (name,'video/'+ext,(ROOT/'tests/fixtures/file_video'/name).read_bytes())
    boundary = '--q4t-audio-routing-20261218'
    return {key: (f'{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n'
                  f'qwen3-asr-0.6b\r\n{boundary}\r\nContent-Disposition: form-data; name="file"; '
                  f'filename="{name}"\r\nContent-Type: {mime}\r\n\r\n').encode()+data+(
                  '\r\n'+boundary+'--\r\n').encode() for key,(name,mime,data) in media.items()}


def tls(live):
    raw = read('raw.json.gz')
    wire = {k:json.loads(v) for k,v in raw.items()}
    multipart = payloads(wire)
    business = live['business']
    assert business['status']=='PASS' and business['model_pid']==live['pid']
    req = business['requests']
    keys = ('wrong-codec video-mp4 video-webm voice-flac tagged-flac voice-aac tagged-aac '
            'two spoken stored foreign plain').split()
    assert [r['name'] for r in req]==keys and [r['status'] for r in req]==[400]*3+[200]*7+[404,200]
    chat = '/v1/chat/completions'
    for r in req:
        k = r['name']
        body = multipart.get(k,raw.get(k+'.request','').encode())
        assert r['bytes']==len(body) and r['sha256']==digest(body)
        assert r['wire_sha256']==digest(raw[k+'.wire'].encode())
        assert r['tenant']==('beta' if k in ('foreign','plain') else 'alpha')
        assert r['method']==('POST' if body else 'GET')
        assert r['path']==('/v1/audio/transcriptions' if k in multipart else
                           chat if body else chat+'/'+wire['spoken.wire']['id']+'/messages')
    assert wire['wrong-codec.wire']['error']['param']=='messages[0].content[1].input_audio.format'
    assert all(wire[k+'.wire']['error']['code']=='invalid_file_audio' for k in keys[1:3])
    for stat in ('prompt_tokens_total','generation_tokens_total'):
        assert business['before'][stat]==business['after_invalid'][stat]==0<business['after'][stat]
    assert not business['after']['request_body_bytes'] and not business['after']['structured_workers_active']
    for k in keys[3:8]:
        result = wire[k+'.wire']
        assert result['text']==business['answers'][k]=='甚至出现交易几乎停滞的情况。'
        usage = result['usage']
        assert usage['type']=='tokens' and 0<usage['input_token_details']['audio_tokens']<=usage['input_tokens']
        assert usage['total_tokens']==usage['input_tokens']+usage['output_tokens'] and usage['output_tokens']>0
    assert wire['voice-flac.wire']==wire['tagged-flac.wire']==wire['two.wire']
    assert wire['voice-aac.wire']==wire['tagged-aac.wire']
    for k,answer in [('spoken','交易'),('plain','42')]:
        choice, = wire[k+'.wire']['choices']
        assert choice['finish_reason']=='stop' and choice['message']['content']==business['answers'][k]==answer
    stored = wire['stored.wire']
    assert not stored['has_more'] and len(stored['data'])==1
    assert stored['data'][0]['content_parts']==wire['spoken.request']['messages'][0]['content']
    assert set(wire['foreign.wire'])=={'error'}
    usage = wire['spoken.wire']['usage']
    assert usage['q4t_audio_preparation']['audio_tokens']==usage['prompt_tokens_details']['audio_tokens']>0


def clients():
    sys.path.insert(0,str(HERE))
    from tag_cases import cases, VALID, GUARDS
    info = read('readback.json')
    previous = read('readback.json',HERE.parent/'serve-assistant-file-integrity-20261218')
    assert info['previous_archive_sha256']==previous['final_archive_sha256']!=info['final_archive_sha256']
    assert info['files'].keys()==previous['files'].keys() and len(info['files'])==8
    assert {k for k,v in info['files'].items() if previous['files'][k]!=v}==set(info['changed'])=={
        'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs'}
    assert all(digest((ROOT/k).read_bytes())==v for k,v in info['files'].items())
    table = read('clients.json.gz')
    scenarios = cases()
    assert table['inputs']==digest(json.dumps(scenarios,sort_keys=True).encode())
    names = {row['label'] for row in scenarios['rows']}
    assert len(names)==20 and len(VALID)==5 and len(GUARDS)==2
    for mode in ('previous','new'):
        results = table['results'][mode]
        assert set(results)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                              'node-6.34.0','node-7.47.0'}
        for sdk,rows in results.items():
            kinds = {'async','sync'} if sdk.startswith('python') else {'async'}
            assert len(rows)==len(kinds)*len(names)
            assert {(kind,label) for kind,label,_,_ in rows}=={(k,n) for k in kinds for n in names}
            for _,label,result,count in rows:
                expected = ('not_found' if label=='foreign' else 'invalid' if label in GUARDS or
                            (mode=='new' and label not in VALID) else 'accepted')
                assert count==1 and result==expected


if __name__=='__main__':
    data = read('observation.json.gz')
    check_device(data)
    build(data['after'])
    host()
    tls(data['after'])
    clients()
    print('71 native cases, 26 decoder probes, 423 contracts, 12 TLS requests, 200 SDK pairs verified')
