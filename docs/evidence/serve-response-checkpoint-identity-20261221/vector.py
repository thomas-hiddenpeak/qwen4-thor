"""Produce local fixture checkpoints and consume the independent Node and Python forms."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(sys.argv[1])/"tools/serve_responses"))
import stream_client as reader

auth = dict(key=bytes(range(32)),scope="project/docs")
data = json.load(sys.stdin)
out = {}
for label,item in data["vectors"].items():
    saved = data.get("saved",{}).get(label)
    if saved is None:
        cursor = reader.ResponseStreamCursor(item["rid"])
        try:
            reader.read_response_terminal(item["prefix"],cursor=cursor,request=item["body"])
        except reader.ResponseStreamProtocolError as exc:
            assert "before a terminal" in str(exc)
        else:
            raise AssertionError(label)
    else:
        cursor = reader.ResponseStreamCursor.from_checkpoint(saved, response_id=item["rid"], **auth)
    value = cursor.checkpoint(**auth)
    assert cursor.sequence_number==len(item["prefix"])-1 and not cursor.terminal
    assert len(value)<=512 and "private_name" not in value and "pmpt_docs" not in value
    assert not any(part in value for part in ("resp_origin","conv_source","private_model"))
    if saved is not None:
        assert saved == value
    out[label] = value
print(json.dumps(out))
