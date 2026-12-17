"""Transport variants of a real one-row response and a synthetic large page."""
import gzip
import json
from pathlib import Path


def cases(source):
    wire = json.loads(gzip.decompress(Path(source).read_bytes()))
    first = wire['first.wire']
    row = json.loads(first)['data'][0]
    row['filename'] = '资料-🐉.bin'
    good = json.dumps(dict(object='list', data=[row], first_id=row['id'], last_id=row['id'],
                           has_more=False), ensure_ascii=False, separators=(',', ':')).encode()
    ceiling = 65536 + 8192
    padded = good.ljust(ceiling)
    # Enough rows and bytes to exceed the simple Chat JSON reader limits.
    many = [dict(row,id=f'file_{k:05}', filename='x'*1024) for k in range(10000,0,-1)]
    full = json.dumps(dict(object='list', data=many, first_id=many[0]['id'],
                           last_id=many[-1]['id'], has_more=False),separators=(',', ':')).encode()
    split = good.index('🐉'.encode()) + 2
    special = good.replace('资料'.encode(), br'quotes\" : slashes\\ : \u003a')
    nested = good.replace(b'"object":"file"', br'"object":"file","obj\u0065ct":"file"')
    assert json.loads(special)['data'][0]['filename'].startswith('quotes" : slashes')
    assert nested != good and json.loads(nested) == json.loads(good)
    return dict(special=[special], nested=[nested], tail=[padded + b' ' * 65536, b'after rejection'],
                over_by_one=[padded + b' '], single=[good], split=[good[:split], good[split:]], exact=[padded],
                too_large=[padded+b' ', b' '*65536], partial=[good], range=[good],
                media=[good], malformed=[good[:-1]], encoding=[good.replace('资料'.encode(),b'\xff')],
                duplicate=[b'{"last_\\u0069d":"bogus",'+good[1:]],
                other=[b'{"data":[1],'+good[1:]], full=[full])
