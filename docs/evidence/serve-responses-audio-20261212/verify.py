"""Reconcile the original HTTP bytes, encoder receipt, readers and GPU lease."""
import array
import base64
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
read = lambda name: json.loads((HERE/name).read_bytes())
sha = lambda data: hashlib.sha256(data).hexdigest()
wire = json.loads(gzip.decompress((HERE/'wire.json.gz').read_bytes()))
resource = lambda name: json.loads(wire[name])


def events(name):
    rows = []
    for block in wire[name].replace('\r\n', '\n').split('\n\n'):
        if not block.strip() or block.startswith(':'):
            continue
        label, payload = block.splitlines()
        assert label.startswith('event: ') and payload.startswith('data: ')
        row = json.loads(payload[6:])
        assert row['type'] == label[7:]
        rows.append(row)
    return rows


run = read('execution.json')
lease = read('gpu-lease.json')
proof = run['business']
assert run['status'] == 'PASSED' and run['starts'] == 1 and run['exit_code'] == 0
assert run['ports_free'] and run['before'] == run['after']
assert run['before']['desired'] == 'STOPPED' and run['before']['publication'] == 764
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
monitor = lease['nvml_session']
assert monitor['worker_reaped'] and monitor['completed_queries'] == monitor['queries'] > 0
attempts = read('attempts.json')
assert [r['status'] for r in attempts] == ['COMMAND_FAILED', 'ENV_ABORT', 'COMPLETED']
assert attempts[1]['query']['status'] == 'TIMEOUT' and all(r['registered_unchanged'] for r in attempts)
for row, name in zip(attempts, ('fixture-lease.json','nvml-abort-lease.json','gpu-lease.json')):
    assert row['status_sha256'] == sha((HERE/name).read_bytes())
    assert read(name)['status'] == row['status']
for exchange in proof['http']:
    assert sha(wire[exchange['label']].encode()) == exchange['sha256']
status = {e['label']: e['status'] for e in proof['http']}
assert {k for k,v in status.items() if v==404} == {'foreign','unretained'}
assert all(v in (200,404) for v in status.values())
rows = events('replay')
types = [r['type'] for r in rows]
assert [r['sequence_number'] for r in rows] == list(range(len(rows)))
assert types[0] == 'response.created' and types[-1] == 'response.completed'
out = resource('stored')
assert rows[-1]['response'] == out and out['status'] == 'completed' and out['id'] == proof['id']
audio = out['q4t_audio']
word = ''.join(r['delta'] for r in rows if r['type'] == 'response.audio.transcript.delta')
text = ''.join(p['text'] for i in out['output'] if i['type']=='message'
               for p in i['content'] if p['type']=='output_text')
assert text == word == audio['transcript'] == proof['transcript']
assert (audio['format'],audio['sample_rate_hz'],audio['channels']) == ('pcm16',24000,1)
encoded = ''.join(r['delta'] for r in rows if r['type'] == 'response.audio.delta')
pcm = base64.b64decode(encoded, validate=True)
assert base64.b64encode(pcm).decode() == encoded == audio['data']
assert sha(pcm) == audio['sha256'] == proof['pcm_sha256']
samples = array.array('h', pcm)
if sys.byteorder == 'big': samples.byteswap()
assert len(samples) == proof['samples'] == len(pcm)//2 and len(pcm)==proof['pcm_bytes']
assert min(samples)<-50 and max(samples)>50
assert abs((sum(float(x)*x for x in samples)/len(samples))**.5-proof['rms'])<1e-8
for complete in ('response.audio.done','response.audio.transcript.done'):
    assert types.count(complete)==1 and rows[types.index(complete)].keys()=={'type','sequence_number'}
cursor=proof['resume_after']
assert types[cursor]=='response.audio.delta' and events('suffix')==rows[cursor+1:]
assert resource('foreign')['error'] and resource('unretained')['error']
separate=resource('nonstream')
assert separate['status']=='completed' and separate['store'] is False
assert separate['q4t_audio']['transcript']==text and separate['id']!=out['id']
assert sha(base64.b64decode(separate['q4t_audio']['data'],validate=True))==separate['q4t_audio']['sha256']
budget=resource('budget')
assert budget['status']=='incomplete' and budget['incomplete_details']['reason']=='max_output_tokens'
assert 'q4t_audio' not in budget and 0<budget['usage']['output_tokens']<=20
cancel=resource('cancelled')
assert cancel['status']=='cancelled' and cancel['id']==proof['cancel_id']!=out['id']
assert resource('cancel')['id']==cancel['id'] and 'q4t_audio' not in cancel
prefix=events('cancel-prefix')
journal=events('cancel-replay')
assert prefix[-1]['type']=='response.audio.delta' and journal[:len(prefix)]==prefix
assert [r['sequence_number'] for r in journal]==list(range(len(journal)))
assert not any(r['type'] in ('response.audio.done','response.completed') for r in journal)
assert cancel['usage']['output_tokens']>0
chat=resource('chat')
assert chat['choices'][0]['message']['audio']['transcript']==text
assert chat['usage']['completion_tokens_details']['audio_tokens']>0
assert chat['usage']['completion_tokens']==out['usage']['output_tokens']
assert chat['usage']['prompt_tokens']==out['usage']['input_tokens']
norm=lambda v: re.findall(r'[a-z]+',v.lower())
assert norm(resource('asr')['text'])==norm(word)==['hello','world']
assert proof['public_requests']==len(proof['http'])+7==20

coverage=read('coverage.json')
readers=read('readers.json')
prior_path = ROOT/coverage['previous_matrix']
assert sha(prior_path.read_bytes())==coverage['previous_matrix_sha256']
old=list(csv.DictReader(prior_path.open()))
previous=json.loads(prior_path.with_name('summary.json').read_bytes())
audio_tags={s for s in types if s.startswith('response.audio.')}
assert set(coverage['new_types'])==audio_tags and len(audio_tags)==4
assert set(coverage['remaining_types'])==set(previous['missing_types'])-audio_tags
assert coverage['previous_types']==previous['wire_types']==49
assert coverage['direct_types']==previous['wire_types']+len(audio_tags)==53
assert len({r['event'] for r in old})==coverage['declared_types']==59
assert set(readers)==set(proof['sdk_versions'])==set(coverage['official_consumers'])
assert len(readers)==6 and len(old)==354
for sdk,r in readers.items():
    assert r['id']==out['id'] and r['sha256']==sha(pcm) and r['transcript']==text
    assert [e['type'] for e in r['rows']]==types
    assert [e['sequence'] for e in r['rows']]==list(range(len(rows)))
    assert set(coverage['official_consumers'][sdk])==audio_tags
    for tag in audio_tags:
        classes={e.get('sdk_type','JavaScript object') for e in r['rows'] if e['type']==tag}
        assert set(coverage['official_consumers'][sdk][tag])==classes
        if sdk.startswith('python-'):
            assert classes=={'Response'+''.join(p.capitalize() for p in tag.split('.')[1:])+'Event'}

cpu=read('cpu.json')
assert len(set(cpu['responses']+cpu['chat']))==16 and cpu['schema_cases']==7
assert cpu['wire_schema']['replay']==len(rows) and cpu['wire_schema']['cancel-replay']==len(journal)
assert len(read('request-contract-before.json')['sdks'])==6
print(f'{len(rows)} events, {len(pcm)} PCM bytes, six SDKs, authenticated replay, cancellation and ASR verified.')
