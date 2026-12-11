"""Run the Files and Uploads SDKs against isolated native TLS on a Thor host."""
import argparse
import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = 'docs/evidence/serve-video-software-codecs-20261211/issued.json'
MIME = 'Application/JSON; charset=UTF-8; profile="Q4T;Release"'
sys.path.insert(0, str(ROOT))


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def observe_store(directory, identities):
    observed = {}
    for kind, identity in identities.items():
        path, = directory.glob('*.' + identity + '.json')
        row = read(path)['record']
        assert row['id'] == identity
        observed[kind] = {'id': identity, 'mime_type': row['data']['mime_type'],
                          'sha256': digest(path)}
    return observed


def run(args):
    from tools.serve_responses import test_files_transport as fixture

    fixture.HOST = args.host.resolve()
    fixture.INGRESS = args.ingress.resolve()
    paths = ('service.json', 'ledger.json', 'service-publication/policy.json')
    before = {p: digest(args.state / p) for p in paths}
    plan = read(args.sdk_plan)
    source = (ROOT / SOURCE).read_bytes()
    out = args.output.resolve()
    out.mkdir(mode=0o700)
    cert = out / 'tls'
    fixture.certificates(cert)
    rows = []

    def call(stack, sdk, action, *, owner='alpha', id=None, body=None, expected=200):
        lang, version = sdk.split('-', 1)
        program = ROOT / 'tools/serve_audit' / ('upload_business.' + ('py' if lang == 'python' else 'mjs'))
        install = plan['sdks'][sdk]
        cmd = [install, '-IB', program] if lang == 'python' else [plan['node'], program, install]
        request = dict(base=f'https://127.0.0.1:{stack.port}/v1', ca=str(cert / 'ca.pem'),
                       version=version, key=stack.key if owner == 'alpha' else stack.other_key,
                       action=action, id=id, body=body or {})
        result = subprocess.run(cmd, input=json.dumps(request), text=True, capture_output=True,
                                env=dict(os.environ, NODE_EXTRA_CA_CERTS=str(cert / 'ca.pem')), timeout=30)
        if result.returncode:
            raise RuntimeError(result.stderr.replace(request['key'], '<redacted>')[-1600:])
        reply = json.loads(result.stdout)
        rows.append(dict(action=action, owner=owner, **reply))
        assert reply['sdk'] == sdk and reply['wire']['status'] == expected, (action, reply)
        return reply['data']

    node = 'node-7.47.0'
    python = 'python-2.33.0'
    body = dict(filename='issued.json', bytes=len(source), mime_type=MIME, purpose='assistants')
    with closing(fixture.Stack(out / 'write', cert, json_limit=65536)) as stack:
        ident = call(stack, node, 'upload', body=body)['id']
        split = len(source) // 2
        parts = [call(stack, sdk, 'part', id=ident, body={'data': base64.b64encode(raw).decode()})['id']
                 for sdk, raw in [(python, source[:split]), (node, source[split:])]]
        complete = dict(part_ids=parts, md5=hashlib.md5(source, usedforsecurity=False).hexdigest())
        file_id = call(stack, python, 'complete', id=ident, body=complete)['file']['id']
        for invalid in [dict(mime_type='text/plain; q=one; Q=two'), dict(purpose='vision')]:
            call(stack, node, 'upload', body={**body, **invalid}, expected=400)
    assert stack.backend.poll() == 0 and stack.entry.poll() is not None and stack.error is None
    original = out / 'write/objects'
    identities = {'upload': ident, 'file': file_id}
    durable = observe_store(original, identities)
    # A fresh process with an exact copy of the closed store uses the same owner IDs.
    with closing(fixture.Stack(out / 'read', cert, history_objects=original, json_limit=65536)) as reopened:
        restored = observe_store(out / 'read/objects', identities)
        call(reopened, node, 'complete', id=ident, body=complete)
        call(reopened, python, 'retrieve', id=file_id)
        call(reopened, node, 'download', id=file_id)
        call(reopened, python, 'download', id=file_id, owner='beta', expected=404)
        call(reopened, node, 'delete', id=file_id)
        call(reopened, python, 'retrieve', id=file_id, expected=404)
    assert reopened.backend.poll() == 0 and reopened.entry.poll() is not None and reopened.error is None
    assert before == {p: digest(args.state / p) for p in paths}
    report = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                  host_sha256=digest(fixture.HOST), ingress_sha256=digest(fixture.INGRESS),
                  source=SOURCE, source_sha256=digest(ROOT / SOURCE), bytes=len(source),
                  declared_mime=MIME, durable=durable, restored=restored, requests=rows, protected=before,
                  registered_revision=read(args.state / paths[2])['state']['policy']['revision'],
                  registered_intent=read(args.state / 'ledger.json')['state']['desired'],
                  model_starts=0, native_files_processes_closed=2)
    (out / 'thor.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('host', 'ingress', 'state', 'sdk-plan', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    run(parser.parse_args())
