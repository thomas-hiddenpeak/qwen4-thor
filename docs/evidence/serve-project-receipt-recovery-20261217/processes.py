"""Communication through private pipes only. Do not pass the GPU lease into SDKs."""
from pathlib import Path
import json
import os
import subprocess
import sys

work = Path(__file__).resolve().parent
root = work.parents[1]
package = work.parent / "serve-recovery-request-binding-20261217/client"
plan = json.loads((work / "paths.json").read_bytes())
modes = [(sdk, mode) for sdk in plan["sdks"]
         for mode in (["sync", "async"] if sdk.startswith("python") else ["node"])]


def invoke(cmd, cfg):
    env = {k:v for k, v in os.environ.items() if k in ("LANG", "PATH", "TZ", "HOME")}
    if cfg.get("ca"):
        env["NODE_EXTRA_CA_CERTS"] = str(cfg["ca"])
    env["TMPDIR"] = str(work)
    result = subprocess.run(cmd, cwd=work, input=json.dumps(cfg).encode(),
                            env=env, timeout=50, capture_output=True)
    if result.returncode:
        error = result.stderr.decode(errors="replace")
        if cfg.get("token"):
            error = error.replace(cfg["token"], "[redacted]")
        raise RuntimeError((Path(cmd[0]).name, result.returncode, error[-1800:]))
    return json.loads(result.stdout)


def sdk_request(sdk, mode, config):
    exe = plan["sdks"][sdk]
    cmd = ([exe, "-IB", work / "sdk.py", package] if sdk.startswith("python-")
           else [plan["node"], work / "sdk.mjs", package, exe])
    row = invoke(cmd, dict(config, mode=mode))
    assert row["sdk"] == sdk and row["mode"] == mode
    return row


def app(directory, scope, **options):
    return invoke([sys.executable, "-IB", work / "app.py"],
                  dict(directory=str(directory), scope=scope, **options))
