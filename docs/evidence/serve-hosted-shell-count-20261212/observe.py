"""Measure the native count planner, issued BPE and scoped store on a Thor CPU."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shlex
import subprocess

from tokenizers import Tokenizer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def command(build, target):
    recipe = subprocess.check_output(
        ['ninja', '-t', 'commands', target], cwd=build, text=True
    ).splitlines()[-1]
    if recipe.startswith(': && '):
        recipe = recipe.removeprefix(': && ').removesuffix(' && :')
    return shlex.split(recipe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('tokenizer', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build, model, output = (p.resolve() for p in
                            (args.build, args.tokenizer, args.output))
    output.mkdir(parents=True, exist_ok=False)
    obj = output / 'measure.o'
    target = 'CMakeFiles/q4t_tests.dir/tests/server_responses_tokens_test.cpp.o'
    compile_args = command(build, target)
    # Use the ABI and include directories of the native target. This separate
    # observation owns its object, depfile and executable.
    for flag, value in [('-MF', str(obj.with_suffix('.d'))), ('-MT', str(obj)),
                        ('-o', str(obj)), ('-c', str(HERE / 'measure.cpp'))]:
        compile_args[compile_args.index(flag) + 1] = value
    compile_args.insert(1, '-I' + str(ROOT / 'src/server'))
    subprocess.run(compile_args, cwd=build, check=True)
    link = command(build, 'q4t_session_target_contract')
    original = [i for i in link if i.endswith('.cpp.o')]
    if len(original) != 2:
        raise ValueError('Unexpected native link recipe')
    link.remove(original[0])
    link[link.index(original[1])] = str(obj)
    binary = output / 'count'
    link[link.index('-o') + 1] = str(binary)
    subprocess.run(link, cwd=build, check=True)
    observation = json.loads(subprocess.check_output(
        [binary, model, output / 'objects'], cwd=ROOT, text=True))
    reference = Tokenizer.from_file(str(model))
    for row in observation['cases'].values():
        if 'prompt' in row:
            row['independent_bpe_tokens'] = len(reference.encode(
                row['prompt'], add_special_tokens=False).ids)
    observation['tokenizer_sha256'] = hashlib.sha256(model.read_bytes()).hexdigest()
    observation['driver_sha256'] = hashlib.sha256(binary.read_bytes()).hexdigest()
    observation['arch'] = platform.machine()
    observation['model'] = Path('/proc/device-tree/model').read_bytes().rstrip(
        b'\0').decode()
    (output / 'thor.json').write_text(json.dumps(observation, indent=2) + '\n')


if __name__ == '__main__':
    main()
