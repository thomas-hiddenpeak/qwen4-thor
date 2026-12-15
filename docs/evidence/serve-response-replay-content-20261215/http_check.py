"""Read seven native responses and six isolated fault records on loopback."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def serve(work, folder, plan, label, names):
    # The native fixture accepts 100 connections, including shutdown.
    assert (4 if label == 'citations' else 22) * len(names) < 100
    ready = folder / 'ready.json'
    payload = (folder / 'cases.json').read_bytes()
    assert not ready.exists()
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith('_proxy')}
    env['NO_PROXY'] = '127.0.0.1,localhost'
    with (work / (label + '-server.log')).open('x') as server:
        proc = subprocess.Popen([work / "testfinal", '--responses-api-fixture', folder],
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
                prefix = 'citation_' if label == 'citations' else ''
                sdk = plan['sdks'][version]
                command = ([sdk, '-IBWignore', work / (prefix + 'sdk.py'), url] if version.startswith('python-')
                           else [plan['node'], work / (prefix + 'sdk.mjs'), sdk, url])
                res = subprocess.run(command, env=env, input=payload, capture_output=True, timeout=45)
                if res.returncode:
                    (work / (label + '-' + version + '-fail.log')).write_bytes(res.stderr)
                    return {'failure': res.returncode}
                data = json.loads(res.stdout)
                assert data['version'] == version
                return data['rows']

            with ThreadPoolExecutor(3) as pool:
                results = dict(zip(names, pool.map(call, names)))
            (work / (label + '-http.json')).write_text(json.dumps(results, indent=2) + '\n')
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
    print(label, [(name, len(rows)) for name, rows in results.items()], flush=True)
    return results


def verify(rows, cases):
    assert len(rows) == (4 if set(cases) == {'visible', 'early'} else 22)
    for key, (status, result, size) in rows.items():
        name, mode = key.split('/')
        case = cases[name]
        if mode == 'tenant':
            assert status == 404 and not size, key
        elif not case['original'] and mode != 'json':
            assert [status, result, size] == [503, 'response_state_invalid', None], (key, status, result)
        else:
            assert (status, result) == (200, case['status']), (key, status, result)
            assert size == {'json': None, 'suffix': 1, 'full': case['count']}[mode]


if __name__ == '__main__':
    work = Path(sys.argv[1]).resolve()
    plan = json.loads(Path(sys.argv[2]).read_bytes())
    if '--citations' in sys.argv:
        folder = work / 'citations'
        cases = json.loads((folder / 'cases.json').read_bytes())
        rows = serve(work, folder, plan, 'citations', sorted(plan['sdks']))
        for part in rows.values():
            verify(part, cases)
        sys.exit(0)
    folder = work / 'isolated'
    cases = json.loads((folder / 'cases.json').read_bytes())
    results = {}
    if '--resume' in sys.argv:
        initial = json.loads((work / 'testfinal-http.json').read_bytes())
        assert set(initial) == set(plan['sdks'])
        for name, rows in initial.items():
            if 'failure' not in rows:
                verify(rows, cases)
                results[name] = rows
        assert len(results) == 4
    remaining = sorted(plan['sdks'].keys() - results.keys())
    for start in range(0, len(remaining), 4):
        batch = remaining[start:start + 4]
        label = 'supplement' if '--resume' in sys.argv else 'batch-' + str(start)
        received = serve(work, folder, plan, label, batch)
        for name, rows in received.items():
            verify(rows, cases)
            results[name] = rows
    assert set(results) == set(plan['sdks'])
    print('Verified reads:', sum(map(len, results.values())))
