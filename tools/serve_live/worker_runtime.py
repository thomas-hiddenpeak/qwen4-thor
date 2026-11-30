"""Check the host dynamic-library closure for explicitly selected Live workers."""
import argparse
import os
from pathlib import Path
import re
import subprocess

from tools.serve_service import package


def check(worker, digest):
    loaders = {'aarch64': '/lib/ld-linux-aarch64.so.1',
               'x86_64': '/lib64/ld-linux-x86-64.so.2'}
    loader = loaders.get(os.uname().machine)
    package.require(loader is not None, 'no media worker loader for this host')
    fd = os.open(worker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        package.verify_live_worker(stream, digest)
        # Inspect the same inode that was verified, with the service environment.
        # --list asks the system ELF loader to resolve dependencies without main().
        result = subprocess.run([loader, '--list', f'/proc/self/fd/{fd}'], pass_fds=(fd,),
                                env={'LC_ALL': 'C'}, text=True, capture_output=True,
                                timeout=5)
    output = result.stdout + result.stderr
    missing = sorted(set(re.findall(r'([A-Za-z0-9_+.\-]+\.so[.\w-]*)'
                                    r'(?:: cannot open shared object file|\s*=> not found)',
                                    output)))
    if result.returncode or missing:
        reason = ', '.join(missing) if missing else 'ELF resolution failed'
        raise RuntimeError(f'{worker.name} cannot load on this host: {reason}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', type=Path, required=True,
                        help='issued engine directory containing manifest.json')
    parser.add_argument('--worker', choices=package.LIVE_WORKERS, action='append', required=True)
    args = parser.parse_args()
    pins = package.read(args.engine/'manifest.json').get('live_workers', {}).get('files', {})
    for name in dict.fromkeys(args.worker):
        package.require(name in pins, f'{name} is absent from this engine')
        check(args.engine/name, pins[name])
        print(f'{name} loader dependencies resolved')


if __name__ == '__main__':
    main()
