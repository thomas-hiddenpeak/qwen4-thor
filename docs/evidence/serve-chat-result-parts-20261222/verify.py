"""Check original and new Chat clients against the same native message shapes."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BUILD = runpy.run_path(str(HERE/'cases.py'))
TAGS = BUILD['HISTORY']['TAGS']
OLD = HERE.parent/'serve-tool-key-inputs-20261222'
DATA = HERE/'observed.json.gz'
STRICT = {'typed','plain','legacy-null'}
NATIVE = STRICT | {'omitted','mixed','empty','error','short','long'}


def canonical(item):
    return json.dumps(item,sort_keys=True,separators=(',',':')).encode()


def native(samples, probe):
    from tools.serve_protocol.check_contract import load_validators
    validators = load_validators()
    results = {}
    for kind in ('chat','preflight'):
        bodies = [s['body'] if kind == 'chat' else dict(request=s['body']) for s in samples.values()]
        payload = ''.join(json.dumps(dict(kind=kind,raw=json.dumps(b),report_plan=True,
                                           session_cache=True,prefix_cache=True))+'\n' for b in bodies)
        job = subprocess.run([probe],input=payload,text=True,capture_output=True,timeout=20,check=True)
        assert not job.stderr
        results[kind] = {n:dict(schema=validators[kind].is_valid(body),native=json.loads(line))
                         for n,body,line in zip(samples,bodies,job.stdout.splitlines(),strict=True)}
    return results


def collect(work, sdk, samples, pins):
    assert set(sdk) == set(TAGS)
    for side, proof in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == proof['final_archive_sha256']
        assert {name:sha256((work/side/name).read_bytes()).hexdigest()
                for name in proof['files']} == proof['files']
    payload = canonical(samples)

    def run(job):
        side, name = job
        args = ([sdk[name],'-IB',HERE/'client.py',work/side,side] if name.startswith('python-')
                else ['node',HERE/'client.mjs',work/side,side,sdk[name]])
        return json.loads(subprocess.check_output(args,input=payload,timeout=45,cwd=work/side))

    rows = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for side in ('old','new'):
            rows[side] = dict(zip(TAGS,pool.map(run,[(side, tag) for tag in TAGS]), strict=True))
    probe = work/'native/contract_probe'
    return dict(sdk=rows,planning=native(samples,probe),probe=sha256(probe.read_bytes()).hexdigest(),
                packages={k:v['final_archive_sha256'] for k,v in pins.items()})


def verify(report, samples, pins):
    assert report['packages'] == {k:v['final_archive_sha256'] for k,v in pins.items()}
    assert report['probe'] == json.loads((HERE/'native.json').read_bytes())['binary_sha256']
    assert set(report['planning']) == {'chat','preflight'}
    assert len(samples) == 21 and len(NATIVE) == 9
    for route, records in report['planning'].items():
        assert records.keys() == samples.keys()
        for name, row in records.items():
            planned = name in NATIVE
            audio = name in ('short','long')
            value = row['native']
            assert row['schema'] is planned and ('plan' in value) == planned, (route,name)
            assert value['accepted'] is (planned and not audio)
            if audio:
                assert value['response']['error']['message'] == 'Audio history must be resolved before rendering'
            if name.endswith('-null') and name not in ('legacy-null','invalid-content-null'):
                assert value['response']['error']['param'].endswith('.content[0].type')
    assert set(report['sdk']) == {'old','new'}
    for side, clients in report['sdk'].items():
        assert set(clients) == set(TAGS)
        for tag,item in clients.items():
            assert item['version'] == tag.split('-')[1] and item['observations'].keys() == samples.keys()
            for name, sample in samples.items():
                expected = dict(default='accepted' if name in STRICT else 'rejected')
                if name in NATIVE:
                    expected.update(read=sample['restored'],damaged='rejected')
                if side == 'new':
                    expected['native'] = 'accepted' if name in NATIVE else 'rejected'
                    if name in NATIVE:
                        expected['wire'] = sample['body']
                assert canonical(item['observations'][name]) == canonical(expected), (side,tag,name)
    print('21 Chat and 21 preflight shapes, 252 archive/SDK cases, 54 POSTs, 108 restored and 108 damaged pages')


def main():
    pins = {side:json.loads((p/'readback.json').read_bytes()) for side,p in [('old',OLD),('new',HERE)]}
    samples = BUILD['cases']()
    for name in NATIVE:
        samples[name].update(BUILD['projected'](name,samples[name]))
    if len(sys.argv) == 1:
        report = json.loads(gzip.decompress(DATA.read_bytes()))
    elif len(sys.argv) == 3:
        report = collect(Path(sys.argv[1]).resolve(),json.loads(Path(sys.argv[2]).read_bytes()),samples,pins)
    else:
        raise SystemExit('Provide the work directory and SDK paths or neither')
    verify(report,samples,pins)
    if len(sys.argv) == 3:
        DATA.write_bytes(gzip.compress(canonical(report),mtime=0))


if __name__ == '__main__':
    main()
