"""Vary the advertised representation length independently of complete JSON."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

ROOT=next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
PROOFS=ROOT/'docs/evidence'


def variants(raw):
    n=len(raw.encode())
    assert n>2
    cl='content-length'
    te='transfer-encoding'
    return {
        'exact': ({cl:str(n)},True),
        'absent': ({},True),
        'chunked': ({te:'chunked'},True),
        'zeroes': ({cl:'000'+str(n)},True),
        'short': ({cl:str(n+1)},False),
        'extra': ({cl:str(n-1)},False),
        'empty': ({cl:''},False),
        'sign': ({cl:'+'+str(n)},False),
        'comma': ({cl:str(n)+', '+str(n)},False),
        'ambiguous': ({cl:str(n),te:'chunked'},False),
        'too-long': ({cl:'1'*5000},False),
        'identity': ({cl:str(n+1),'content-encoding':'identity'},False),
    }


def cases(legacy=False):
    base=runpy.run_path(str(PROOFS/'serve-chat-incarnation-20261217/cases.py'))['cases']()
    out={}
    for kind,seed,pos in [('first','b',0),('last','b',1),('refusal','pressure-a',0)]:
        origin=deepcopy(base[seed])
        response=origin['steps'][pos]
        # Force a multi-byte code point without altering any positional IDs.
        if kind!='refusal':
            data=json.loads(response['body'])
            data['data'][0]['content']+='文'
            origin['original'][pos]['content']+='文'
            response['body']=json.dumps(data, ensure_ascii=False)+' '
        for label,(headers,valid) in variants(response['body']).items():
            case=deepcopy(origin)
            case['steps'][pos]['headers'].update(headers)
            if not valid and not legacy:
                case.update(outcome='503' if kind=='refusal' else 'invalid',
                            steps=case['steps'][:pos+1],original=None)
            out[kind+'-'+label]=case
    return out


def files():
    data=json.loads(gzip.decompress((PROOFS/'serve-file-list-memory-20261217/wire.json.gz').read_bytes()))
    out={}
    for label,wire in [('page','peer.wire'),('refusal','refused.wire')]:
        raw=data[wire]+' '
        for name,(fields,valid) in variants(raw).items():
            out[label+'-'+name]=dict(headers={'content-type':'application/json',**fields},
                page=label=='page',raw=raw,cancel=False,valid=valid,success=data['peer.wire'])
    return out
