"""Compare installed client builders against the same six assistant replies."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ISSUED = HERE.parent / "serve-observer-mov-release-20261213/registration/packages.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inspect():
    data = subprocess.check_output([sys.executable, "-IB", HERE / "verify.py", "--export"])
    cases = [c["message"] for row in json.loads(data)["rows"] for c in row["expected"]]
    python = """
import json,sys
sys.path.insert(0,sys.argv[1])
import chat_client as client
for msg in json.load(sys.stdin):
    assert client.make_request([msg],[])["messages"][0]["audio"] == msg["audio"]
    ref=dict(role="assistant",audio=dict(id=msg["audio"]["id"]))
    assert client.make_request([ref],[])["messages"] == [ref]
"""
    node = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const client = await import(process.argv[1] + '/js/chat_client.mjs');
for (const msg of JSON.parse(readFileSync(0, 'utf8'))) {
  assert.deepEqual(client.makeRequest([msg]).messages[0].audio, msg.audio);
  const ref = {role: 'assistant', audio: {id: msg.audio.id}};
  assert.deepEqual(client.makeRequest([ref]).messages, [ref]);
}
"""
    pairs = json.loads(ISSUED.read_bytes())
    report = {}
    for role in ("primary", "fallback"):
        pair = pairs[role]
        package = Path(pair["package"])
        clients = package / "engine/clients"
        module = clients / "tools/examples"
        assert digest(package / "manifest.json") == pair["manifest_sha256"]
        assert digest(package / "engine/manifest.json") == pair["engine_manifest_sha256"]
        expected = json.loads((package / "engine/manifest.json").read_bytes())["chat_sdk_readers"]
        assert all(digest(clients / key) == pair["client_files"][key] == val
                   for key, val in expected.items())
        for cmd in ([sys.executable, "-IB", "-c", python, module],
                    ["node", "--input-type=module", "-e", node, module]):
            subprocess.run(cmd, input=json.dumps(cases).encode(), check=True, timeout=20)
        report[role] = dict(manifest=pair["manifest_sha256"], clients=expected,
                            unprojected_each=len(cases), accepted_id_only_each=len(cases))
    return report


if __name__ == "__main__":
    print(json.dumps(inspect(), indent=2))
