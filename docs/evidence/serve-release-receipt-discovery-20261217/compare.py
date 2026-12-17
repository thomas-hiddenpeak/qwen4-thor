"""Check exactly which Chat definitions changed after file receipt qualification."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def frozen(commit, name):
    raw = subprocess.check_output(['git', 'show', commit + ':' + name], cwd=ROOT)
    return raw, sha256(raw).hexdigest()


def changes(before, after):
    assertions = {'stored_chat_list': 'stored_chat', 'stored_chat_messages': 'stored_chat_message'}
    output = {}
    for path in ('docs/serve-application-v1.schema.json', 'docs/serve-openapi-bundle-v1.json'):
        previous, old = frozen(before, path)
        current, new = frozen(after, path)
        doc = json.loads(current)
        schema = doc if '$defs' in doc else doc['components']['schemas']['serve-application-v1.schema.json']
        for key, item in assertions.items():
            assert schema['$defs'][key].pop('x-q4t-stored-page') == item
        assert json.loads(previous) == doc
        output[path] = dict(before=old, after=new, added=assertions)
    path = 'tools/serve_chat_storage/build_contract.py'
    previous, old = frozen(before, path)
    current, new = frozen(after, path)
    line = b"        result[name]['x-q4t-stored-page'] = item\n"
    assert current.count(line) == 1 and current.replace(line, b'') == previous
    output[path] = dict(before=old, after=new, added=line.decode())
    return output


if __name__ == '__main__':
    print(json.dumps(changes('109f6a0f0a05a485b56fa27479b5448407cb647f',
                             (HERE/'tip.txt').read_text().strip()), indent=2))
