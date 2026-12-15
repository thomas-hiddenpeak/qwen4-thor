"""One isolated native HTTP reader, seven archived responses and three changed copies."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def serve(work, folder, plan, mode, names):
    ready = folder / 'ready.json'
    payload = (folder / 'cases.json').read_bytes()
    assert not ready.exists()
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith('_proxy')}
    env['NO_PROXY'] = '127.0.0.1,localhost'
    with (work / (mode + '-server.log')).open('x') as server:
        proc = subprocess.Popen([work / mode, '--responses-api-fixture', folder],
                                stdout=server, stderr=server)
        try:
            for _ in range(120):
                if ready.exists() and ready.stat().st_size:
                    break
                if proc.poll() is not None:
                    raise RuntimeError(proc.returncode)
                time.sleep(.04)
            binding = json.loads(ready.read_bytes())
            assert binding['pid'] == proc.pid
            port = binding['port']
            url = 'http://127.0.0.1:' + str(port) + '/v1'

            def call(version):
                sdk = plan['sdks'][version]
                command = ([sdk, '-IBWignore', work / 'sdk.py', url] if version.startswith('python-')
                           else [plan['node'], work / 'sdk.mjs', sdk, url])
                res = subprocess.run(command, env=env, input=payload, capture_output=True, timeout=45)
                if res.returncode:
                    (work / (mode + '-' + version + '-fail.log')).write_bytes(res.stderr)
                    return {'failure': res.returncode}
                data = json.loads(res.stdout)
                assert data['version'] == version
                return data['rows']

            with ThreadPoolExecutor(3) as pool:
                results = dict(zip(names, pool.map(call, names)))
            (work / (mode + '-http.json')).write_text(json.dumps(results, indent=2) + '\n')
            conn = HTTPConnection('127.0.0.1', port, timeout=3)
            conn.request('POST', '/__fixture/stop', b'', {'Authorization': 'Bearer cpu-a'})
            assert conn.getresponse().status == 200
            conn.close()
            assert proc.wait(timeout=7) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            if ready.exists():
                ready.unlink()
    print(mode, [(name, len(rows)) for name, rows in results.items()], flush=True)
    return results


def verify(rows, cases, fixed):
    assert len(rows) == 16
    for key, (status, result, size) in rows.items():
        name, mode = key.split('/')
        case = cases[name]
        if mode == 'tenant':
            assert status == 404 and not size, key
        elif fixed and not case['original'] and mode != 'json':
            assert [status, result, size] == [503, 'response_state_invalid', None], (key, status, result)
        else:
            assert (status, result) == (200, case['status']), (key, status, result)
            assert size == {'json': None, 'suffix': 1, 'full': case['count']}[mode]


if __name__ == '__main__':
    work = Path(sys.argv[1]).resolve()
    plan = json.loads(Path(sys.argv[2]).read_bytes())
    folder = work / 'isolated'
    cases = json.loads((folder / 'cases.json').read_bytes())
    for mode in sys.argv[3:]:
        names = sorted(plan['sdks']) if mode == 'fixed' else ['python-3.55.1']
        results = serve(work, folder, plan, mode, names)
        for rows in results.values():
            verify(rows, cases, mode == 'fixed')
