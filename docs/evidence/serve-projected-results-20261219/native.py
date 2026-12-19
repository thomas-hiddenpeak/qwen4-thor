"""Exercise an isolated ObjectStore. The probe opens no sockets or models."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import initial, cases

binary = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
    with subprocess.Popen([binary, Path(temp)/"data"], stdin=-1, stdout=-1, text=True) as proc:
        def invoke(op, **kwargs):
            print(json.dumps(dict(op=op, **kwargs)), file=proc.stdin, flush=True)
            return json.loads(proc.stdout.readline())

        created = invoke("POST", path="/v1/conversations", body=dict(items=initial()))
        assert created["status"] == 200
        query = "/v1/conversations/" + created["value"]["id"] + "/items?order=asc"
        response = dict(model="cpu", input=initial())
        null_get = invoke("GET", path=query, body=None)
        assert null_get["status"] == 400 and null_get["value"]["param"] == "body"
        pages = dict(conversation=invoke("GET", path=query), input=invoke("page", body=response))
        assert pages["conversation"] == pages["input"]
        assert pages["input"]["status"] == 200
        observed = {}
        for name, batch in cases(pages["input"]["value"]["data"]):
            body = dict(model="cpu", input=batch)
            prepared = invoke("prepare", body=body)
            counted = invoke("count", body=body)
            published = invoke("page", body=body)
            observed[name] = [prepared, published, counted]
        # The same projected body is ambiguous in an unrelated empty scope.
        omitted = dict(cases(pages["input"]["value"]["data"]))["omitted"]
        other = invoke("prepare", body=dict(model="cpu", input=omitted), scope="client:other")
        assert invoke("GET", path=query) == pages["conversation"]
        proc.stdin.close()
        assert proc.wait(timeout=8) == 0
        print(json.dumps(dict(pages=pages, rows=observed, other=other, null_get=null_get)))
