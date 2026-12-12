"""Run the count and execution credential contracts in both optional shell layouts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--native', type=Path, required=True)
    cli.add_argument('--out', type=Path, required=True)
    args = cli.parse_args()
    native, out = args.native.resolve(strict=True), args.out.resolve()
    if not any(out.is_relative_to(ROOT / name) for name in ('build', '.q4t-work')):
        cli.error('choose a new project build directory')
    out.mkdir(parents=True, exist_ok=False)
    units = [f'CMakeFiles/q4t_host_tests.dir/tests/server_{name}_test.cpp.o'
             for name in ('responses_tokens', 'responses_program')]
    target = 'q4t_session_target_contract'
    subprocess.run(['ninja', '-j12', target, *units], cwd=native, check=True)
    wrapper = out/'workers.o'
    subprocess.run(['g++-14', '-std=c++23', '-Wall', '-Wextra', '-Werror', '-I', ROOT/'include',
                    '-c', HERE.parent/'serve-program-shell-baseline-20261212/workers.cpp', '-o', wrapper], check=True)
    line = subprocess.check_output(['ninja', '-t', 'commands', target], cwd=native, text=True).splitlines()[-1]
    link = shlex.split(line.removeprefix(': && ').removesuffix(' && :'))
    i = link.index('CMakeFiles/' + target + '.dir/tests/server_session_target_test.cpp.o')
    link[i:i+1] = units
    link[1:1] = ['-Wl,--wrap=main', str(wrapper)]
    binary = out/'contracts'
    link[link.index('-o')+1] = str(binary)
    subprocess.run(link, cwd=native, check=True)
    with binary.open('rb') as exe:
        digest = hashlib.file_digest(exe, 'sha256').hexdigest()
    host = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                binary=digest, model_starts=0)
    (out/'thor.json').write_text(json.dumps(host, indent=2) + '\n')
    for layout in ('without-shell', 'with-shell'):
        folder = out/layout
        folder.mkdir()
        executable = folder/'contracts'
        os.link(binary, executable)
        if layout == 'with-shell':
            (folder/'hosted-shell').symlink_to((native/'hosted-shell').resolve(strict=True))
            assert (folder/'hosted-shell/shell.js').is_file()
        with (folder/'contracts.txt').open('x') as capture:
            subprocess.run([executable, '--required-list', HERE/'cases.txt'], stdout=capture,
                           stderr=subprocess.STDOUT, cwd=ROOT,
                           env=dict(os.environ, Q4T_TEST_OUTPUT_DIR=str(folder/'state')),
                           check=True, timeout=100)


if __name__ == '__main__':
    main()
