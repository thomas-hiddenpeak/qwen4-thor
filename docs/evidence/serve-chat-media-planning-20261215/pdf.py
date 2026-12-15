"""Capture SDK bodies and exercise inline and file-ID PDF planning in a temporary scope."""
import base64
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-media-presence-20261215'
PDF = ROOT / 'tests/fixtures/file_nested/page.pdf'
sys.path.insert(0, str(PRIOR))
from cases import cases


def requests(identifier):
    blob = base64.b64encode(PDF.read_bytes()).decode()
    bodies = {}
    for group in ('inline', 'stored'):
        for name, request in cases().items():
            if not name.startswith('file/') or 'invalid' in name:
                continue
            file = (dict(filename='page.pdf', file_data='data:application/pdf;base64,' + blob)
                    if group == 'inline' else dict(file_id=identifier))
            request['messages'][0]['content'][1]['file'] = file
            bodies[group + '/' + name.split('/')[1]] = request
    assert len(bodies) == 56
    return bodies


def run(work):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        with subprocess.Popen([work / 'plan', Path(tmp) / 'objects', PDF], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as process:
            identifier = process.stdout.readline().strip()
            assert identifier and identifier.startswith('file'), (identifier, process.poll())
            rows = requests(identifier)
            lines = ''.join(json.dumps(item) + '\n' for item in rows.values())
            output, _ = process.communicate(input=lines, timeout=120)
            assert process.returncode == 0
    results = dict(zip(rows, map(json.loads, output.splitlines()), strict=True))
    return dict(identifier=identifier, results=results)


def capture(plan, identifier):
    payload = json.dumps(requests(identifier)).encode()
    observed = {}
    for name, path in plan['sdks'].items():
        command = ([path, '-IB', PRIOR / 'python_sdk.py'] if name.startswith('python-')
                   else [plan['node'], PRIOR / 'node_sdk.mjs', path])
        result = json.loads(subprocess.check_output(command, input=payload, timeout=45))
        assert name == result['version']
        observed[name] = result['rows']
    return observed


if __name__ == '__main__':
    work = Path(sys.argv[1]).resolve()
    if sys.argv[2] == 'native':
        result = run(work)
        (work / 'pdf.json').write_text(json.dumps(result, indent=2) + '\n')
    elif sys.argv[2] == 'sdk':
        sdk = json.loads(Path(sys.argv[3]).read_bytes())
        result = capture(sdk, json.loads((work / 'pdf.json').read_bytes())['identifier'])
        (work / 'captured.json.gz').write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))
