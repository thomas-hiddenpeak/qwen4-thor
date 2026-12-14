"""Compare the two issued CLIs and the recovered source on the original empty paths."""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT/'tools').exists():
    ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import device_domain as d

MODULE = Path('tools/serve_recovery/device_domain.py')
CLI = MODULE.with_name('service.py')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def attempt(entry, state, lock):
    reply = subprocess.run([sys.executable, '-IB', entry, 'device-domain', 'disarm',
                            '--directory', state, '--lease-path', lock], check=False,
                           timeout=15, capture_output=True, text=True)
    data = json.loads(reply.stderr if reply.returncode else reply.stdout)
    if data.get('category') == 'FileNotFoundError':
        data['reason'] = data['reason'].replace(str(state), 'STATE')
    return dict(code=reply.returncode, reply=data)


def exercise(package, missing):
    helper = package/'bin/q4t-device-control'
    files = json.loads((package/'manifest.json').read_bytes())['files']
    for rel in ('bin/q4t-device-control', 'source/'+str(MODULE), 'source/'+str(CLI)):
        assert digest(package/rel) == files[rel]
    uid, gid = map(int, (os.environ['SUDO_UID'], os.environ['SUDO_GID']))
    data = dict(manifest=digest(package/'manifest.json'),
                previous=files['source/'+str(MODULE)], helper=digest(helper), source=digest(ROOT/MODULE))
    with tempfile.TemporaryDirectory(dir='/run', prefix='q4t-partial-cli-') as tmp:
        state, lock = Path(tmp)/'state', Path(tmp)/'lease'
        config = d.initialize(state, str(uuid.uuid4()), uid, gid, helper, data['helper'])['configuration']
        group, pins = d.names(config)
        assert not os.path.lexists(group) and not os.path.lexists(pins)

        def paths():
            return [group.exists(), pins.exists()]

        try:
            with lock.open('x+') as stream:
                os.fchown(stream.fileno(), uid, gid)
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with d.scope(config, create=True):
                    pass
                (group if missing == 'group' else pins).rmdir()
                data['start'] = paths()
                data['busy'] = attempt(ROOT/CLI, state, lock)
                assert paths() == data['start']
            data['issued'] = attempt(package/'source'/CLI, state, lock)
            data['retained'] = paths()
            data['fixed'] = attempt(ROOT/CLI, state, lock)
            data['again'] = attempt(ROOT/CLI, state, lock)
            data['end'] = paths()
            data['final'] = d.status(state)
        finally:
            for path in (pins, group):
                if path.exists():
                    path.rmdir()
    return data


if __name__ == '__main__':
    assert os.geteuid() == 0
    os.umask(0o077)
    for role, package in zip(('primary', 'fallback'), sys.argv[1:], strict=True):
        for missing in ('group', 'pins'):
            print(json.dumps(dict(role=role, missing=missing, **exercise(Path(package), missing))), flush=True)
