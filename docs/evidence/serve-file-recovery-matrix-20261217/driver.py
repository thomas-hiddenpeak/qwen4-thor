"""Bind the already qualified engine fixture and TLS proxy before the async contract."""
from hashlib import sha256
import json
import gzip
import os
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(root))
from tools.serve_audit.creation_recovery_matrix import bound_record

prior = 'serve-file-recovery-20261217'
bin_dir = root / 'build' / prior
stage = root / 'build' / here.name
out = stage / sys.argv[1]
out.mkdir(mode=0o700)
build = bound_record(here.parent, prior, 'build.json.gz')
pins = {'host': build['links']['host']['binary'], 'q4t-ingress': build['ingress']['binary']}
assert all(sha256((bin_dir / name).read_bytes()).hexdigest() == digest for name, digest in pins.items())
assert all(sha256((root / name).read_bytes()).hexdigest() == digest
           for name, digest in build['links']['host']['sources'].items())
os.environ.update(Q4T_FILES_HOST=str(bin_dir/'host'), Q4T_FILES_INGRESS=str(bin_dir/'q4t-ingress'),
                  Q4T_TEST_OUTPUT_DIR=str(out), PYTHONDONTWRITEBYTECODE='1')
from tools.serve_responses.test_files_transport import Stack, certificates

config = json.loads(Path(os.environ['Q4T_SDK_PLAN']).read_bytes())
cert = out / 'certs'
certificates(cert)
server = Stack(out/'service', cert, native=True, tls=True, prefix='/receipt', json_limit=65536)
results = {}
try:
    for tag, runtime in config['sdks'].items():
        if not tag.startswith('python-'):
            continue
        if sys.argv[2:] and tag not in sys.argv[2:]:
            continue
        inputs = dict(url=f'https://127.0.0.1:{server.port}/receipt/v1', ca=str(cert/'ca.pem'),
                      owner=server.key, tag=tag)
        child = subprocess.run([runtime, '-IB', here/'async_client.py'], capture_output=True, timeout=50,
                               input=json.dumps(inputs).encode(), cwd=root)
        (out / (tag+'.log')).write_bytes(child.stderr+child.stdout)
        child.check_returncode()
        record = results[tag] = json.loads(child.stdout)
        assert record['version'] == tag[7:] and len(record['events']) == 13
        print(tag, len(record['events']), flush=True)
    code, raw = server.request('GET', '/v1/files')
    listing = json.loads(raw)
    assert code == 200 and not listing['has_more'] and server.error is None
finally:
    server.close()
assert not server.thread.is_alive() and server.backend.poll() == 0 and server.entry.poll() is not None
objects = [json.loads(p.read_bytes())['record'] for p in (out/'service/objects').glob('*.json')
           if not p.name.startswith('.')]
ids = {r['id'] for r in objects if r['id'].startswith(('file_', 'upload_', 'part_'))}
markers = sum(r['id'].startswith('storedkey_') for r in objects)
sessions = {r['id']: dict(parts=r['data']['parts'], received=r['data']['received_bytes'])
            for r in objects if r['id'].startswith('upload_')}
assert len(ids) == markers == 3*len(results)
saved = dict(calls=results, listing=listing, ids=sorted(ids), receipts=markers, sessions=sessions,
             binaries=pins, model_starts=0, closed=True)
(out/'observations.json.gz').write_bytes(gzip.compress(json.dumps(saved).encode(), mtime=0))
