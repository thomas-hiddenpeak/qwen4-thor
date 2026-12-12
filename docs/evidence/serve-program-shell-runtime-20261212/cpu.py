"""Run the affected Responses and container contracts beside the real optional asset and without it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True, help='qualified Ninja build directory')
    parser.add_argument('--out', type=Path, required=True, help='new directory under build or .q4t-work')
    args = parser.parse_args()
    native, out = args.native.resolve(strict=True), args.out.resolve()
    if not any(out.is_relative_to(ROOT / name) for name in ('build', '.q4t-work')):
        parser.error('choose a project build or work directory')
    out.mkdir(parents=True, exist_ok=False)
    source_map = native / 'generated/q4t/server/chat_protocol_sources.json'
    assert all(digest(ROOT / name) == sha for name, sha in json.loads(source_map.read_bytes()).items())
    units = ['CMakeFiles/q4t_host_tests.dir/tests/' + name + '.cpp.o' for name in (
        'server_responses_program_execution_test', 'server_responses_program_test',
        'server_responses_api_test', 'server_responses_tokens_test')]
    subprocess.run(['ninja', '-j4', *units], cwd=native, check=True)
    wrapper = out / 'workers.o'
    subprocess.run(['g++-14', '-std=c++23', '-Wall', '-Wextra', '-Werror',
                    '-I', ROOT / 'include', '-c',
                    HERE.parent / 'serve-program-shell-baseline-20261212/workers.cpp',
                    '-o', wrapper], check=True)
    target = 'q4t_session_target_contract'
    command = subprocess.check_output(['ninja', '-t', 'commands', target], cwd=native, text=True)
    link = shlex.split(command.splitlines()[-1].removeprefix(': && ').removesuffix(' && :'))
    pos = link.index('CMakeFiles/' + target + '.dir/tests/server_session_target_test.cpp.o')
    link[pos:pos+1] = units
    link[1:1] = ['-Wl,--wrap=main', str(wrapper)]
    binary = out / 'program-contract'
    link[link.index('-o') + 1] = str(binary)
    subprocess.run(link, cwd=native, check=True)

    cases = HERE / 'cases.txt'
    listed = subprocess.check_output([binary, '--list'], cwd=ROOT, text=True).splitlines()
    assert set(cases.read_text().splitlines()) <= set(listed)
    state = out / 'state'
    state.mkdir()
    for mode in ('minimal', 'installed'):
        if mode == 'installed':
            (out / 'hosted-shell').symlink_to(native / 'hosted-shell', target_is_directory=True)
            assert (out / 'hosted-shell/shell.js').is_file()
        with (out / (mode + '.txt')).open('x') as log:
            subprocess.run([binary, '--required-list', cases], cwd=ROOT, stdout=log,
                           stderr=subprocess.STDOUT,
                           env=dict(os.environ, Q4T_TEST_OUTPUT_DIR=str(state)),
                           check=True, timeout=140)
        print((out / (mode + '.txt')).read_text(), end='')



if __name__ == '__main__':
    main()
