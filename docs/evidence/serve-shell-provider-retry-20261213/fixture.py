"""Send real SDK requests through native TLS and count GETs made by the real resource worker."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
from threading import Lock, Thread


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope import gpu_exclusive
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
from tools.serve_recovery.child import verify_lease


@contextmanager
def server(handler, tls=None):
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as instance:
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(tls['certificate'], tls['key'])
            instance.socket = context.wrap_socket(instance.socket, server_side=True)
        thread = Thread(target=instance.serve_forever, daemon=True)
        thread.start()
        try:
            yield instance.server_port
        finally:
            instance.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass


def run(config, native, output, ingress):
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    tls = certificate(output/'tls')
    positive = json.loads(gzip.decompress((HERE.parent/'serve-public-project-provider-20261213/http.json.gz').read_bytes()))['stored'].encode()
    conditions = {'auth':401, 'busy':503, 'limited':429, 'forbidden':403}
    labels = {name+'/'+kind:kind for name in config['sdks'] for kind in conditions}
    upstream = defaultdict(list)
    posted = defaultdict(int)
    lock = Lock()
    policies = {}
    errors = []

    class Origin(Handler):
        def do_GET(self):
            tag = self.path.removeprefix('/receipt/')
            assert tag in labels and self.path == '/receipt/'+tag
            assert self.headers.get('Authorization') == 'Bearer controlled-provider-test'
            with lock:
                status = conditions[labels[tag]] if labels[tag] == 'auth' or not upstream[tag] else 200
                upstream[tag].append(status)
            body = positive if status == 200 else b'private provider detail'
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            if status == 401:
                self.send_header('WWW-Authenticate', 'Bearer realm="provider-origin"')
            if status in (403, 429):
                self.send_header('Retry-After', '1')
            self.end_headers()
            self.wfile.write(body)

    class Backend(Handler):
        def do_POST(self):
            try:
                assert self.path == '/v1/responses'
                size = int(self.headers['Content-Length'])
                assert 0 < size < 8192
                tag = json.loads(self.rfile.read(size))['input']
                with lock:
                    assert tag in policies and posted[tag] < 3
                    posted[tag] += 1
                descriptor = self.connection.fileno()
                subprocess.run([str(native), str(policies[tag]), str(descriptor)], check=True,
                               pass_fds=(descriptor,), timeout=16, stdin=subprocess.DEVNULL)
                self.close_connection = True
            except Exception as error:
                errors.append(repr(error))
                raise

    def sdk(item):
        name, path = item
        args = [path, '-IB', str(HERE/'sdk.py')] if name.startswith('python-') else [config['node'], str(HERE/'sdk.mjs'), path]
        result = subprocess.run(args, env=client_env, capture_output=True, timeout=60)
        if result.returncode:
            raise RuntimeError(name+' failed: '+result.stderr.decode()[-1200:])
        row = json.loads(result.stdout)
        assert row['client'] == name
        return name, row['cases']

    try:
        with ExitStack() as group:
            origin = group.enter_context(server(Origin, tls))
            for tag in labels:
                path = output/('policy-'+tag.replace('/', '-')+'.json')
                path.write_text(json.dumps(dict(version=1, endpoint=f'https://127.0.0.1:{origin}/receipt/'+tag,
                    scopes=['client:alpha'], fetch=dict(public_networks=False, allowed_networks=['127.0.0.1/32'],
                    ports=[origin], ca_file=tls['certificate'], timeout_ms=4000))))
                policies[tag] = path
            backend = group.enter_context(server(Backend))
            with socket.socket() as reserve:
                reserve.bind(('127.0.0.1', 0))
                port = reserve.getsockname()[1]
            key = secrets.token_hex(32)
            gateway = NativeIngress(output/'ingress', ingress, port, backend, None, secrets.token_hex(32),
                                    {'alpha':key}, tls, lambda:True)
            group.callback(gateway.close)
            client_env = dict(PATH=os.defpath, LC_ALL='C.UTF-8', Q4T_CLIENT_CA=tls['certificate'],
                              NODE_EXTRA_CA_CERTS=tls['certificate'], Q4T_CLIENT_KEY=key,
                              Q4T_CLIENT_URL=f'https://127.0.0.1:{port}/v1')
            with ThreadPoolExecutor(max_workers=2) as pool:
                clients = dict(pool.map(sdk, config['sdks'].items()))
            assert not errors
    finally:
        Path(tls['key']).unlink(missing_ok=True)
        (output/'ingress/ingress.json').unlink(missing_ok=True)
    assert set(posted) == set(upstream) == set(labels)
    for name, cases in clients.items():
        for case, response in cases.items():
            tag = name+'/'+case
            assert len(response['responses']) == posted[tag] == len(upstream[tag])
    receipt = dict(clients=clients, posts=dict(posted), provider=dict(upstream), model_starts=0)
    (output/'observation.json').write_text(json.dumps(receipt, indent=2, sort_keys=True)+'\n')
    return sum(posted.values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('before','after','sdks','ingress','output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    verify_lease(int(os.environ['Q4T_MANAGED_LEASE_FD']), gpu_exclusive.common_lock())
    for phase in ('before','after'):
        count = run(json.loads(args.sdks.read_bytes()), getattr(args, phase).resolve(),
                    args.output.resolve()/phase, args.ingress.resolve())
        print(phase, count, 'SDK POSTs with matching native provider GETs', flush=True)
