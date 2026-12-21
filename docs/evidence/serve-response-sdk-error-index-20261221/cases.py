"""Pin each request to its exact operation, including the beta selector."""
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

BASE = Path("docs/evidence")
HISTORY = BASE/"serve-stored-tool-order-20261221"
DENIAL = BASE/"serve-structured-timeout-ops-20261216"
ROUTES = {
    "create": ("POST",""), "count": ("POST","/input_tokens"),
    "compact": ("POST","/compact"), "get": ("GET","/{response_id}"),
    "items": ("GET","/{response_id}/input_items"), "cancel": ("POST","/{response_id}/cancel"),
    "delete": ("DELETE","/{response_id}"),
}
SDKS = {"python-2.8.1","python-2.33.0","python-3.42.1","python-3.55.1","node-6.34.0","node-7.47.0"}
BUSY = {"error":{"message":"connection capacity exhausted","type":"service_unavailable_error",
                 "param":None,"code":"capacity_exhausted"}}


def cases():
    for name,(method,suffix) in ROUTES.items():
        for beta in (False,True):
            rid="resp_"+"a"*124
            payload=None
            if name in ("create","compact","count"):
                payload={"model":"cpu","input":"revision","unknown_option":True}
            target="/v1/responses"+suffix+("?beta=true" if beta else "")
            yield name+("/beta" if beta else "/ordinary"),dict(action=name,method=method,beta=beta,
                target=target,path=target.format(response_id=rid),rid=rid,body=payload)


def denial():
    source=DENIAL/"http.json.gz"
    claim=json.loads((DENIAL/"change-validation.json").read_bytes())
    assert sha256(source.read_bytes()).hexdigest()==claim["artifacts"][str(source)]
    row=json.loads(gzip.decompress(source.read_bytes()))["foreign"]
    assert row["status"]==404 and row["method"]=="GET"
    rid=row["path"].removeprefix("/v1/responses/")
    assert rid.startswith("resp_") and "?" not in rid and "/" not in rid
    assert json.loads(row["body"])["error"]["code"]=="object_not_found"
    return row,rid


def inputs(program):
    items=dict(cases())
    items["pressure"]=dict(method="GET",path="/v1/responses/resp_known",pressure=True)
    raw="".join(json.dumps(row)+"\n" for row in items.values())
    run=subprocess.run([Path(program).resolve()],input=raw,text=True,check=True,capture_output=True,timeout=20)
    return dict(zip(items,map(json.loads,run.stdout.splitlines()),strict=True))


def sample(native):
    for key,row in cases():
        failure=native[key]
        yield key+"/invalid",dict(row, raw=json.dumps(failure["body"]),status=failure["status"])
        if row["action"] in ("delete","cancel"):
            yield key+"/guard",dict(row, raw=json.dumps(failure["body"]),status=failure["status"])
        pressure=native["pressure"]
        body=None if row["body"] is None else dict(model="cpu",input="revision")
        rid="resp_known"
        yield key+"/capacity",dict(row,raw=json.dumps(pressure["body"]),status=pressure["status"],
                                   body=body,path=row["target"].format(response_id=rid),rid=rid)
    prior,rid=denial()
    base=dict(cases())["get/ordinary"]
    yield "get/ordinary/denial",dict(base,rid=rid,path=prior["path"],raw=prior["body"],status=404)
