"""Check original HTTP responses and the capacity-specific recovery records offline."""
import base64
import copy
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import ledger, profile_live_reuse as reuse


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check_http(wire, sdk, issued):
    expected = json.loads(issued)['publication']['publication_revision']
    full = sdk['mode'] == 'full'
    assert sdk['mode'] in ('full', 'light')
    assert sdk['requests'] == len(wire) == (12 if full else 6)
    assert sdk['model_requests'] == (3 if full else 1)
    assert [r['status'] for r in wire] == sdk['statuses']
    for r in wire:
        assert sha(r['body'].encode()) == r['body_sha256']
    upload = json.loads(wire[0]['body'])
    assert wire[0]['path'] == '/v1/uploads' and upload['id'] == sdk['upload_id']
    assert wire[0]['json']['mime_type'] == 'Application/JSON; charset=UTF-8; profile="Q4T;Release"'
    assert wire[0]['json']['bytes'] == len(issued) == sdk['bytes']
    parts = [json.loads(r['body'])['id'] for r in wire if r['path'].endswith('/parts')]
    assert len(set(parts)) == len(parts) == (2 if full else 1)
    finish = [r for r in wire if r['path'].endswith('/complete')]
    assert len(finish) == (2 if full else 1)
    for row in finish:
        assert row['json'] == {'md5': hashlib.md5(issued).hexdigest(), 'part_ids': parts}
        uploaded = json.loads(row['body'])
        assert uploaded['status'] == 'completed' and uploaded['file']['id'] == sdk['file_id']
    downloads = [r for r in wire if r['path'] == '/v1/files/' + sdk['file_id'] + '/content']
    assert downloads[0]['status'] == 200 and downloads[0]['owner'] == 'alpha'
    assert downloads[0]['body'].encode() == issued and sdk['uploaded_sha256'] == sha(issued)
    if full:
        assert len(downloads) == 2 and downloads[1]['owner'] == 'beta' and downloads[1]['status'] == 404
    chats = [r for r in wire if r['path'] == '/v1/chat/completions']
    assert len(chats) == sdk['model_requests']
    if full:
        choice = json.loads(chats[0]['body'])['choices'][0]
        assert choice['finish_reason'] == 'tool_calls'
        call, = choice['message']['tool_calls']
        assert call['id'] == sdk['call_id'] and call['function']['name'] == 'read_release'
        assert json.loads(call['function']['arguments']) == {}
        stored = json.loads(chats[1]['body'])
        assert stored['id'] == sdk['stored_id'] and stored['choices'][0]['finish_reason'] == 'stop'
        assert json.loads(stored['choices'][0]['message']['content']) == sdk['json_answer'] == {'revision': expected}
        messages, = [json.loads(r['body'])['data'] for r in wire if r['path'].startswith('/v1/chat/completions/' + sdk['stored_id'] + '/messages')]
        mixed, = [r for r in messages if any(p['type'] == 'refusal' for p in r.get('original_content_parts', []))]
        assert mixed['original_content_parts'] == chats[0]['json']['messages'][1]['content']
        assert (mixed['content'], mixed['refusal']) == ('Reviewed. Read access granted.', 'No writes.')
        reply, = [r for r in messages if r['role'] == 'tool']
        assert reply['tool_call_id'] == call['id'] and json.loads(reply['content']) == {'revision': expected}
    stream = chats[-1]
    messages = stream['json']['messages']
    reply, = [r for r in messages if r['role'] == 'tool']
    assert reply['tool_call_id'] == sdk['call_id'] and json.loads(reply['content']) == {'revision': expected}
    payloads = [line[5:].strip() for line in stream['body'].splitlines() if line.startswith('data:')]
    assert payloads[-1] == '[DONE]' and payloads.count('[DONE]') == 1
    chunks = [json.loads(raw) for raw in payloads[:-1]]
    choices = [choice for chunk in chunks for choice in chunk['choices']]
    assert [c['finish_reason'] for c in choices if c.get('finish_reason')] == ['stop']
    assert json.loads(''.join(c['delta'].get('content') or '' for c in choices)) == sdk['stream_answer'] == {'revision': expected}
    assert [c['usage'] for c in chunks if c.get('usage')] == [sdk['usage']] and sdk['usage']['completion_tokens'] > 0
    removal = json.loads(wire[-1]['body'])
    assert wire[-1]['method'] == 'DELETE' and removal['deleted'] and removal['id'] == sdk['file_id']


def main():
    read = lambda p: json.loads(p.read_bytes())
    issued = (HERE.parent / 'serve-video-software-codecs-20261211/issued.json').read_bytes()
    result = read(HERE / 'device.json')
    physical = json.loads(gzip.decompress((HERE / 'capacity.http.json.gz').read_bytes()))
    lease = read(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['lease_inherited_by_child']
    assert lease['nvml_session']['worker_reaped'] and result['lease_sha256'] == sha((HERE/'lease.json').read_bytes())
    assert result['actor_sha256'] == sha((HERE/'business.mjs').read_bytes())
    assert result['source_sha256'] == sha(issued) and len(result['protected']) == 20
    restored = read(HERE/'restored.json')
    assert {d['verified_native_inputs'] for d in restored.values()} == {1131}
    seen = set()
    for role in ('primary', 'fallback'):
        found = result['programs'][role]
        assert restored[role]['source'] == found['source']
        assert sha((HERE/(role+'-source.bundle')).read_bytes()) == restored[role]['bundle_sha256']
        seen.add((restored[role]['parent'], found['source'], found['engine']))
        material = read(HERE/(role+'-material.json'))
        assert found['material_sha256'] == sha((HERE/(role+'-material.json')).read_bytes())
        row, = [r for r in reuse.CHAT_UPLOADS_PROFILES.values() if r['acceptance'] == found['material_sha256']]
        assert row['ingress'] == found['ingress']
        for cap in ('primary','light'):
            c = physical[role][cap]
            job = c['execution']
            witness = material['witnesses'][cap]
            assert row['witnesses'][cap] == ledger.digest(witness)
            assert row['reviewed'][cap] == read(HERE/(role+'-verification.json'))['profile_hashes'][cap]
            assert job['engine'] == witness['engine'] == found['engine'] and job['protocol'] == found['protocol']
            assert job['registered_unchanged'] and job['model_exit'] == 0 and job['ports_free']
            assert job['pid'] == witness['model_pid'] and job['starts'] == 1
            wire = base64.b64decode(c['http_gz'], validate=True)
            sdk_raw = c['sdk'].encode()
            assert sha(wire) == witness['wire_sha256'] and sha(sdk_raw) == witness['sdk_sha256']
            sdk = json.loads(sdk_raw)
            assert sdk['version'] == ('7.47.0' if role == 'primary' else '6.34.0')
            assert sdk['mode'] == ('full' if cap == 'primary' else 'light')
            check_http(json.loads(gzip.decompress(wire)), sdk, issued)
            record = {'profile':cap, 'identity':{'binary_sha256':job['engine'],'protocol_sha256':job['protocol']},
                      'environment':material['environment'], 'business':{'live':{'observation':witness,
                      'acceptance_sha256':row['acceptance'],'evidence_sha256':{row['receipt']:row['witnesses'][cap]}}}}
            for bad in (False, True):
                probe = copy.deepcopy(record)
                if bad:
                    probe['business']['live']['observation']['customer']['revision'] += 1
                try:
                    reuse.scoped_live_witness(probe, row['witnesses'], row['receipt'], row['acceptance'], 'Chat and Uploads')
                except ValueError:
                    assert bad
                else:
                    assert not bad
    assert len(seen) == 2 and len({v[2] for v in seen}) == 2
    assert (result['starts'], result['model_requests'], result['public_requests']) == (4, 8, 40)
    print('Verified four native capacities, two recovery lineages, eight generations and original upload/Chat HTTP.')


if __name__ == '__main__':
    main()
