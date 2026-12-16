"""Compare only control fields with the production CPU request planner."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
MODEL = 'qwen3.8-flash-next'


def rows():
    user = dict(role="user",content="q")
    fn=dict(name="get",arguments="{}")
    call=dict(type="function",id="abc",function=fn)
    assistant=dict(role="assistant",tool_calls=[call])
    old=dict(role="assistant",function_call=fn)
    result=dict(role="tool",tool_call_id="abc",content="42")
    text=dict(type="text",text="ab")
    refusal=dict(type="refusal",refusal="no")
    audio=dict(id="audio_1")
    span=dict(start_index=0,end_index=1,url="https://example.org",title="t")
    cite=lambda **attrs:dict(type="url_citation",url_citation=dict(span,**attrs))
    cases=[]
    for role in ("system","developer","user","assistant","tool","function"):
        target=dict(role=role,content="abc")
        prefix=[]
        if role=="tool":
            target.update(tool_call_id="abc")
            prefix=[user,assistant]
        if role=="function":
            target.update(name="get")
            prefix=[user,old]
        for field in ("role","content","refusal","annotations","audio","reasoning","reasoning_content",
                      "tool_calls","tool_call_id","name","function_call"):
            cases.append((role+"-null-"+field,prefix+[dict(target,**{field:None}),user]))
        for label,changes in [
            ("plain",{}),("empty",dict(content="")),("name",dict(name="一"*1366)),
            ("parts",dict(content=[text])),("empty-text",dict(content=[dict(text="")])),
            ("empty-parts",dict(content=[])),("multi",dict(content=[text,refusal,text,refusal])),
            ("refusal",dict(content=[refusal])),("annotations",dict(annotations=[cite()])),
            ("audio",dict(audio=audio)),("calls",dict(tool_calls=[])),("refusal-str",dict(refusal="")),
            ("break",dict(content=[dict(text,prompt_cache_breakpoint=dict(mode="explicit"))])),
            ("null-break",dict(content=[dict(text,prompt_cache_breakpoint=None)]))]:
            cases.append((role+"-"+label,prefix+[dict(target,**changes),user]))
    for n, fields in enumerate([
            {},dict(audio=audio),dict(audio=None),dict(audio=dict(id="audio_")),dict(tool_calls=[]),dict(tool_calls=None),
            dict(refusal=None),dict(refusal=""),dict(reasoning="why"),dict(annotations=[]),
            dict(content=[refusal,refusal],refusal="no"),dict(content=[text,refusal],annotations=[cite(end_index=4)]),
            dict(content=[text,refusal],annotations=[cite(end_index=5)]),
            dict(content=None,annotations=[cite()]),dict(content="ab",annotations=[cite(url="x:")]),
            dict(content="ab",annotations=[cite(url="x:a")]),
            dict(content="ab",annotations=[cite(url="http://")]),
            dict(content="ab",annotations=[cite(url="x:a\t")]),
            dict(content="ab",annotations=[cite(start_index=1,end_index=1)]),
            dict(content="ab",annotations=[cite(start_index=1,end_index=0)]),
            dict(content="ab",annotations=[cite(title="")]),
            dict(content="ab",annotations=[cite(),cite()]),
            dict(content="a",function_call=None,tool_calls=[]),
            dict(content="a",function_call=None,tool_calls=None),
            dict(content="a",audio=audio,refusal="no"),
            dict(content="a",reasoning="a",reasoning_content=None),
            dict(content="a",reasoning="",reasoning_content="b")]):
        cases.append(("partial-"+str(n),[user,dict(role="assistant",**fields),user]))
    for name,attrs in [
        ("missing-type",dict(function=fn,id="abc")),("unknown-type",dict(call,type="tool")),
        ("raw",dict(type="function",id="abc",**fn)),("extra",dict(call,index=0)),
        ("no-args",dict(call,function=dict(name="get"))),("null-args",dict(call,function=dict(name="get",arguments=None))),
        ("unicode",dict(call,function=dict(fn,name="函数"))),("args-as-object",dict(call,function=dict(fn,arguments={}))),
        ("bad-args",dict(call,function=dict(fn,arguments=" not json "))),
        ("custom",dict(id="abc",type="custom",custom=dict(name="函数",input="x")))]:
        cases.append(("history-"+name,[user,dict(assistant,tool_calls=[attrs]),result,user]))
    for i,identity in enumerate(["abc","a b","<abc>","x\u0000y","\n","一"*86,"一"*85,"a"*256,"a"*257,""]):
        cases.append(("history-id-"+str(i),[user,dict(assistant,tool_calls=[dict(call,id=identity)]),
                                           dict(result,tool_call_id=identity),user]))
    for index,(label, messages) in enumerate(cases):
        data=dict(messages=messages,enable_thinking=False)
        yield "chat",label,data
        yield "preflight",label,dict(request=data)


def fixtures():
    for kind, name, body in rows():
        raw=json.dumps(body, ensure_ascii=False, separators=(',',':'))
        yield kind+'-'+name,dict(kind=kind,raw=raw,token_vocab=2147483647)


def run(phase):
    sys.path.insert(0,str(ROOT))
    from tools.serve_protocol.check_contract import Validator, strict_json, load_validators
    from tools.ci.selected_unit import schema_versions_match
    assert schema_versions_match()
    load = lambda p:json.loads(p.read_bytes())
    bundle=load(ROOT/'docs/serve-openapi-bundle-v1.json')
    routes=load_validators()
    profiles={}
    for kind,path in [('chat','chat/completions'), ('preflight','chat/preflight'), ('completion','completions')]:
        part=bundle['paths']['/v1/'+path]['post']['requestBody']['content']['application/json']['schema']
        profiles[kind]={'openapi':routes[kind], 'bundle':Validator(dict(components=bundle['components'],allOf=[part]))}
        for name in (['chat','vision'] if kind=='chat' else [kind] if kind=='completion' else []):
            profiles[kind][name]=Validator(load(ROOT/'docs'/('serve-'+name+'-request-v1.schema.json')))
    items=dict(fixtures())
    assert len(items)==len(list(fixtures()))
    if phase=='before':
        assert sha256((HERE/'probe').read_bytes()).hexdigest()==load(HERE/'probe-build.json')['sha256']
        data=''.join(json.dumps(f)+'\n' for f in items.values())
        r=subprocess.run([HERE/'probe'],input=data,capture_output=True,text=True,timeout=40,check=True)
        assert not r.stderr
        outputs={k:json.loads(v) for k,v in zip(items,r.stdout.splitlines(),strict=True)}
    else:outputs=load(HERE/'before.json')
    results={}
    bad=[]
    for k, fixture in items.items():
        digest=sha256(fixture['raw'].encode()).hexdigest()
        if phase=='before':native=outputs[k]
        else:
            assert outputs[k]['sha']==digest
            native=outputs[k]['native']
        value=strict_json(fixture['raw'])
        seen={}
        for label,v in profiles[fixture['kind']].items():
            error=next(v.iter_errors(value), None)
            seen[label]=None if error is None else list(error.absolute_path)
        results[k]=dict(sha=digest,native=native,paths=seen)
        if any((p is None)!=native['accepted'] for p in seen.values()):
            bad.append(k)
            if not k.startswith('preflight-'):
                print(k,native['accepted'],str(native.get('response',{}).get('error',{}).get('param'))[:85], list(seen.values())[0],flush=True)
    (HERE/(phase+'.json')).open('x').write(json.dumps(results,ensure_ascii=False))
    print('cases', len(items), 'pass',sum(r['native']['accepted'] for r in results.values()),
          'checks',sum(len(r['paths']) for r in results.values()),'discrepancies',len(bad),flush=True)
    if phase=='after':assert not bad


if __name__=='__main__':run(sys.argv[1])
