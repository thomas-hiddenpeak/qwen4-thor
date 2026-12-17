"""Exercise the handoff request sequence on two native CPU fixtures, under lease."""
import base64
from contextlib import closing
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import secrets
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(root))
from tools.serve_audit.creation_recovery_matrix import bound_record
from tools.serve_audit import file_receipt_handoff as handoff

prior = 'serve-file-recovery-20261217'
work = root/'build'/here.name
out = work/sys.argv[1]
out.mkdir(mode=0o700)
build = bound_record(here.parent, prior, 'build.json.gz')
new = json.loads((here/'host-link.json').read_bytes())
current = bound_record(here.parent, 'serve-file-list-memory-20261217', 'native.json')
assert new['engine'] == current['engine'] and new['linked']['libq4t_server.a'] == current['server']
assert current['prior'] == build['native']['engine']
pins = {'prior': build['links']['host']['binary'], 'host': new['binary'], 'q4t-ingress': build['ingress']['binary']}
assert sha256((work/'prior').read_bytes()).hexdigest() == pins['prior'] != pins['host']
ingress = root/'build'/prior/'q4t-ingress'
assert __debug__ and sha256((work/'host').read_bytes()).hexdigest() == pins['host']
assert sha256(ingress.read_bytes()).hexdigest() == pins['q4t-ingress']
assert all(sha256((root/name).read_bytes()).hexdigest() == digest
           for name, digest in new['sources'].items())
# The two CPU hosts implement Files only. Supply the retained receipt format
# from the earlier engine as a test vector, never as live capability discovery.
sample = bound_record(here.parent, prior, 'observation.json.gz')
caps = json.loads(base64.b64decode(sample['base64']['capabilities.wire']))
os.environ.update(Q4T_FILES_HOST=str(work/'host'), Q4T_FILES_INGRESS=str(ingress),
                  Q4T_TEST_OUTPUT_DIR=str(out), PYTHONDONTWRITEBYTECODE='1')
from tools.serve_responses import test_files_transport as transport

cert = out/'certs'
transport.certificates(cert)
run_id = secrets.token_hex(16)
stages, observations = [], []
previous = None
for index, tag in enumerate(('prior', 'host', 'prior')):
    transport.HOST = work/tag
    folder = out/str(index)
    server = transport.Stack(folder, cert, native=True, tls=True, prefix='/receipt',
                   json_limit=65536, history_objects=previous)
    calls = []
    try:
        def exe(child):
            return sha256(Path('/proc', str(child.pid), 'exe').read_bytes()).hexdigest()

        loaded = [exe(server.backend), exe(server.entry)]
        assert loaded == [pins[tag], pins['q4t-ingress']]

        def send(tenant, method, path, headers, body):
            assert len(calls) < [3, 15, 15][index]
            assert not server.error and server.context.check_hostname and server.tls
            key = {'alpha': server.key, 'beta': server.other_key}[tenant]
            with closing(HTTPSConnection('127.0.0.1', server.port, context=server.context, timeout=5)) as conn:
                conn.request(method, server.prefix + path, body, dict(headers, Authorization='Bearer '+key))
                response = conn.getresponse()
                raw = response.read(65537)
                calls.append([method, path, response.status])
                (out/('calls-'+str(index)+'.json')).write_text(json.dumps(calls))
                return response.status, response.getheader('X-Should-Retry'), raw

        stages.append(handoff.exercise(run_id, stages, caps, send))
        assert not server.error and len(calls) == [3, 15, 15][index]
        reads = []
        def listing(tenant, cursor=''):
            assert len(reads) < 3
            path = '/v1/files?limit=2&order=asc' + ('&after='+cursor if cursor else '')
            key = server.key if tenant == 'alpha' else server.other_key
            with closing(HTTPSConnection('127.0.0.1', server.port, context=server.context, timeout=5)) as conn:
                conn.request('GET', server.prefix + path, headers={'Authorization': 'Bearer '+key})
                resp = conn.getresponse()
                raw = resp.read(65537)
                assert resp.status == 200 and len(raw) < 65537
                page = json.loads(raw)
                reads.append(dict(tenant=tenant, path=path, status=resp.status, page=page))
                return page

        page = listing('alpha')
        if page['has_more']:
            page = listing('alpha', page['last_id'])
        assert not page['has_more'] and not listing('beta')['data']
        assert not server.error and loaded == [exe(server.backend), exe(server.entry)]
    finally:
        server.close()
    assert not server.thread.is_alive() and server.backend.poll() == 0 and server.entry.poll() is not None
    for name in ('policy.json', 'ingress.json'):
        (folder/name).unlink(missing_ok=True)
    previous = folder/'objects'
    stored = [json.loads(p.read_bytes())['record'] for p in previous.glob('*.json')
              if not p.name.startswith('.')]
    ids = [r['id'] for r in stored]
    receipts = sum(k.startswith('storedkey_') for k in ids)
    files = sorted(k for k in ids if k.startswith('file_'))
    uploads = sorted(k for k in ids if k.startswith('upload_'))
    assert receipts == [3, 6, 6][index] and len(files) == [1, 3, 4][index]
    assert len(uploads) == [1, 2, 2][index]
    assert sorted(item['id'] for r in reads[:-1] for item in r['page']['data']) == files
    observations.append(dict(receipts=receipts, files=files, uploads=uploads, loaded=loaded, reads=reads,
        backend_pid=server.backend.pid, ingress_pid=server.entry.pid,
        backend_exit=server.backend.returncode, ingress_exit=server.entry.returncode))
    (out/'stages.json').write_text(json.dumps(stages))
    print(index, len(calls), receipts, len(files), flush=True)

for key in cert.glob('*.key'):
    key.unlink()
state = handoff.review(stages)
assert len(state) == 3
result = dict(stages=stages, stores=observations, binaries=pins,
              receipt_format_source=prior, model_starts=0, distinct_packages=0)
(out/'observations.json.gz').write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))
