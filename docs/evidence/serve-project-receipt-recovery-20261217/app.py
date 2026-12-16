"""Each process starts with just the operation path, scope and its recovered input."""
from pathlib import Path
import json
import os
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.examples import response_project_receipt as lookup

cfg = json.load(sys.stdin)
reads = []
read = lookup.ProjectRecords.read


def observed(self, args):
    reads.append(args)
    return read(self, args)


lookup.ProjectRecords.read = observed
row = dict(pid=os.getpid(), reads=reads)
if "model" in cfg:
    row["request"] = lookup.prepare(**cfg)
elif "resource" in cfg:
    row["request"], row["proof"], row["executed"] = lookup.answer_request(**cfg)
else:
    row["request"] = lookup.original(**cfg)
print(json.dumps(row))
