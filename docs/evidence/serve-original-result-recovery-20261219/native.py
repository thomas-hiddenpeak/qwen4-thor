"""Capture append pages with the in-process storage probe bound to #896."""
from pathlib import Path
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
with gzip.open(HERE.parent / "serve-projected-results-20261219/observations.json.gz") as stream:
    prior = json.load(stream)
page = prior["native"]["pages"]["input"]["value"]
binary = Path(sys.argv[1]).resolve()
assert hashlib.sha256(binary.read_bytes()).hexdigest() == prior["link"]["binary"]
with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
    with subprocess.Popen([binary, Path(temp)/"data"], stdin=-1, stdout=-1, text=True) as proc:
        def post(path, items):
            print(json.dumps(dict(op="POST", path=path, body=dict(items=items))), file=proc.stdin, flush=True)
            reply = json.loads(proc.stdout.readline())
            assert reply["status"] == 200, reply
            return reply["value"]

        root = "/v1/conversations"
        items = page["data"]
        post(root, items)
        samples = {}
        for kind in ("explicit", "omitted", "null", "reference", "implicit", "reversed"):
            source = [dict(row) for row in items]
            for i in (2, 3):
                if kind in ("omitted", "reversed"):
                    del source[i]["call_id"]
                elif kind == "null":
                    source[i]["call_id"] = None
                elif kind in ("reference", "implicit"):
                    source[i] = dict(id=source[i]["id"])
                    if kind == "reference":
                        source[i]["type"] = "item_reference"
            if kind == "reversed":
                source[2:] = reversed(source[2:])
            conv = post(root, [])["id"]
            reply = post(root + "/" + conv + "/items", source)
            samples[kind] = dict(body=dict(items=source), reply=reply)
        proc.stdin.close()
        assert proc.wait(timeout=8) == 0
        print(json.dumps(samples))
