"""Verify the original native HTTPS responses for the two opposite video sequences."""
import base64
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def output_text(response):
    require(response['status'] == 'completed', 'incomplete model result')
    messages = [v for v in response['output'] if v['type'] == 'message']
    require(len(messages) == 1 and messages[0]['role'] == 'assistant', 'assistant result')
    return ''.join(v['text'] for v in messages[0]['content'] if v['type'] == 'output_text')


def check_case(case, source):
    sdk = case['sdk']
    require(sdk['status'] == 'PASS' and sdk['quality'], 'SDK outcome')
    routes = [('upload','/v1/files',200),('count','/v1/responses/input_tokens',200),
              ('hevc-json','/v1/responses',200),('av1-sse','/v1/responses',200),
              ('delete','/v1/files/'+sdk['uploaded'],200),('truncated','/v1/responses/input_tokens',400)]
    require([(r['name'],r['path'],r['status']) for r in sdk['wire']] == routes, 'HTTP routes')
    data = {}
    for row in sdk['wire']:
        raw = base64.b64decode(case['responses'][row['name']], validate=True)
        require(len(raw) == row['bytes'] and sha(raw) == row['sha256'], 'wire hash')
        require(re.fullmatch('req-[0-9a-f]{32}', row['trace']), 'request identifier')
        data[row['name']] = raw
    file = json.loads(data['upload'])
    require(file['id'] == sdk['uploaded'] and file['bytes'] == source['one.mp4']['bytes'], 'upload size')
    count = json.loads(data['count'])['input_tokens']
    first = json.loads(data['hevc-json'])
    require(first['id'] == sdk['ids'][0] and count > 0 and count == first['usage']['input_tokens'] ==
            sdk['input_count'] == sdk['generated_input_tokens'], 'input count')
    require(json.loads(output_text(first)) == {'start':'red','end':'blue'}, 'HEVC time order')
    events = []
    for block in re.split(rb'\r?\n\r?\n', data['av1-sse']):
        payload = b'\n'.join(line[5:].lstrip() for line in block.splitlines() if line.startswith(b'data:'))
        if payload and payload != b'[DONE]':
            events.append(json.loads(payload))
    require([{'type':x['type'],'sequence':x['sequence_number']} for x in events] == sdk['events'], 'SDK vs wire SSE')
    require(bool(events) and events[-1]['type']=='response.completed' and
            sum(x['type']=='response.completed' for x in events)==1, 'SSE terminal')
    positions=[x['sequence_number'] for x in events]
    require(positions==sorted(set(positions)), 'SSE sequence')
    completed=events[-1]['response']
    text=''.join(x['delta'] for x in events if x['type']=='response.output_text.delta')
    require(completed['id']==sdk['ids'][1] and text==output_text(completed), 'SSE text')
    require(json.loads(text)=={'start':'blue','end':'red'}, 'AV1 reverse time order')
    deleted=json.loads(data['delete'])
    require(deleted['id']==file['id'] and deleted['deleted'], 'file deletion')
    require(json.loads(data['truncated'])['error']['code']=='invalid_file_video', 'malformed input')
    require(sdk['inputs']==[source['one.mp4']['sha256'],source['two.webm']['sha256']], 'media identity')
    return [r['trace'] for r in sdk['wire']]


def verify(record, capture):
    require(sha(capture)==record['capture_sha256'], 'public capture')
    cases=json.loads(gzip.decompress(capture))
    require(set(cases)=={'primary','fallback'}, 'independent programs')
    all_traces=[]
    for role, profiles in cases.items():
        require(set(profiles)=={'primary','light'}, 'capacity profiles')
        for cap,case in profiles.items():
            require(case['sdk']['version']==('6.34.0' if role=='primary' else '7.47.0'), 'pinned SDK')
            all_traces.extend(check_case(case,record['clips']))
            job=record['cases'][role][cap]
            require(job['role']==role and job['profile']==cap and job['starts']==1 and job['model_exit']==0 and
                    job['ports_free'] and job['registered_unchanged'] and job['model_requests']==2 and job['http_requests']==7, 'cleanup and scope')
    require(len(set(all_traces))==len(all_traces)==24, 'independent behavior traces')
    require(record['model_starts']==4 and record['model_requests']==8 and record['public_http_requests']==28, 'total including capability reads')


if __name__ == '__main__':
    root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
    verify(json.loads((root/'device.json').read_bytes()),(root/'device.http.json.gz').read_bytes())
    print('Four native configurations verified against original JSON and SSE responses.')
