"""Reuse the byte-identical inputs decided by the native Chat CPU probe."""
from hashlib import sha256
from itertools import islice
from pathlib import Path
import gzip
import json
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-chat-audio-contract-20261217'
sys.path.insert(0, str(PRIOR))
from matrix import inputs, page

CID = 'chatcmpl_local'


def cases():
    native = json.loads(gzip.decompress((PRIOR / 'observations.json.gz').read_bytes()))['after']
    result = {}
    # Stop before the 25 MiB cases. Even a single unprojected page for
    # these would exceed the standalone readers' 32 MiB total wire budget.
    for name, body in islice(inputs(), 58):
        raw = json.dumps(body, separators=(',', ':')).encode()
        row = native[name]
        assert sha256(raw).hexdigest() == row['input']
        for original in (False, True):
            wire = page(body, original)
            for i, item in enumerate(wire['data']):
                item['id'] = 'chatmsg_' + sha256(f'{CID}:{i}'.encode()).hexdigest()
            wire.update(first_id=wire['data'][0]['id'], last_id=wire['data'][-1]['id'])
            pages = [wire]
            if original:
                pages = [dict(wire, data=[item], first_id=item['id'], last_id=item['id'],
                              has_more=i+1 < len(wire['data'])) for i, item in enumerate(wire['data'])]
            key = name + ('-original' if original else '')
            result[key] = dict(id=CID, pages=pages, messages=body['messages'],
                               valid=row['native'].startswith('200 '))
    return result
