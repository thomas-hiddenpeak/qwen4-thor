"""Check the standalone project title reader against the approved record and SDK receipts."""
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients


def unpack(root, archive, proof):
    data = archive.read_bytes()
    clients.verify_archive(io.BytesIO(data), proof['final_archive_sha256'], proof['files'])
    # Export only the checked names, never follow a path provided by the archive.
    with tarfile.open(fileobj=io.BytesIO(data)) as members:
        for name, digest in proof['files'].items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(members.extractfile(name).read())
            assert sha256(path.read_bytes()).hexdigest() == digest


def replay(root, sdk):
    suite = runpy.run_path(str(HERE.parent/'serve-verified-project-title-20261223'/'verify.py'))
    for samples, expected in suite['verify']():
        assert suite['collect'](root, json.loads(sdk.read_bytes()), samples) == expected
    print('All 3120 SDK results, requests and delivery decisions matched')


def direct(root):
    fixture = HERE.parent/'serve-followup-structured-20261222'/'unit.json'
    case = json.loads(fixture.read_bytes())
    answer = case.pop('expected')
    samples = {'approved': case}
    for key in ('wrong-citation','wrong-lines','changed-snapshot','wrong-source','approval','incomplete','failed','refusal'):
        current = samples[key] = deepcopy(case)
        response = current['reply']
        message = response['output'][-1]
        if key in ('wrong-citation','wrong-lines'):
            if key == 'wrong-lines':
                # Also exercise the business check when the schema admits any line range.
                for item in (current['submitted'],response):
                    del item['text']['format']['schema']['properties']['citation']['pattern']
            message['content'][0]['text'] = json.dumps(dict(answer,citation='[docs/MODEL.md:L2-L4]'))
        elif key == 'changed-snapshot':
            current['record']['source']['sha256'] = '0'*64
        elif key == 'wrong-source':
            call = response['output'][0]
            output = json.loads(call['output'])
            output['content'][1]['uri'] = 'project://docs/README.md'
            call['output'] = json.dumps(output)
        elif key == 'approval':
            current['review']['approve'] = False
        elif key == 'incomplete':
            response.update(status=key, completed_at=None, incomplete_details={'reason':'max_output_tokens'})
            message['status'] = 'incomplete'
        elif key == 'failed':
            response.update(status=key, completed_at=None, error={'code':'server_error','message':'worker unavailable'})
        elif key == 'refusal':
            message['content'] = [dict(type='refusal',refusal='Denied.')]
    payload = json.dumps(samples).encode()
    observed = {}
    for name, command in [('python',[sys.executable,'-IBS',HERE/'read.py']),('node',['node',HERE/'read.mjs'])]:
        observed[name] = json.loads(subprocess.check_output(command, input=payload, cwd=root, timeout=30))
    assert observed['python'] == observed['node']
    return observed


def verify():
    proof = json.loads((HERE/'readback.json').read_bytes())
    files = proof['files']
    assert len(files) == 16 and set(files) == set(clients.PROJECT_TITLE_FILES)
    assert proof['source_commit'] == '288d342a7a68609080130b7cd495041b954dfd82'
    digest = proof['final_archive_sha256']
    assert digest == 'e9eb610e6c9845cf5d194b4ebd566cb03ce8ac9a9baf6391e6561ceda8cd662c'
    guide = (HERE/'README.md').read_text()
    assert f'build/clients/{digest}/{clients.PROJECT_TITLE_PACKAGE}' in guide
    for key, name in [('standalone','reader'), ('followup','package')]:
        previous = HERE.parent/f'serve-history-{name}-20261223'/'readback.json'
        ref = json.loads(previous.read_bytes())
        assert proof['compared_archives'][key] == ref['final_archive_sha256']
        assert all(files[path] == value for path, value in ref['files'].items())
        if key == 'followup':
            assert proof['source_commit'] == ref['source_commit']
    results = json.loads((HERE/'direct.json').read_bytes())
    original = HERE.parent/'serve-followup-structured-20261222'/'unit.json'
    expected = json.loads(original.read_bytes())['expected']
    outcomes = {'approved':expected, 'wrong-citation':'invalid', 'wrong-lines':'mismatch',
                'wrong-source':'mismatch', 'changed-snapshot':'mismatch', 'approval':'mismatch',
                'incomplete':None, 'failed':None, 'refusal':None}
    assert results == dict(python=outcomes, node=outcomes)
    print('16 files, shared sources and 18 direct checks verified')
    return proof, results


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    proof, results = verify()
    if len(sys.argv) in (2,3):
        archive = Path(sys.argv[1]).resolve()
        with tempfile.TemporaryDirectory(dir=archive.parent) as temporary:
            root = Path(temporary)
            unpack(root, archive, proof)
            assert direct(root) == results
            if len(sys.argv) == 3:
                replay(root, Path(sys.argv[2]))
            assert {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()} == set(proof['files'])
        print('Only the 16 archive files were present')
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass an archive, then an SDK map under the project lease')
