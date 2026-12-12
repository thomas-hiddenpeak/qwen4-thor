"""Exercise the linked q4t shell, container transaction and optional asset."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def recipe(build, target):
    line = subprocess.check_output(['ninja', '-t', 'commands', target],
                                   cwd=build, text=True).splitlines()[-1]
    return shlex.split(line.removeprefix(': && ').removesuffix(' && :'))


def measure(build, runtime, output):
    output.mkdir(parents=True, exist_ok=False)
    obj = output / 'measure.o'
    args = recipe(build, 'CMakeFiles/q4t_tests.dir/tests/server_responses_tokens_test.cpp.o')
    args.insert(1, '-I' + str(ROOT / 'src/server'))
    for key, value in [('-MF', obj.with_suffix('.d')), ('-MT', obj),
                       ('-o', obj), ('-c', HERE / 'measure.cpp')]:
        args[args.index(key) + 1] = str(value)
    subprocess.run(args, cwd=build, check=True)
    binary = output / 'q4t-shell-workspace'
    link = recipe(build, 'q4t_session_target_contract')
    objects = [item for item in link if item.endswith('.cpp.o')]
    assert len(objects) == 2
    link.remove(objects[0])
    link[link.index(objects[1])] = str(obj)
    link[link.index('-o') + 1] = str(binary)
    subprocess.run(link, cwd=build, check=True)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w') as zipped:
        for name, contents in [('SKILL.md', '---\nname: visit\ndescription: Signed note\n---\n# Visit\n'),
                               ('note.txt', 'original skill\n')]:
            item = zipfile.ZipInfo('visit/' + name)
            item.external_attr = 0o100644 << 16
            zipped.writestr(item, contents)
    config = output / 'container.json'
    config.write_text(json.dumps({'name': 'workspace-owner', 'skills': [{
        'type': 'inline', 'name': 'visit', 'description': 'Signed note',
        'source': {'type': 'base64', 'media_type': 'application/zip',
                   'data': base64.b64encode(archive.getvalue()).decode()}}]}))

    def run(label, mode):
        data = subprocess.check_output([binary, output / label, config, mode],
                                       text=True, timeout=65)
        return json.loads(data)

    missing = run('missing', 'unavailable')
    shutil.copytree(runtime, output / 'hosted-shell')
    script = output / 'hosted-shell/shell.js'
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    result = run('native', 'action')
    (output / 'native-raw.json').write_text(json.dumps(result, indent=2) + '\n')
    with script.open('ab') as file:
        file.write(b'\n')
    tampered = run('altered', 'unavailable')
    return {'arch': platform.machine(),
            'model': Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
            'driver_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
            'runtime_sha256': digest, 'workspace': result, 'missing': missing,
            'tampered': tampered, 'model_starts': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['build', 'runtime', 'output']:
        parser.add_argument(name, type=Path)
    options = parser.parse_args()
    paths = [p.resolve() for p in (options.build, options.runtime, options.output)]
    record = measure(*paths)
    (paths[2] / 'thor.json').write_text(json.dumps(record, indent=2) + '\n')
