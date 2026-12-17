"""Use native success bodies and place native error parameters in SDK error envelopes."""
import gzip
import json
from pathlib import Path


def fixtures():
    here = Path(__file__).resolve().parent
    root = next(p for p in here.parents if (p/'docs/evidence').is_dir())
    evidence = root/'docs/evidence/serve-conversation-delete-retry-20261218'
    wire = json.loads(gzip.decompress((evidence/'wire.json.gz').read_bytes()))
    native = json.loads(gzip.decompress((here/'native-results.json.gz').read_bytes()))['after']
    rows = []
    for row in native:
        param = None
        reply = row['data']
        if row['status'] != 200:
            param = reply['param']
            reply = {'error': {'message': 'invalid fixture', 'code': row['code'], 'param': param,
                               'type': 'invalid_request_error'}}
        rows.append(dict(name=row['case'], target='/v1/conversations/conv_probe/items'+row['query'],
                         request=row['body'], status=row['status'], reply=reply, param=param))
    return dict(rows=rows, capabilities=json.loads(wire['capabilities.wire']))
