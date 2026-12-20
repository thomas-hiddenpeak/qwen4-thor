"""Reproduce transport AbortError at the SDK boundary, including after a terminal."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent/'serve-sse-wire-20261220'


def samples():
    control = runpy.run_path(str(ORIGINAL/'verify.py'))['CASES']
    rows = []
    for case in control['rows']:
        if not case['name'].endswith('/original'):
            continue
        raw = case['raw']
        base = case['name'].split('/')[0]
        for name, tail in [('plain',raw), ('done',raw+'data: [DONE]\n\n'),
                           ('started',raw[:-4].rsplit('\r\n\r\n',1)[0]+'\r\n\r\n')]:
            for signal in ('aborted','complete'):
                rows.append(dict(case,raw=tail,name=base+'/'+name+'/'+signal,split=43,
                                 result='disconnect' if signal=='aborted' else 'ok'))
    return dict(rows=rows,capabilities=control['capabilities'])


def observe(work, sdks, root):
    code = (ORIGINAL/'read.mjs').read_text()
    assert code.count("controller.error(new Error('lost'));") == 1
    code = code.replace("controller.error(new Error('lost'));",
                        "controller.error(new DOMException('lost','AbortError'));")
    code = code.replace("else if (e.message === 'lost')", "else if (e.name === 'AbortError') outcome = 'abort';\n    else if (e.message === 'lost')")
    dest = work/'abort.mjs'
    if not dest.exists():
        with dest.open('x') as f:
            f.write(code)
    assert dest.read_text() == code
    data = json.dumps(samples()).encode()
    return {name:json.loads(subprocess.check_output(['node',dest,root,sdks[name]],input=data,timeout=30))
            for name in ('node-6.34.0','node-7.47.0')}


def verify():
    prior = runpy.run_path(str(ORIGINAL/'verify.py'))
    data = json.load(gzip.open(HERE/'abort.json.gz'))
    first = json.loads((HERE/'first-review.json').read_bytes())
    now = json.loads((HERE/'readback.json').read_bytes())
    assert first['final_archive_sha256'] == '69e144dc4f22ea1f21cc85b28e574627ca7526457f1f94677162537af7a883e2'
    assert first['previous_archive_sha256'] == now['previous_archive_sha256']
    assert first['files'].keys() == now['files'].keys()
    assert [k for k,h in now['files'].items() if h != first['files'][k]] == ['tools/serve_responses/stream_client.mjs']
    assert set(data) == {'before','after'}
    cases = samples()['rows']
    for phase,reports in data.items():
        assert set(reports) == {'node-6.34.0','node-7.47.0'}
        for tag,report in reports.items():
            assert report['version'] == tag[5:]
            assert len(cases) == 24 and {c['name'] for c in cases} == report['async_'].keys()
            for case in cases:
                name = case['name']
                item = report['async_'][name]
                assert item[0] == prior['expected'](case,item[0][1])
                resume = case['action'] == 'resume'
                aborted = name.endswith('/aborted')
                verdict = 'protocol' if '/started/' in name else 'ok'
                if phase == 'after' and aborted:
                    verdict = 'abort'
                cursor = (9 if verdict=='ok' else 1) if resume else None
                assert item[1:] == [verdict,cursor,verdict=='ok' if resume else None,['lost' if aborted else 'eof']]
    print('48 Node pairs: 16 false completions fixed, 24 original aborts surfaced')


if __name__ == '__main__':
    work,config,root=map(Path,sys.argv[1:])
    values = observe(work,json.loads(config.read_bytes()),root)
    for name,digest in json.loads((HERE/'readback.json').read_bytes())['files'].items():
        assert sha256((root/name).read_bytes()).hexdigest() == digest
    assert values == json.load(gzip.open(HERE/'abort.json.gz'))['after']
    verify()
