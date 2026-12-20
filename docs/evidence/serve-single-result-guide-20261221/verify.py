"""Check guide output, selector identity and the precise scope of direct reads."""
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
GUIDE = [sys.executable,'-IB','tools/serve_audit/single_attempt_guide.py']


def cli(*args):
    return subprocess.check_output(GUIDE+list(args),cwd=ROOT,timeout=60)


def parse(payload):
    return list(csv.DictReader(io.StringIO(payload.decode('utf-8'))))


def imports(rows, versions, paths):
    result = {}
    for version in versions:
        cmd = ([paths[version], '-IB', HERE/'load.py'] if version.startswith('python-')
               else ['node',HERE/'load.mjs',paths[version]])
        result.update(json.loads(subprocess.check_output(cmd,cwd=ROOT,input=json.dumps(rows).encode(),timeout=60)))
    return result


if __name__ == '__main__':
    actual = cli()
    assert actual == (HERE/'guide.csv').read_bytes()
    rows = parse(actual)
    versions = sorted({r['sdk'] for r in rows})
    assert len(rows)==120 and len(versions)==6
    previous = io.StringIO()
    columns = [k for k in rows[0] if not k.startswith('direct_')]
    writer = csv.DictWriter(previous,fieldnames=columns,extrasaction='ignore',lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    assert sha256(previous.getvalue().encode()).hexdigest()=='d46e721bf452c00d65058f22aa740d8ff5ff3a6450ea80db0d749c4fc477438f'
    assert sum(int(row['direct_checks']) for row in rows)==594
    assert all(r['automatic_retry']==r['original_result_receipt']=='no' for r in rows)
    for path, version in [('/responses/compact?beta=true','node-7.47.0'),
                          ('/responses/input_tokens','python-2.8.1'),
                          ('/responses/{response_id}?beta=true','node-6.34.0')]:
        selected, = parse(cli('--path',path,'--sdk',version))
        assert selected in rows and selected['sdk']==version and selected['target']=='/v1'+path
    expected = {v:{r['target']:r['direct_first_send'].split() for r in rows if r['sdk']==v and r['direct_first_send']}
                for v in versions}
    assert all(len(routes)==11 for routes in expected.values())
    record = HERE/'imports.json'
    if len(sys.argv)==2:
        current = imports(rows, versions, json.loads(Path(sys.argv[1]).read_bytes()))
        assert current==expected
        record.write_text(json.dumps(current,sort_keys=True,indent=2)+'\n')
    else:
        assert len(sys.argv)==1
        assert json.loads(record.read_bytes())==expected
    assert sum(r['direct_phase']=='send_and_check_once' for r in rows)==62
    assert sum(r['direct_phase']=='protect_first_send_then_read_pending' for r in rows)==4
    print('120 preserved guide rows, 66 initial send combinations, 594 recorded SDK checks')
