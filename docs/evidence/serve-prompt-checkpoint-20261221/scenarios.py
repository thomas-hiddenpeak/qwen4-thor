"""Trusted local prefix and later SDK responses. Only the query body enters the replay."""
from copy import deepcopy
import json
from pathlib import Path


def examples():
    folder = Path("docs/evidence/serve-prompts-business-20261110")
    request = json.loads((folder/"background-tool.request.json").read_bytes())["request"]
    frames = [json.loads(line[5:]) for line in (folder/"background-replay.wire").read_bytes().splitlines()
              if line.startswith(b"data: ")]
    assert len(frames)==31 and frames[2]["type"]=="response.in_progress"
    yield "project",request,frames,2
    prompt = dict(id="pmpt_docs",version="1")
    for name,limit in (("count",2),("empty",None),("maximum",2147483647)):
        body = dict(prompt=prompt,stream=True,background=True,store=True)
        start = dict(object="response", id="resp_docs", prompt=prompt, background=True, store=True,
                     metadata={},status="in_progress",output=[],tool_choice="none",parallel_tool_calls=False,
                     max_tool_calls=limit,text=dict(format=dict(type="text")))
        yield name,body,[dict(type="response.created",sequence_number=0,response=start),
                         dict(type="response.completed",sequence_number=1,
                              response=dict(start,status="completed"))],0


def stream(items):
    return "".join("event: "+e["type"]+"\r\ndata: "+json.dumps(e)+"\r\n\r\n" for e in items)


def rows():
    for label,body,frames,after in examples():
        base = frames[-1]["response"]
        for kind,patch in (("unchanged",{}),("choice",dict(tool_choice="auto")),
                           ("parallel",dict(parallel_tool_calls=True)),
                           ("limit",dict(max_tool_calls=None if base["max_tool_calls"] else 2)),
                           ("format",dict(text=dict(base["text"], format=dict(type="json_object"))))):
            changed = deepcopy(frames)
            for event in changed:
                if "response" in event:
                    event["response"].update(patch)
            for beta in (False,True):
                for action in ("resume", "lookup", "replay"):
                    name = "/".join([label,kind,"beta" if beta else "ordinary",action])
                    yield name, dict(label=label, body=body,rid=base["id"],beta=beta, action=action,
                        prefix=frames[:after+1],after=after,last=len(frames)-1,valid=not patch,
                        payload=json.dumps(changed[-1]["response"]) if action=="lookup" else
                        stream(changed if action=="replay" else changed[after+1:]))


def vectors():
    records = {}
    for label, body, frames, after in examples():
        records[label] = dict(body=body,prefix=frames[:after+1],rid=frames[0]["response"]["id"])
    seed = records["count"]
    for label,opts in [
            ("sparse",{}), ("null-only",dict(max_tool_calls=None)),
            ("choice-only",dict(tool_choice=dict(type="function",name="private_name"))),
            ("json-only",dict(text=dict(format=dict(type="json_object")))),
            ("schema-only",dict(text=dict(format=dict(type="json_schema")))),
            ("parallel-only",dict(parallel_tool_calls=True)),
            ("number-only",dict(max_tool_calls=3.0))]:
        value = deepcopy(seed)
        entry = value["prefix"][0]["response"]
        for k in ("parallel_tool_calls","tool_choice","max_tool_calls","text"):
            entry.pop(k)
        entry.update(opts)
        records[label]=value
    return records


def review_rows():
    label,body,frames,after=next(examples())
    base=frames[-1]["response"]
    for kind,text in (("valid",base["text"]),("null",None),("empty",{}),
                      ("format-null",dict(format=None)),("unknown",dict(format=dict(type="other")))):
        changed=deepcopy(frames)
        changed[-1]["response"]["text"]=text
        for beta in (False,True):
            for action in ("resume", "lookup", "replay"):
                name = "/".join([label,kind,"beta" if beta else "ordinary",action])
                yield name, dict(label=label, body=body,rid=base["id"],beta=beta, action=action,
                    prefix=frames[:after+1],after=after,last=len(frames)-1,valid=kind=="valid",
                    payload=json.dumps(changed[-1]["response"]) if action=="lookup" else
                    stream(changed if action=="replay" else changed[after+1:]))
