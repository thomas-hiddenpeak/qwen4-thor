"""The same source in one projected page or one original row per page."""
from pathlib import Path
import hashlib
import json
from matrix import CID, inputs, page


def cases():
    observations = json.loads((Path(__file__).resolve().parent/'native-sources.json').read_bytes())
    result = {}
    for key, body in inputs():
        row = observations[key]
        source = json.dumps(body, separators=(',', ':')).encode()
        assert row['sha'] == hashlib.sha256(source).hexdigest()
        for original in (False, True):
            wire = page(body, original)
            pages = [wire]
            if original:
                pages = [dict(wire, data=[item], first_id=item['id'], last_id=item['id'],
                              has_more=i+1 < len(wire['data'])) for i,item in enumerate(wire['data'])]
            label = key+('-original' if original else '')
            result[label] = dict(id=CID, messages=body['messages'], pages=pages,
                                 valid=row['native'].startswith('source '))
    return result
