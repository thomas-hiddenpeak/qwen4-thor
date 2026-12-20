"""Compare the first and corrected bundles for the independent review findings."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FIRST = 'a68c6250034eb34a3848150266973c619968490db23a5c758c6e5a07c30dc07f'
SECOND = 'cc8cd364f8e6af84b2b13324c00a9412db8ba64482c48b6ec6f3547a8bc77896'
DATA = HERE/'review.json'
PYTHON = """
import json,sys
sys.path.insert(0,sys.argv[1])
from stream_client import response_tool_outputs as build, ResponseStreamProtocolError
observed = {}
for key, (req,res,history,value,_) in json.load(sys.stdin).items():
    try:
        result, = build(res,{'fee':value},request=req,response_id='resp_1',tool_history=history)
        assert result['call_id']=='fee' and result['output']==value
        assert result.get('caller')==res['output'][-1].get('caller')
        observed[key] = True
    except ResponseStreamProtocolError:
        observed[key] = False
print(json.dumps(observed))
"""
NODE = """
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const api = await import(pathToFileURL(process.argv[1]+'/stream_client.mjs'));
const observed = {};
for (const [key,[request,res,toolHistory,value]] of Object.entries(JSON.parse(readFileSync(0)))) {
  try {
    const [row] = api.responseToolOutputs(res,new Map([['fee',value]]),{request,responseId:'resp_1',toolHistory});
    assert.deepEqual([row.call_id,row.output,row.caller],['fee',value,res.output.at(-1).caller]);
    observed[key] = true;
  } catch (err) {
    if (!(err instanceof api.ResponseStreamProtocolError)) throw err;
    observed[key] = false;
  }
}
console.log(JSON.stringify(observed));
"""


def samples():
    rows = {}
    def add(name, req, res, history, expected):
        for value in ('1','true'):
            rows[name+'/'+value] = deepcopy([req,res,history,value,value==expected])
    initial = dict(type='function',name='read',output_schema=dict(type='integer'))
    prior = dict(initial,output_schema=dict(type='boolean'))
    replace = dict(type='additional_tools',role='developer',tools=[prior],id='change')
    fn = dict(type='function_call',id='f',name='read',arguments='{}',call_id='fee')
    reply = dict(id='resp_1',object='response',status='completed',output=[fn])
    for key in ('conversation','previous_response_id'):
        req = dict(input='go',tools=[initial],**{key:'old'})
        res = dict(reply,**{key:dict(id='old') if key=='conversation' else 'old'})
        def history(items, owner='old'):
            return dict(inherited={key:owner,'items':items})
        for label, local, expected in (
                ('unknown',None,None), ('known',[replace],'true'), ('empty',[],'1'),
                ('duplicate',[replace,replace],None), ('unknown-item',[dict(id='ref')],None)):
            add(key+'-'+label,req,res,history(local) if local is not None else None,expected)
        add(key+'-unrelated',req,res,history([], 'other'),None)
        add(key+'-current',dict(req,input=[replace]),res,None,'true')
        add(key+'-last',dict(req,input=[dict(replace,id='again',tools=[initial])]),res,history([replace]),'1')
        if key=='conversation':
            add(key+'-object',dict(req,conversation=dict(id='old')),res,history([replace]),'true')
        saved = dict(req,model='qwen3.8-flash-next',instructions='Read')
        del saved['input']
        response = dict(res,model=saved['model'],instructions=saved['instructions'])
        for variant,extra,expected in [('omitted',{},'true'),('null',dict(input=None),None),('empty',dict(input=[]),'true')]:
            add('input-'+variant+'-'+key,dict(saved,**extra),response,history([replace]),expected)
    add('hidden-reasoning',dict(input=[dict(type='reasoning',encrypted_content='seal')],tools=[initial]),
        reply,None,None)
    add('saved-reasoning',dict(input=[dict(type='reasoning',encrypted_content='seal')],tools=[initial]),
        reply,dict(sealed_prefix=dict(encrypted_content='seal',items=[replace])),'true')

    child = dict(fn,caller=dict(type='program',caller_id='owner'))
    start = dict(type='program',id='p',call_id='owner',fingerprint='seal',code='text(42)')
    tool = dict(type='programmatic_tool_calling')
    res = dict(reply,output=[start,child])
    initial.update(allowed_callers=['programmatic'])
    prior.update(allowed_callers=['programmatic'])
    mcp = dict(type='mcp',server_label='read',server_url='https://example.org',allowed_callers=['programmatic'])
    for i, tools in enumerate(([mcp,initial,tool],[tool,initial,mcp])):
        add('mcp-'+str(i),dict(input='go',tools=tools),res,None,'1')
    search = dict(type='tool_search_call',id='ts',execution='server',call_id=None,
                  status='completed',arguments=dict(paths=['read']))
    deferred = dict(initial,defer_loading=True)
    found = dict(type='tool_search_output',id='found',execution='server',call_id=None,
                 status='completed',tools=[deferred])
    req = dict(input=[replace],tools=[dict(type='tool_search'),tool,deferred])
    res = dict(reply,output=[search,found,start,child])
    add('implicit-parallel',req,res,None,None)
    add('parallel',dict(req,parallel_tool_calls=True),res,None,None)
    add('serial',dict(req,parallel_tool_calls=False),res,None,'1')
    add('same-schema',dict(req,input=[dict(replace,tools=[initial])]),res,None,'1')
    add('new-slot',dict(req,input='go'),res,None,'1')
    other = dict(initial,name='untouched')
    add('another-slot',dict(req,tools=[*req['tools'],other]),
        dict(res,output=[search,found,start,dict(child,name='untouched')]),None,'1')
    return rows


def capture(work, rows):
    current = json.loads((HERE/'readback.json').read_bytes())['final_archive_sha256']
    result = {}
    for name,pkg,expected in (('first',work/'first',FIRST),('second',work/'second',SECOND),('final',work,current)):
        data = (pkg/'new.tar.gz').read_bytes()
        assert sha256(data).hexdigest()==expected
        import tarfile
        with tarfile.open(pkg/'new.tar.gz') as archive:
            for item in archive.getmembers():
                if item.isfile():
                    assert archive.extractfile(item).read()==(pkg/'new'/item.name).read_bytes()
        path = str((pkg/'new/tools/serve_responses').resolve())
        def run(cmd):
            return json.loads(subprocess.check_output([*cmd,path],input=json.dumps(rows).encode(),timeout=20))
        result[name] = dict(archive=expected,python=run([sys.executable,'-IB','-c',PYTHON]),
                            node=run(['node','--input-type=module','-e',NODE]))
    return result


def verify(data=None):
    rows = samples()
    if data is None:
        data = json.loads(DATA.read_bytes())
    assert data['first']['archive'] == FIRST
    assert data['second']['archive'] == SECOND
    assert data['final']['archive']==json.loads((HERE/'readback.json').read_bytes())['final_archive_sha256']
    for language in ('python','node'):
        old, second, new = (data[stage][language] for stage in ('first','second','final'))
        assert rows.keys()==old.keys()==second.keys()==new.keys()
        counts = Counter((old[k],new[k]) for k in rows if not k.startswith('input-'))
        changes = {k for k in rows if second[k]!=new[k]}
        assert changes == {'input-omitted-' + key + '/true' for key in ('conversation','previous_response_id')}
        print(language, len(rows), dict(counts), 'omitted input corrected', len(changes))
        assert old['conversation-unknown/1'] and old['parallel/1']
        assert old['mcp-1/1']==(language=='python')
        failed = [k for k,(_,_,_,_,ok) in rows.items() if new[k]!=ok]
        assert not failed, failed


if __name__ == '__main__':
    if len(sys.argv)==2:
        data = capture(Path(sys.argv[1]), samples())
        verify(data)
        DATA.write_text(json.dumps(data,indent=2,sort_keys=True)+'\n')
    else:
        verify()
