"""Run four fixed shell cases in q4t's real resource-limited process domain."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'runtime', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build, runtime, output = (p.resolve() for p in
                              (args.build, args.runtime, args.output))
    output.mkdir(parents=True, exist_ok=False)
    asset = (runtime / 'shell.js').read_bytes()
    lock = json.loads((ROOT / 'tools/serve_responses/shell_runtime/lock.json').read_bytes())
    digest = hashlib.sha256(asset).hexdigest()
    if digest != lock['runtime_sha256']:
        raise ValueError('Runtime identity differs from the pinned asset')

    def literal(text):
        if ')Q4Tprobe"' in text:
            raise ValueError('Fixture delimiter collides with source')
        return 'R"Q4Tprobe(' + text + ')Q4Tprobe"'

    def recipe(target):
        line = subprocess.check_output(
            ['ninja', '-t', 'commands', target], cwd=build, text=True).splitlines()[-1]
        return shlex.split(line.removeprefix(': && ').removesuffix(' && :'))

    script = asset.decode() + '\n' + (HERE / 'commands.mjs').read_text()
    (output / 'worker-check-data.h').write_text(
        'static constexpr char shell_data[]=' + literal(script) +
        ';\nstatic constexpr char web_data[]=' + literal((HERE / 'web-fixture.js').read_text()) + ';\n')
    main_object = output / 'worker.o'
    compile_args = recipe('CMakeFiles/q4t_tests.dir/tests/server_responses_tokens_test.cpp.o')
    for flag, value in [('-MF', str(main_object.with_suffix('.d'))),
                        ('-MT', str(main_object)), ('-o', str(main_object)),
                        ('-c', str(HERE / 'worker.cpp'))]:
        compile_args[compile_args.index(flag) + 1] = value
    compile_args[1:1] = ['-I' + str(output), '-I' + str(ROOT / 'src/server'),
                         '-isystem', str(ROOT / 'third_party/quickjs')]
    subprocess.run(compile_args, cwd=build, check=True)
    link = recipe('q4t_session_target_contract')
    objects = [x for x in link if x.endswith('.cpp.o')]
    if len(objects) != 2:
        raise ValueError('Unexpected native link recipe')
    link.remove(objects[0])
    link[link.index(objects[1])] = str(main_object)
    binary = output / 'worker-check'
    link[link.index('-o') + 1] = str(binary)
    subprocess.run(link, cwd=build, check=True)
    rows = json.loads(subprocess.check_output([binary], timeout=25))
    report = {'arch': platform.machine(),
              'model': Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
              'runtime_sha256': digest,
              'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
              'runs': rows}
    (output / 'thor.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
