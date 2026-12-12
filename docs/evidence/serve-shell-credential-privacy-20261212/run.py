"""Run the affected contracts on Thor and collect the post-commit fixture records."""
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    native, out = args.native.resolve(strict=True), args.out.resolve()
    if not any(out.is_relative_to(ROOT / key) for key in ('build', '.q4t-work')):
        parser.error('Use a new project build or work directory')
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    target = 'q4t_session_target_contract'
    unit = 'CMakeFiles/q4t_host_tests.dir/tests/server_prompt_registry_test.cpp.o'
    subprocess.run(['ninja', target, unit], cwd=native, check=True)
    workers = HERE.parent / 'serve-program-shell-baseline-20261212/workers.cpp'
    wrapper = out / 'workers.o'
    subprocess.run(['g++-14', '-std=c++23', '-Wall', '-Wextra', '-Werror', '-I',
                    ROOT / 'include', '-c', workers, '-o', wrapper], check=True)
    commands = subprocess.check_output(['ninja', '-t', 'commands', target], cwd=native, text=True)
    link = shlex.split(commands.splitlines()[-1].removeprefix(': && ').removesuffix(' && :'))
    link[link.index(f'CMakeFiles/{target}.dir/tests/server_session_target_test.cpp.o')] = unit
    link[1:1] = ['-Wl,--wrap=main', str(wrapper)]
    binary = out / 'contracts'
    link[link.index('-o') + 1] = str(binary)
    subprocess.run(link, cwd=native, check=True)
    with (out / 'contracts.txt').open('x') as log:
        subprocess.run([binary, '--required-list', HERE / 'cases.txt'], cwd=ROOT, stdout=log,
                       stderr=subprocess.STDOUT, timeout=90, check=True,
                       env=dict(os.environ, Q4T_TEST_OUTPUT_DIR=str(out / 'state')))
    records = {}
    for key, suffix in [('prompt', 'prompt.prompt_shell_legacy'), ('item', 'item.item_shell_discovery'),
                        ('conversation', 'conversation.conv_*')]:
        path, = (out / 'state').glob('prompts-*/objects/*.' + suffix + '.json')
        records[key] = json.loads(path.read_bytes())
    (out / 'records.json').write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n')
    with binary.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    host = {'arch': platform.machine(), 'model': Path('/proc/device-tree/model').read_bytes()
            .rstrip(b'\0').decode(), 'native_contract_sha256': digest, 'model_starts': 0}
    (out / 'thor.json').write_text(json.dumps(host, indent=2) + '\n')


if __name__ == '__main__':
    main()
