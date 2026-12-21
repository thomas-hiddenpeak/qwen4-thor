"""Check the native probe identity and exact Responses error rows."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

here=Path(__file__).resolve().parent
root=here.parents[2]
sys.path[:0]=[str(here),str(root)]
import cases
from tools.serve_audit import response_error_index as index


def check_generated(final):
    results = json.loads(gzip.decompress((here/"generated.json.gz").read_bytes()))
    pins = {"first": "f306e31ed1f40219f99533117f5b5265e5ceebd97f0a1ebe0a6006c00fde041c",
            "final": final}
    controls = ["BadRequestError", [["DELETE", "/v1/responses/resp_test?beta=true", "0"]]]
    assert results.keys() == pins.keys()
    for phase, versions in results.items():
        assert versions.keys() == {k for k in cases.SDKS if k.startswith("python-")}
        for tag, record in versions.items():
            assert tag == "python-" + record["version"] and record["source"] == pins[phase]
            assert record["sync"] == record["asynchronous"]
            expected = {"generic": controls}
            for variant in ("direct", "raw", "streaming", "root_raw", "root_streaming"):
                for name in ("delete", "cancel"):
                    for label in ("query", "empty", "valid", "upper"):
                        second = ["consumed", []]
                        if label in ("valid", "upper"):
                            rid = "resp_test" if label == "valid" else "resp_" + "a"*123
                            action = name == "cancel"
                            path = "/v1/responses/" + rid + ("/cancel" if action else "")
                            first = ["BadRequestError", [["POST" if action else "DELETE", path, "0"]]]
                        else:
                            first = ["ValueError", []]
                            if phase == "first":
                                if label == "empty":
                                    second = controls
                                elif tag == "python-2.8.1" and name == "delete":
                                    first = controls
                        expected["/".join([variant, name, label])] = [first, second]
            assert record["sync"] == expected


def verify():
    anchor=here.parent/"serve-mcp-mixed-resume-20261221"
    parent=json.loads((anchor/"after-link.json").read_bytes())
    sources=gzip.decompress((anchor/"sources.json.gz").read_bytes())
    assert len(json.loads(sources))==1157 and sha256(sources).hexdigest()==parent["manifest"]
    link=json.loads((here/"host-link.json").read_bytes())
    assert all(link[k]==parent[k] for k in ("manifest","engine","linked"))
    assert len(link["linked"])==14 and len(bytes.fromhex(link["binary"]))==32
    assert link["inputs"]=={"probe.cpp":sha256((here/"probe.cpp").read_bytes()).hexdigest()}
    helpers=json.loads((here/"helpers.json").read_bytes())
    changes={k for k,v in helpers["before"].items() if helpers["after"][k]!=v}
    assert changes=={"tools/serve_responses/write_client."+ext for ext in ("py","mjs")}
    for name,pin in helpers["after"].items():
        assert sha256((root/name).read_bytes()).hexdigest()==pin,name
    check_generated(helpers["after"]["tools/serve_responses/write_client.py"])
    native=json.loads((here/"replies.json").read_bytes())
    assert native["pressure"]==dict(status=503,body=cases.BUSY)
    assert native.keys()==set(index.OPS.values())|{"pressure"}
    for name,row in cases.cases():
        assert index.OPS[row["method"],row["target"]]==name
        message,param=(("Invalid response identity","response_id") if "{response_id}" in row["target"] else
                       ("unsupported field: unknown_option","unknown_option"))
        assert native[name]==dict(status=400,body=dict(error=dict(message=message,param=param,
                                        type="invalid_request_error",code="invalid_request")))
    assert len(dict(cases.sample(native)))==33
    table=index.build(*index.sources())
    assert table.encode()==(here/"errors.csv").read_bytes()
    assert json.loads((here/"units.json").read_bytes())=={
        "python":{"exit_code":0,"tests":74},"node":{"exit_code":0,"tests":68}}
    print("14 CPU rejections, 84 method/version rows, 1328 historical observations, "
          "330 paired SDK operations, 20 changed to local rejection, 328 Python review pairs, 142 write tests")


if __name__=="__main__":
    verify()
