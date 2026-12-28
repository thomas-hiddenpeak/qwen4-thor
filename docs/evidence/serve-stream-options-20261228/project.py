"""Compare submitted routes, results and checkpoints with the previous project lookup."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

PROJECT = Path(__file__).resolve().parent.parent/'serve-response-local-target-20261223'


def verify(observed):
    previous = json.loads(gzip.decompress((PROJECT/'after.json.gz').read_bytes()))
    assert observed['samples'] == previous['samples']
    rows = deepcopy(observed)
    changed = total = 0
    for tag, versions in rows['results'].items():
        for api, cases in versions.items():
            if api == 'version':
                continue
            for name, item in cases.items():
                total += 1
                if '/resume/' not in name or not item[1]:
                    continue
                old = previous['results'][tag][api][name]
                (verb, path), = item[1]
                (before, url), = old[1]
                assert verb == before == 'GET'
                first, last = urlsplit(url), urlsplit(path)
                assert first._replace(query='') == last._replace(query='')
                def params(parts):
                    return parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
                assert sorted(params(last)) == sorted(params(first) + [('include_obfuscation','false')])
                item[1] = old[1]
                changed += 1
    assert (total, changed) == (1440, 60)
    assert rows == previous
