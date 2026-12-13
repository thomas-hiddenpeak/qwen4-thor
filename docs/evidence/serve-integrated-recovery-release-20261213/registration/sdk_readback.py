"""Read sealed Assistant wire in the six pinned SDKs, without contacting a model."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
ACTORS = HERE.parent.parent / 'serve-assistant-client-readers-20261213'
sys.path.insert(0, str(HERE.parent))
from capacity_actor import parse_stream


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def case(path, request, sse, stored_message, stored_run=None):
    frames = parse_stream(sse)
    assert frames[-1][0]=='thread.run.completed'
    run = frames[-1][1]
    messages = [data for event, data in frames if event=='thread.message.completed']
    steps = [data['id'] for event, data in frames if event=='thread.run.step.created']
    assert messages==[stored_message] and (stored_run is None or run==stored_run)
    assert all(message['run_id']==run['id'] for message in messages)
    return dict(operation='create' if path=='/v1/threads/runs' else 'stream',
                path=path,request=request,sse=sse,run=run,steps=steps,messages=messages)


def cases(group):
    source = HERE / ('managed.http.tar.gz' if group=='managed' else 'optional-mps.tar.gz')
    result = {}
    with tarfile.open(source) as archive:
        if group=='managed':
            for role in ('primary','fallback'):
                sdk = json.load(archive.extractfile(role+'/sdk.json'))
                wire = json.loads(gzip.decompress(archive.extractfile(role+'/http.json.gz').read()))
                receipt = {v['name']:v for v in sdk['endpoint_receipts']}
                for name, message, run in [
                    ('stream',json.loads(wire['message']), None),
                    ('next_run',json.loads(wire['messages'])['data'][0],json.loads(wire['run']))]:
                    data=receipt[name]
                    result[role+'_'+name]=case(data['path'],json.loads(data['request']),wire[name],message,run)
        else:
            wire=json.loads(gzip.decompress(archive.extractfile('cross-recovery-04/typed-history.http.json.gz').read()))
            history=json.loads(wire['history']['body'])['data']
            for name, message in [('first',history[1]),('second',history[3])]:
                row=wire[name]
                result[name]=case('/v1'+row['path'],row['request'],row['body'],message,
                                  json.loads(wire['stored_'+name]['body']))
    return source,result


def inspect(group, execute=False):
    source, rows = cases(group)
    pins=json.loads((HERE/'packages.json').read_bytes())
    readers=['tools/serve_responses/stream_client.py','tools/serve_responses/stream_client.mjs']
    for role, pkg in pins.items():
        for name in readers:
            assert digest(ROOT/name)==pkg['client_files'][name]
    target=HERE/('sdk-'+group+'.json')
    if execute:
        plan=json.loads((ROOT/'build/stored-tool-wire/sdk-plan.json').read_bytes())
        def replay(sdk):
            version=plan['sdks'][sdk]
            argv=([version,'-IBWignore',ACTORS/'replay.py'] if sdk.startswith('python-')
                  else [plan['node'],ACTORS/'replay.mjs',version])
            run=subprocess.run(argv,input=json.dumps(rows).encode(),stdout=subprocess.PIPE,
                               cwd=ROOT,check=True,timeout=90)
            return sdk,json.loads(run.stdout)
        with ThreadPoolExecutor(4) as pool:
            results=dict(pool.map(replay,plan['sdks']))
        record=dict(source=digest(source),readers={n:digest(ROOT/n) for n in readers},
                    replay_sources={name:digest(ACTORS/name) for name in ('replay.py','replay.mjs')},
                    model_starts=0, network_requests=0,results=results)
        if target.exists():
            assert json.loads(target.read_bytes())==record
        else:target.write_text(json.dumps(record,indent=2)+'\n')
    data=json.loads(target.read_bytes())
    assert data['source']==digest(source) and data['network_requests']==data['model_starts']==0
    assert data['readers']=={n:digest(ROOT/n) for n in readers}
    assert data['replay_sources']=={n:digest(ACTORS/n) for n in ('replay.py','replay.mjs')}
    assert set(data['results'])=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    for name, sdk in data['results'].items():
        assert sdk['version']==name.split('-',1)[1] and set(sdk['cases'])==rows.keys()
        for key,row in sdk['cases'].items():
            assert row['messages']==1 and row['status']=='completed'
            assert row['requests']==(2 if name.startswith('python-') else 1)
    return len(rows)*10


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('group',choices=('managed','typed'))
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    print(inspect(args.group,args.execute),'SDK stream reads verified')
