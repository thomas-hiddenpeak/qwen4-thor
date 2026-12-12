"""Exercise the three public Responses tool execution paths against the same TLS rejection."""
import argparse
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture import Handler, certificate, gpu_exclusive, server, verify_lease


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    verify_lease(int(os.environ['Q4T_MANAGED_LEASE_FD']), gpu_exclusive.common_lock())
    os.umask(0o077)
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True)
    tls = certificate(output/'tls')
    statuses = []

    class Origin(Handler):
        def do_GET(self):
            assert self.path == '/receipt'
            statuses.append(401)
            self.send_response(401)
            self.send_header('Content-Length', '0')
            self.end_headers()

    try:
        with server(Origin, tls) as port:
            policy = dict(version=1, endpoint=f'https://127.0.0.1:{port}/receipt',
                          scopes=['client:alpha'], fetch=dict(public_networks=False,
                          allowed_networks=['127.0.0.1/32'], ports=[port],
                          ca_file=tls['certificate'], timeout_ms=4000))
            path = output/'policy.json'
            path.write_text(json.dumps(policy))
            proc = subprocess.run([str(args.binary.resolve()), str(path), str(output/'objects')],
                                  text=True, capture_output=True, timeout=35)
            if proc.returncode:
                raise RuntimeError(f'executor exited {proc.returncode}, GETs {statuses}: {proc.stderr}')
            result = json.loads(proc.stdout)
    finally:
        Path(tls['key']).unlink(missing_ok=True)
    assert statuses == [401, 401, 401]
    assert result['rejected'] == ['direct', 'program', 'resume']
    assert result['rolled_back_files']['data'] == []
    record = dict(arch=platform.machine(), executor=result,
                  provider_statuses=statuses, model_starts=0)
    (output/'dispatch.json').write_text(json.dumps(record, indent=2)+'\n')
    print('Direct, program and explicit resume rejected once each; container files:', 0)


if __name__ == '__main__':
    main()
