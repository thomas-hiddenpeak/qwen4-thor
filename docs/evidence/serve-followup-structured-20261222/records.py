"""Rebuild independently trusted read snapshots from the two recorded Git trees."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples.project_records import ProjectRecords

COMMITS = dict(current='b3c0b0eda81c49704f926405e20a4bb313d99bff',
               older='3be22b04af74db412d49fc6c3770bbe8c33b3199')


def snapshots():
    result = {}
    path = 'docs/MODEL.md'
    with tempfile.TemporaryDirectory(dir=ROOT / '.q4t-work') as temp:
        dst = Path(temp) / path
        dst.parent.mkdir()
        records = ProjectRecords(temp)
        for name, oid in COMMITS.items():
            dst.write_bytes(subprocess.check_output(['git','show',oid+':'+path],cwd=ROOT))
            result[name] = dict(commit=oid,record=records.read(dict(path=path,start_line=1,line_count=3)))
    return result


if __name__ == '__main__':
    print(json.dumps(snapshots(),ensure_ascii=False,indent=2))
