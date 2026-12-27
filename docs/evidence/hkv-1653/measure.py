"""Optional on-board CPU-only disk probe. No server, model, or GPU access."""
import csv
import datetime
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

from replay import ROOT, plan

REPO = ROOT.parents[2]
WORK = REPO / '.q4t-work/hkv-1653'
LOCK = Path(subprocess.check_output(
    ['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
    cwd=REPO, text=True).strip()).parent / '.q4t-work/gpu-exclusive.lock'
BLOCK = Path('/sys/block/nvme0n1')
VIN = next(Path('/sys/bus/i2c/devices/2-0044/hwmon').glob('hwmon*/power1_input'))


def stats():
    return list(map(int, (BLOCK / 'stat').read_text().split()))


def guard():
    if (LOCK.with_name(LOCK.name + '.recovery-required').exists()
            or json.loads(LOCK.read_text())['state'] != 'released'
            or shutil.disk_usage(WORK).free < 2**31):
        raise RuntimeError('ENV_ABORT: active lease, recovery or low space')
    if subprocess.run(['pgrep', '-x', 'q4t|fio|gdsio|nvcc|ptxas|cc1plus'],
                      stdout=subprocess.DEVNULL).returncode != 1:
        raise RuntimeError('ENV_ABORT: concurrent activity')


def main():
    WORK.mkdir(exist_ok=True, parents=True)
    assert VIN.with_name('label').read_text().strip() == 'VIN'
    assert (BLOCK / 'dev').read_text().strip().split(':')[0] == str(
        __import__('os').major(WORK.stat().st_dev))
    rows = json.loads((ROOT / 'rows.json').read_text())
    (WORK / 'requests.txt').write_text(plan(rows))
    run = WORK / datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    run.mkdir()
    guard()
    samples = []
    before = stats()
    for _ in range(50):
        samples.append((time.monotonic_ns(), int(VIN.read_text())))
        time.sleep(.01)
    guard()
    start = stats()
    if start[8] or start[2] - before[2] > 1024 or start[6]-before[6] > 8192:
        raise RuntimeError('ENV_ABORT: disk active')
    meta = dict(time=datetime.datetime.now().astimezone().isoformat(),
                model=(BLOCK/'device/model').read_text().strip(),
                start=start, idle_start=before, free=shutil.disk_usage(WORK).free,
                kernel=__import__('platform').release(), vin='ina238 VIN uW',
                sha256={n: hashlib.sha256((WORK/n).read_bytes()).hexdigest()
                        for n in ['probe', 'requests.txt']})
    print(run, flush=True)
    with (run/'bursts.csv').open('x') as out, (run/'init.txt').open('x') as err:
        proc = subprocess.Popen([WORK / 'probe'], cwd=WORK, stdout=out, stderr=err)
        try:
            t0 = time.monotonic_ns()
            while proc.poll() is None:
                if len(samples) % 5 == 0:
                    guard()
                if time.monotonic_ns()-t0 > 8_000_000_000:
                    raise RuntimeError('probe time limit')
                samples.append((time.monotonic_ns(), int(VIN.read_text())))
                time.sleep(.01)
            if proc.returncode:
                raise RuntimeError((run/'init.txt').read_text())
            guard()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    meta.update(end=stats(), returned=proc.returncode)
    (run/'device.json').write_text(json.dumps(meta, indent=2)+'\n')
    with (run/'vin.csv').open('w') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['monotonic_ns', 'VIN_uW'])
        w.writerows(samples)


if __name__ == '__main__':
    main()
