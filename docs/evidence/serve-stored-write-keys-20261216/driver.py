"""Run six SDKs over a pipe, retaining the SDK's attempts, path and payload."""
import json
from pathlib import Path
import select
import subprocess

HERE = Path(__file__).resolve().parent


def perform(cfg, label, cases, dispatch):
    location = cfg["sdks"][label]
    argv = ([location, "-IB", HERE/"sdk.py"] if label.startswith("python-")
            else [cfg["node"], HERE/"sdk.mjs", location])
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True)
    calls = []
    try:
        print(json.dumps(cases), file=proc.stdin, flush=True)
        case = -1
        for _ in range(3*len(cases)+1):
            if not select.select([proc.stdout], [], [], 20)[0]:
                raise TimeoutError(label)
            line = proc.stdout.readline()
            if not line:
                raise ValueError(f"{label} exited before returning the result")
            row = json.loads(line)
            if "outcomes" in row:
                proc.stdin.close()
                assert proc.wait(timeout=5)==0 and row["sdk"]==label
                assert len(row["outcomes"])==len(cases)==case+1
                return dict(calls=calls, outcomes=row["outcomes"])
            if row["retry"]=="0":
                case+=1
            assert 0 <= case < len(cases) and row["retry"] in ("0","1","2"), row
            assert row["key"] == cases[case]["key"]
            result=dispatch(label, case, cases[case], row)
            calls.append(dict(case=case, **row, result=result))
            print(json.dumps(result), file=proc.stdin, flush=True)
        raise AssertionError("Unexpected additional SDK submissions")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
