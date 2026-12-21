"""Keep the previous transport plan, then vary only the score or the membership predicate."""
from pathlib import Path
import json
import runpy

PREVIOUS = Path(__file__).resolve().parent.parent/'serve-search-history-decimals-20261222'


def rows():
    for key, case in runpy.run_path(str(PREVIOUS/'cases.py'))['cases']():
        yield key, case
        rule = key.split('/')[1]
        if rule == 'strict-floor':
            def above(data):
                return data.replace('"score":0.7', '"score":0.7000000000000001')
            high = dict(case, wire=above(case['wire']), saved=above(case['saved']), valid=True)
            assert all(hit['score'] == 0.7000000000000001 for hit in json.loads(
                high['saved'])['output'][0]['results'])
            yield key.replace('/strict-floor/', '/above/'), high
        elif rule == 'larger':
            for op in ('in', 'nin'):
                old = '"type":"gte","key":"rank","value":0.70000000000000001'
                new = '"type":"'+op+'","key":"rank","value":[0.70000000000000001,"other"]'
                assert case['page'].count(old) == 1
                yield key.replace('/larger/', '/precise-'+op+'/'), dict(
                    case, page=case['page'].replace(old, new), valid=op == 'nin')
