"""Drive the isolated HTTP client in a subprocess. No credential in argv or receipts."""
import json
from pathlib import Path
import subprocess


def run(port, ca, keys, model, out, get, proc, ingress):
    here = Path(__file__).resolve().parent
    python = json.loads((here/'paths.json').read_bytes())['sdks']['python-3.55.1']
    assert proc.poll() is None and ingress.poll() is None
    payload = dict(port=port, ca=str(ca), keys=keys, model=model, out=str(out),
                   model_pid=proc.pid, ingress_pid=ingress.pid)
    subprocess.run([python, '-IB', here/'media.py'], input=json.dumps(payload).encode(),
                   check=True, timeout=162)
    assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200
    return json.loads((out/'business.json').read_bytes())
