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
    for label, additions in [
        ("project",{}), ("parent",dict(previous_response_id="resp_origin")),
        ("session",dict(conversation=dict(id="conv_source"))),
        ("null",dict(conversation=None,created_at=1795000000.125)),
    ]:
        record=deepcopy(frames)
        for event in record:
            if "response" in event:
                event["response"].update(additions)
        yield label,request,record,2


def stream(items):
    return "".join("event: "+e["type"]+"\r\ndata: "+json.dumps(e)+"\r\n\r\n" for e in items)


def rows():
    for label,body,frames,after in examples():
        base=frames[-1]["response"]
        patches={"valid":{}, "model":dict(model="other"), "time":dict(created_at=base["created_at"]+1)}
        if label!="session":
            patches["parent"]=dict(previous_response_id="resp_changed")
        if label in ("session","null"):
            patches["session"]=dict(conversation=dict(id="conv_changed"))
        if label=="session":
            patches["lost"]=dict(conversation=None)
        if label=="parent":
            patches["lost"]=dict(previous_response_id=None)
        for kind,patch in patches.items():
            for stage in (["every","terminal"] if patch else ["every"]):
                changed=deepcopy(frames)
                for event in changed if stage=="every" else changed[-1:]:
                    if "response" in event:
                        event["response"].update(patch)
                for beta in (False,True):
                    for action in (["resume","lookup","replay"] if stage=="every" else ["replay"]):
                        name="/".join([label,kind,stage,"beta" if beta else "ordinary",action])
                        yield name,dict(label=label,body=body,rid=base["id"],beta=beta,action=action,
                            after=after,last=len(frames)-1,valid=not patch,
                            payload=json.dumps(changed[-1]["response"]) if action=="lookup" else
                            stream(changed if action=="replay" else changed[after+1:]))


def vectors():
    records = {}
    for label, body, frames, after in examples():
        records[label] = dict(body=body,prefix=frames[:after+1],rid=frames[0]["response"]["id"])
    for label, fields in [
            ("sparse",{}),("model-only",dict(model="private_model")),("null-only",dict(previous_response_id=None)),
            ("conversation-only",dict(conversation=dict(id="conv_source"))),
            ("parent-only",dict(previous_response_id="resp_origin")),
            ("prompt-only",dict(max_tool_calls=None)),
            ("prompt-model",dict(max_tool_calls=None, model="private_model")),
            ("prompt-session",dict(tool_choice=dict(type="function",name="private_name"),
                                   conversation=dict(id="conv_source"),previous_response_id=None))]:
        prompt=dict(id="pmpt_docs",version="999999999")
        body=dict(stream=True,prompt=prompt)
        resource=dict(id="resp_read",status="in_progress",prompt=prompt,output=[],**fields)
        records[label]=dict(body=body,prefix=[dict(type="response.created",sequence_number=0,response=resource)],
                            rid=resource["id"])
    return records


def unsequenced():
    label, body, frames, _ = next(examples())
    reply=frames[-1]["response"]
    opening=dict(id=reply["id"],model=reply["model"],previous_response_id=None,conversation=None)
    for field,patch in [("valid",{}),("model",dict(model="other")),("parent",dict(previous_response_id="resp_other")),
                        ("conversation",dict(conversation=dict(id="conv_other")))]:
        for stage in ("progress","lookup"):
            events=[dict(type="response.created",response=opening)]
            if stage=="progress":
                events.append(dict(type="response.in_progress",response=dict(opening,**patch)))
            payload=reply if stage=="progress" else dict(reply,**patch)
            for beta in (False,True):
                name="/".join([field,stage,"beta" if beta else "ordinary"])
                yield name,dict(label=label,body=body,beta=beta,rid=reply["id"],action="lookup",
                                events=events,payload=json.dumps(payload),valid=not patch)
