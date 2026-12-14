"""Project Chat history through either a packaged or current Python request builder."""
import json
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
import chat_client as client

rows = json.load(sys.stdin)
out = {}
for name, messages in rows.items():
    original = client.dump_json(messages)
    out[name] = client.make_request(messages, [])['messages']
    assert original == client.dump_json(messages)
print(json.dumps(dict(projection=out, reader=sha256(Path(client.__file__).read_bytes()).hexdigest())))
