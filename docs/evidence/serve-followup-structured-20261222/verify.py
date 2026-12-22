"""Check release decisions, per-call route selection and input-page order."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BUILD = runpy.run_path(str(HERE / 'cases.py'))
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
DATA = HERE / 'observed.json.gz'


def canonical(row):
    return json.dumps(row,sort_keys=True,separators=(',',':')).encode()


def collect(samples, sdk):
    assert set(sdk) == set(VERSIONS)
    payload = canonical(samples)

    def run(name):
        args = ([sdk[name],'-IB',HERE/'client.py',ROOT] if name.startswith('python-') else
                ['node',HERE/'client.mjs',ROOT,sdk[name]])
        return json.loads(subprocess.check_output(args,input=payload,timeout=90))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(VERSIONS,pool.map(run,VERSIONS),strict=True))


def check(samples, records):
    counts, requests = Counter(),Counter()
    assert set(records) == set(VERSIONS)
    assert len(samples) == 75
    for version, client in records.items():
        assert client['version'] == version.split('-')[1]
        for mode in (['node'] if version.startswith('node-') else ['sync','async_']):
            observed = client[mode]
            assert len(observed) == len(samples)*2
            for label, sample in samples.items():
                for beta in (False,True):
                    name = ('beta-' if beta else '') + label
                    value, received, structured, actions = observed[name]
                    stage = sample['outcome']
                    answer = (sample['expected'] if stage=='answer' else
                              None if stage=='no-answer' else stage)
                    assert canonical(value)==canonical(answer), (version,mode,name,value)
                    assert received is (stage in ('no-answer','answer','business-mismatch'))
                    assert structured is (stage in ('answer','business-mismatch'))
                    assert len(actions) == sample['calls'], (version,mode,name)
                    counts[stage] += 1
                    for index, (method, path, key, body) in enumerate(actions):
                        parsed = urlsplit(path)
                        assert not (parsed.scheme or parsed.netloc or parsed.fragment)
                        expected = {'beta':'true'} if beta else {}
                        if index == 0 and sample['lookup']:
                            assert method == 'POST' and parsed.path == '/v1/responses'
                            assert key == sample['key']
                            assert canonical(body) == canonical(dict(sample['body'], q4t_replay_only=True))
                        else:
                            assert method == 'GET' and key is None and body is None
                            target = '/v1/responses/' + sample['rid']
                            if index:
                                target += '/input_items'
                                expected.update(order='asc',limit=str(sample['limit']))
                            if index > 1:
                                expected['after'] = sample['pages'][index-2]['last_id']
                            assert parsed.path == target
                        assert sorted(parse_qsl(parsed.query,keep_blank_values=True)) == sorted(expected.items())
                        requests[method] += 1
    print(sum(counts.values()), dict(counts), dict(requests))
    assert counts == {'answer':360,'business-mismatch':360,'no-answer':80,
                      'rejected':580,'disconnect':80,'pending':40}
    assert requests == dict(POST=740,GET=3800)


def fixture(samples):
    sample = samples['get/allow/captured']
    return dict(reply=sample['reply'],submitted=sample['body'],review=sample['source']['review'][0],
                record=sample['record'],expected=sample['expected'])


def check_sdk_proposals(records):
    before = json.loads((HERE/'before-sdk.json').read_bytes())
    assert set(before) == set(VERSIONS[:4])
    labels = {beta+route+name for beta in ('','beta-') for route in ('get/','key/')
              for name in ('allow/approval-only','allow/ref-implicit','disavowed')}
    for version, modes in before.items():
        assert set(modes) == {'sync','async_'}
        for mode, rows in modes.items():
            assert set(rows) == labels
            for name, outcome in rows.items():
                value, received, structured, actions = records[version][mode][name]
                if name.endswith('/disavowed'):
                    assert outcome == [value,received,structured,len(actions)] == ['rejected',False,False,0]
                else:
                    assert outcome == ['business-mismatch',True,True,2]
                    assert isinstance(value,dict) and received and structured and len(actions)==2


def main():
    samples = BUILD['cases']()
    assert canonical(json.loads((HERE/'unit.json').read_bytes())) == canonical(fixture(samples))
    if len(sys.argv)==1:
        records = json.loads(gzip.decompress(DATA.read_bytes()))
    elif len(sys.argv)==3 and sys.argv[1]=='--collect':
        for origin in ('serve-followup-client-20261222','serve-chat-result-parts-20261222'):
            pin = json.loads((HERE.parent/origin/'readback.json').read_bytes())
            for path,digest in pin['files'].items():
                assert sha256((ROOT/path).read_bytes()).hexdigest()==digest,path
        records = collect(samples,json.loads(Path(sys.argv[2]).read_bytes()))
    else:
        raise SystemExit('Use --collect with the paths to all six SDKs, or no arguments')
    check(samples,records)
    check_sdk_proposals(records)
    if len(sys.argv)>1:
        DATA.write_bytes(gzip.compress(canonical(records),mtime=0))


if __name__ == '__main__':
    main()
