"""Check the SDK replay results, tool selection, cursor position and package identity."""
from pathlib import Path
import gzip
import hashlib
import json
import re
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE))
from identity_cases import cases


def read(name):
    raw=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def clients():
    old=read('../serve-chat-citation-history-20261218/readback.json')
    new=read('readback.json')
    assert new['previous_archive_sha256']==old['final_archive_sha256']
    assert new['final_archive_sha256']=='d2d0161eb736205b19dd269e74d40adc29a846f9a0d13643acae04fa0d41587d'
    assert len(new['files'])==8 and old['files'].keys()==new['files'].keys()
    assert {k for k in new['files'] if old['files'][k]!=new['files'][k]}==set(new['changed'])=={
        'tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py'}
    for name,digest in new['files'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest


def replay():
    evidence=read('observations.json.gz')
    inputs=cases()
    assert len(inputs)==26 and hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()==evidence['inputs']
    sdks=evidence['sdks']
    assert set(sdks)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                       'node-6.34.0','node-7.47.0'}
    for run in sdks.values():
        assert run['before'].keys()==inputs.keys()==run['after'].keys()
        good=fixed=0
        for name,case in inputs.items():
            before=run['before'][name]
            decision,seq,terminal,calls=run['after'][name]
            assert before[3]==calls==(['GET','GET'] if case['fallback'] else
                                      ['GET'] if case['get'] is not None else ['POST'])
            if case['valid']:
                assert decision==before[0]=='accepted' and before==run['after'][name]
                if case['events']:
                    assert terminal and seq==case['events'][-1]['sequence_number']
                good+=1
                continue
            assert not terminal and seq==(1 if case['events'] else None)
            if name.startswith('limit-one'):
                assert case['request']['max_tool_calls']==1
                assert before[0]==decision=='Native tool call budget exceeded'
            elif name=='hidden-over':
                assert before[0]==decision=='Invalid file search citation'
            else:
                assert before[0]=='accepted'
                assert decision==('Conflicting file search names' if name.startswith('two-')
                                  or name=='hidden-conflict' else 'Invalid file search citation')
                fixed+=1
        assert (good,fixed)==(11,12)


def reports():
    logs=read('reports.json.gz')
    js=logs.pop('tools/serve_responses/test_stream_client.mjs')
    assert '# pass 215\n# fail 0\n# cancelled 0\n# skipped 0' in js
    assert 'hidden hits preserve native file identity' in js
    assert 'test_hidden_hits_preserve_native_file_identity' in logs['tools/serve_responses/test_stream_client.py']
    assert len(logs)==2 and all(v.endswith('\nOK\n') for v in logs.values())
    assert 215+sum(int(re.search(r'Ran (\d+) tests',v)[1]) for v in logs.values())==480


if __name__=='__main__':
    assert __debug__
    clients()
    replay()
    reports()
    print('6 SDK versions, 156 paired reads, 72 false accepts corrected, 480 regression tests')
