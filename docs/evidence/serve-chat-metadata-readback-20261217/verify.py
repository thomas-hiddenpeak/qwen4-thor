"""Verify exact-target metadata lookup and Chat framing from preserved offline observations."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

here=Path(__file__).resolve().parent
root=here.parents[2]
sys.path.insert(0,str(here))
from cases import framing, writes, creation, history


def read(path):
    return json.loads(path.read_bytes())


def validate():
    package=read(here/'readback.json')
    base=read(here.parent/creation/'readback.json')
    assert package['previous_archive_sha256']==base['final_archive_sha256']!=package['final_archive_sha256']
    assert package['files'].keys()==base['files'].keys() and len(package['files'])==8
    diff={name for name,sha in package['files'].items() if sha!=base['files'][name]}
    assert diff==set(package['changed'])=={
        'tools/serve_responses/stream_client.'+ext for ext in ('py','d.mts','mjs')
    } | {'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs'}
    for name,sha in package['files'].items():
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==sha
    for stage in (history,creation):
        folder=here.parent/stage
        checks=read(folder/'change-validation.json')['artifacts']
        for name in ('wire.json.gz','requests.json.gz'):
            path=folder/name
            assert hashlib.sha256(path.read_bytes()).hexdigest()==checks[str(path.relative_to(root))]
    with gzip.open(here/'results.json.gz') as f:
        data=json.load(f)
    count=0
    for cmd in data['commands']:
        path=Path(cmd[-1])
        log=data['logs'][f'check-{path.parent.name}-{path.name}.log']
        if path.suffix=='.py':
            assert log.rstrip().endswith('OK')
            count+=int(re.search(r'^Ran (\d+) tests ',log,re.M)[1])
        elif path.suffix=='.mjs':
            assert all('# '+field+' 0' in log for field in ('fail','cancelled','skipped','todo'))
            count+=int(re.search(r'^# pass (\d+)',log,re.M)[1])
        else:
            assert path.name=='--check-semantics' and not log
    assert count==802 and len(data['commands'])==len(data['logs'])==11
    assert 'generated contract drift' in data['initial']
    sdks={'node-6.34.0','node-7.47.0','python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1'}
    results=data['results']
    assert len(results)==18
    assert len(framing())==9
    for old in (True,False):
        side='before' if old else 'after'
        case=writes(old)
        expected=[[r['name'],r['expect'],int(r['send'])] for r in case['rows']]
        assert expected[0][1:]==(['protocol',0] if old else ['ok',1])
        assert expected[1][1:]==(['protocol',0] if old else ['stored_chat_history_changed',1])
        assert expected[2][1:]==(['protocol',0] if old else ['disconnect',1])
        assert sum(c[-1] for c in expected)==(1 if old else 7)
        for name in sdks:
            modes=('sync','async') if name.startswith('python') else ('node',)
            assert results[f'{side}-metadata-{name}']==dict(sdk=name,cases={m:expected for m in modes})
        for name in ('standalone','node-6.34.0','node-7.47.0'):
            observed=results[f'{side}-length-{name}']
            assert observed=={name:{c['name']:'answer' if old or not c['delta'] else 'length' for c in framing()}}
    print(count,'tests, 70 paired metadata cases, 27 paired length cases, zero GPU starts')


if __name__=='__main__':
    if not __debug__:raise SystemExit('Assertions required')
    validate()
