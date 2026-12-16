"""Replay captured HTTPS bodies through installed SDK transports without network traffic."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
sys.path[:0] = [str(HERE), str(ROOT/'docs/evidence/serve-response-call-identity-20261214')]
import business
import sdk


def cases(wire):
    frames = business.events(wire['answer']['body'])
    resource = json.loads(wire['saved']['body'])
    req = wire['answer']['request']
    rows = {}
    for name in ('dispatch','saved'):
        raw = wire[name]['body']
        rows[name] = dict(resource=json.loads(raw), wire=raw, request=wire[name]['request'] or req,
                          events=[], valid=True, lookup=False, start=None)
    def add(name, events, start=None, lookup=False, valid=True):
        raw = ''.join('event: '+r['type']+'\r\ndata: '+json.dumps(r)+'\r\n\r\n' for r in events)
        if name == 'stream':
            raw = wire['answer']['body']
        rows[name] = dict(resource=resource, wire=raw, request=req, events=events,
                          valid=valid, lookup=lookup, start=start)
    add('stream',frames)
    for i in range(len(frames)-1):
        add('resume-'+str(i),frames[i+1:],start=i)
    add('lookup',frames[:4],lookup=True)
    for index in (2,3):
        changed = deepcopy(frames)
        changed[index]['item']['result']='different'
        add('changed-'+str(index),changed,valid=False)
    changed = deepcopy(frames)
    changed[-1]['response']['output'][0]['result']='different'
    add('changed-end',changed,valid=False)
    add('changed-lookup',frames[:4],lookup=True,valid=False)
    bad=deepcopy(resource)
    bad['output'][0]['result']='different'
    rows['changed-lookup']['resource']=bad
    return rows


if __name__ == '__main__':
    config, capture, out = map(Path,sys.argv[1:])
    wire=json.loads(gzip.decompress(capture.read_bytes()))
    rows=cases(wire)
    with patch.object(sdk,'cases',lambda:rows):
        result=sdk.run(json.loads(config.read_bytes()), sdk.fixtures())
    with out.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print({name: (sum(r.values()),len(r)-sum(r.values())) for name,r in result.items()})
