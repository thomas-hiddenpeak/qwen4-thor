"""Reconcile a live programmatic Python file link with its downloaded bytes."""
import gzip
import hashlib
import json
import sys
from pathlib import Path


HERE=Path(__file__).resolve().parent


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    result=json.loads((HERE/'result.json').read_bytes())
    lease=json.loads((HERE/'lease.json').read_bytes())
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['nvml_session']['worker_reaped']
    assert result['status']=='PASS' and result['starts']==1 and result['model_exit']==0
    sys.path.insert(0,str(HERE.parents[2]))
    from tools.evalscope.nvml_process_query import verify_lease_samples
    samples=[json.loads(line) for line in gzip.decompress((HERE/'nvml.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease,samples)
    assert {pid for sample in samples for pid in sample['pids']}=={result['pid']} and samples[-1]['pids']==[]

    assert result['protected_unchanged'] and result['ports_free'] and len(result['protected'])==13
    issued=HERE.parent/'serve-python-runtime-release-20261212/issued.json'
    receipt=json.loads(issued.read_bytes())['publication']
    business=result['business']
    assert receipt['publication_revision']==result['registered_revision']==business['revision']
    assert receipt['primary']==result['manifest'] and receipt['engine']==result['engine']
    assert result['business']['receipt_sha256']==sha(issued.read_bytes()) and business['model_requests']==1
    raw=json.loads(gzip.decompress((HERE/'http.json.gz').read_bytes()))
    names=['upload','live','stored','replay','metadata','content','foreign','absent']
    assert list(raw)==names and [x['name'] for x in business['requests']]==names
    assert [x['status'] for x in business['requests']]==[200]*6+[404,404]
    assert [x['sha256'] for x in business['requests']]==[sha(raw[k].encode()) for k in names]
    def frames(wire):return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: ')]
    active=frames(raw['live'])
    assert active==frames(raw['replay']) and [e['sequence_number'] for e in active]==list(range(business['frames']))
    stored=json.loads(raw['stored'])
    assert active[-1]['type']=='response.completed' and active[-1]['response']==stored and stored['id']==business['response']
    items=stored['output']
    pick=lambda k: next(i for i in items if i['type']==k)
    parent,child,out=(pick(k) for k in ('program','code_interpreter_call','program_output'))
    assert parent['call_id']==out['call_id']==business['parent'] and child['id']==business['child']
    msg=pick('message')['content'][0]
    annotation,=msg['annotations']
    event,=[e for e in active if e['type']=='response.output_text.annotation.added']
    assert event['annotation']==annotation==business['annotation']
    meta=json.loads(raw['metadata'])
    assert meta['id']==annotation['file_id'] and meta['container_id']==annotation['container_id']==child['container_id']
    assert annotation['filename']=='release.txt' and annotation['type']=='container_file_citation'
    link='sandbox:'+meta['path']
    assert link=='sandbox:/mnt/data/release.txt' and msg['text'][annotation['start_index']:annotation['end_index']]==link
    expected=dict(revision=receipt['publication_revision'],artifact=link)
    assert all(json.loads(v)==expected for v in (msg['text'],child['outputs'][0]['logs'],out['result']))
    content=f"release {receipt['publication_revision']}\nprimary {receipt['primary']}\n".encode()
    assert raw['content'].encode()==content and meta['bytes']==len(content)
    errors=[json.loads(raw[k])['error']['code'] for k in ('foreign','absent')]
    assert errors[0]==errors[1] and all(receipt['primary'] not in raw[k] for k in ('foreign','absent'))
    print('Verified one real generation, file citation, all eight requests, immutable download and cross-tenant responses.')


if __name__=='__main__':
    main()
