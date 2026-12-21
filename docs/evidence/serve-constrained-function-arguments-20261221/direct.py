"""Check all raw values and terminal events before testing SDK projections."""
from pathlib import Path
from collections import Counter
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(here), str(root / "tools/serve_responses")]
import stream_client as reader
from cases import messages, rows
import edges
import boundary

review = sys.argv[3:] == ['--review']


def read(row, answer, events):
    result = []
    request = row["request"]
    initial = json.dumps(request)
    for mode in (("json", "resume") if review else ("resume",) if "spent" in row else ("json", "stream", "resume")):
        cursor = reader.ResponseStreamCursor("resp_docs", 5 if mode == "resume" else None)
        try:
            if mode == "json":
                resource = answer
            else:
                resource = reader.read_response_terminal(events[-1:] if mode == "resume" else events,
                                                         cursor=cursor, request=request)
            calls = reader.response_client_calls(resource, request=request)
            assert calls == [x for x in answer["output"] if x["type"] == "function_call"]
            value = "delivered"
        except reader.ResponseStreamProtocolError as exc:
            assert exc.response_id == "resp_docs"
            value = str(exc)
        result.append([value, cursor.terminal, cursor.sequence_number])
        assert json.dumps(request) == initial
    return result


if review:
    matrix = [(row, *boundary.mixed(row)) for row in boundary.rows()]
else:
    matrix = [(row, *messages(row)) for row in rows()]
    matrix.extend((row, *edges.messages(row)) for row in edges.rows())
records = {row["name"]: read(row, answer, events) for row, answer, events in matrix}
fixtures = [dict(row, review=review, answer=answer, events=events) for row, answer, events in matrix]
node = json.loads(subprocess.check_output(["node", here / "direct.mjs", root],
                                         input=json.dumps(fixtures), text=True, timeout=45))
if not review:
    assert node == records
print(Counter(tuple(x[0] for x in result) for result in records.values()))
Path(sys.argv[2]).write_text(json.dumps(dict(python=records, node=node)))
