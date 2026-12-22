"""Local two-turn SDK handoffs with real release reads, inotify and private operation directories."""
import asyncio
from contextlib import AsyncExitStack
from unittest.mock import patch
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT=Path.cwd()
HERE=Path(__file__).resolve().parent
ORIGIN=ROOT/'docs/evidence/serve-project-terminal-loss-20261221'
captured=runpy.run_path(str(ORIGIN/'matrix.py'))
lookup=captured['lookup']
VERSIONS=['2.8.1','2.33.0','3.42.1','3.55.1']
NODES=['6.34.0','7.47.0']


async def python(f,mode):
    import openai
    if openai.__version__.startswith('2.'):
        import httpx as http
    else:
        import httpx2 as http
    sync=mode=='sync'
    sends=[]
    rotated=False

    def rotate(phase):
        nonlocal rotated
        if phase!=f['fault']:
            return
        field={'call':'api_key','answer':'project','end':'organization','cache':'project'}[phase]
        setattr(api,field,'changed')
        rotated=True

    class Frames(http.SyncByteStream,http.AsyncByteStream):
        def __iter__(self):
            yield ''.join('data: '+json.dumps(event)+'\n\n' for event in f['events']).encode()
            rotate('end')

        async def __aiter__(self):
            for block in self:
                yield block

    def handle(req):
        assert req.url.host=='q4t.invalid' and req.headers['x-stainless-retry-count']=='0'
        assert req.headers['authorization']=='Bearer sample-credential'
        assert 'openai-project' not in req.headers and 'openai-organization' not in req.headers
        assert req.url.query==(b'beta=true' if f['settings']['beta'] else b'')
        if req.method=='GET':
            assert f['turn']=='resume' and req.url.path=='/v1/responses/'+f['answer']['id']
            sends.append('get')
            return http.Response(200,json=f['answer'])
        assert req.method=='POST' and req.url.path=='/v1/responses'
        body=json.loads(req.content)
        info=body['metadata']
        turn=info['turn']
        assert req.headers['idempotency-key']==info['job']+'-'+turn
        if body.get('q4t_replay_only'):
            assert f['turn']=='resume' and body==dict(f['first'][turn],q4t_replay_only=True)
            sends.append(turn+'-lookup')
        else:
            assert turn not in f['first']
            f['first'][turn]=body
            sends.append(turn)
        rotate(turn)
        if not body['stream']:
            return http.Response(200,json=dict(f['call'],metadata=info))
        assert body['input'][0]['call_id']==f['call']['output'][0]['call_id']
        for event in f['events']:
            if 'response' in event:
                event['response']['metadata']=info
        return http.Response(200,stream=Frames(),headers={'content-type':'text/event-stream'})

    async with AsyncExitStack() as stack:
        opts=dict(transport=http.MockTransport(handle),trust_env=False)
        conn=(stack.enter_context(http.Client(**opts)) if sync else
              await stack.enter_async_context(http.AsyncClient(**opts)))
        api=(openai.OpenAI if sync else openai.AsyncOpenAI)(
            api_key='sample-credential',base_url='https://q4t.invalid/v1',http_client=conn)
        app=lookup.ResponsesReleaseLookup(f['directory'],api,**f['settings'])
        try:
            if f['fault']=='cache':
                original=app._proof
                def rotate_before_return(*args):
                    value=original(*args)
                    rotate('cache')
                    return value
                stack.enter_context(patch.object(app,'_proof',side_effect=rotate_before_return))
            run=getattr(app,f['turn']+('' if sync else '_async'))
            proof=run(capabilities=f['caps']) if sync else await run(capabilities=f['caps'])
            result=proof['publication_revision']
        except ValueError as exc:
            assert rotated and 'scope changed' in str(exc),repr(exc)
            result='stopped'
        assert rotated==bool(f['fault'])
        return dict(sends=sends,result=result,version=openai.__version__)


async def exercise(mode,version,node,beta,issue,restore):
    f=captured['sample'](beta,beta,'same')
    assert f['events'].pop()['type']=='error'
    f['first']={}
    phases=[]
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, captured['watch'](f['settings']['record']) as poll:
        op=Path(tmp)/'operation'
        f['directory']=str(op)

        async def invoke(turn,fault,peer):
            f.update(turn=turn,fault=fault)
            if 'answer' in f['first']:
                f['answer']['metadata']=f['first']['answer']['metadata']
            if peer=='node':
                raw=subprocess.check_output(['node',HERE/'peer.mjs',node],input=json.dumps(f).encode(),timeout=20)
                item=json.loads(raw)
                f['first']=item.pop('first')
            else:
                item=await python(f,peer)
            reads=poll()
            assert reads in ([],[32,16]),reads
            phases.append(dict(item,actor=peer,reads=len(reads)//2,files=sorted(p.name for p in op.iterdir())))

        await invoke('start',None if issue in ('cache','clean') else issue,mode)
        if issue=='cache':
            await invoke('resume','cache',mode)
        if restore:
            peer='node' if mode!='node' else 'async'
            await invoke('resume',None,peer)
            await invoke('resume',None,mode)
        return phases


async def exercise_version(index,node,restore):
    import openai
    assert openai.__version__==VERSIONS[index]
    result={}
    for mode in (['sync','async','node'] if index<2 else ['sync','async']):
        for beta in (False,True):
            for fault in ['clean','call','answer','end','cache']:
                label=mode+('/beta/' if beta else '/ordinary/')+fault
                result[label]=await exercise(mode,VERSIONS[index],node,beta,fault,restore)
    print(json.dumps(result))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    if sys.argv[1]=='--child':
        asyncio.run(exercise_version(int(sys.argv[2]),sys.argv[3],sys.argv[4]=='after'))
    else:
        sdk=json.loads(Path(sys.argv[1]).read_bytes())
        stage=sys.argv[2]
        assert stage in ('before','after')
        result={}
        for i,ver in enumerate(VERSIONS):
            v='python-'+ver
            raw=subprocess.check_output([sdk[v],'-IB',__file__,'--child',str(i),sdk['node-'+NODES[i%2]],stage],
                                        timeout=165)
            result[v]=json.loads(raw)
            print(v,len(result[v]),flush=True)
        with Path(sys.argv[3]).open('xb') as out:
            out.write(gzip.compress(json.dumps(result,sort_keys=True).encode(),mtime=0))
