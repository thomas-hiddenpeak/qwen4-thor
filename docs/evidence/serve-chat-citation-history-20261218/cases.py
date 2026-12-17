"""Exercise the two unpacked clients and the production CPU admission paths."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys


def cases():
    def turn(n, *, parts=False):
        cite = dict(type="url_citation", url_citation=dict(
            url="x:doc", title="A", start_index=1, end_index=3))
        content = ([dict(type="text", text="答🌱"), dict(type="refusal", refusal="乙")]
                   if parts else "答🌱乙")
        return dict(role="assistant", content=content, annotations=[cite] * n)

    def chat(*msgs):
        return dict(messages=[*msgs, dict(role="user", content="go")],
                    enable_thinking=False, parse_response=False)

    for n in (0, 1, 4096, 4097, 4800, 5036, 5040, 5041):
        yield str(n), chat(turn(n))
    # A bare Chat body with 5040 citations costs 65530 values. A preflight
    # wrapper alone adds two. Test the exact boundary on each path.
    named = dict(turn(5040), name='a')
    yield 'preflight-full', dict(messages=[named], user='u')
    yield 'chat-full', dict(messages=[named], user='u', enable_thinking=False)
    yield 'one-over', dict(messages=[named, dict(role='user', content='go')])
    yield 'split', chat(turn(2700), turn(2000))
    yield 'split-over', chat(turn(2600), turn(2500))
    yield 'parts', chat(turn(4097, parts=True))
    for name, patch in [('uri', dict(url='relative')), ('end', dict(end_index=4))]:
        msg = turn(4097, parts=True)
        ref = msg['annotations'][-1]
        msg['annotations'][-1] = dict(ref, url_citation=dict(ref['url_citation'], **patch))
        yield name, chat(msg)


def python_reader(path):
    sys.path.insert(0, str(Path(path).resolve()/'tools/examples'))
    import chat_client as chat
    for line in sys.stdin:
        body = json.loads(line)
        try:
            projected = chat.make_request(body['messages'], [])['messages']
            assert projected == body['messages']
            chat.dump_json(dict(body, messages=projected))
            print('ok')
        except chat.ProtocolError as exc:
            print(str(exc))


NODE = """
import {pathToFileURL} from 'node:url';
import {createInterface} from 'node:readline';
import assert from 'node:assert/strict';
const c = await import(pathToFileURL(process.argv[1]+'/tools/examples/js/chat_client.mjs'));
for await(const row of createInterface({input:process.stdin})){
  const body=JSON.parse(row);
  try {
    const {messages}=c.makeRequest(body.messages);
    assert.deepEqual(messages,body.messages);
    c.stringifyJson({...body,messages});
    console.log('ok');
  } catch(e) {
    if(!(e instanceof c.ProtocolError))throw e;
    console.log(e.message);
  }
}
"""


def encode(row):
    return json.dumps(row, ensure_ascii=False, separators=(',', ':'))


def run(probe, before, after):
    bodies = {name: encode(body) for name, body in cases()}
    out = {name: dict(sha256=hashlib.sha256(raw.encode()).hexdigest())
           for name, raw in bodies.items()}

    def collect(cmd, field, data, decode=str):
        response = subprocess.run(cmd, input=''.join(r+'\n' for r in data), text=True,
                                  capture_output=True, check=True, timeout=45)
        assert not response.stderr, response.stderr
        for row, line in zip(out.values(), response.stdout.splitlines(), strict=True):
            row[field] = decode(line)

    for kind in ('chat', 'preflight'):
        collect([probe], kind, [encode(dict(kind=kind, raw=raw if kind=='chat'
                else '{"request":'+raw+'}')) for raw in bodies.values()], json.loads)
    for label, path in [('before', before), ('after', after)]:
        collect([sys.executable, '-IB', __file__, '--python', path],
                label+'_python', bodies.values())
        collect(['node', '--input-type=module', '-e', NODE, path],
                label+'_node', bodies.values())
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    if sys.argv[1] == '--python':
        python_reader(sys.argv[2])
    else:
        run(*sys.argv[1:])
