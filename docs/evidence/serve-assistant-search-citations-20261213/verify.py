"""Verify the original search, both native projections and six SDK observations."""
import gzip
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent


def events(http):
    headers, body = http.split("\r\n\r\n", 1)
    assert headers.startswith("HTTP/1.1 200 ") and "text/event-stream" in headers.lower()
    blocks = body.split("\r\n\r\n")
    assert blocks[-2:] == ["event: done\r\ndata: [DONE]", ""]
    result = []
    for block in blocks[:-2]:
        name, data = block.split("\r\n")
        assert name.startswith("event: ") and data.startswith("data: ")
        result.append((name[7:], json.loads(data[6:])))
    return result


def check_projection(capture, before, search, part, message_id):
    resource = json.loads(capture["message"])
    stream = events(capture["stream"])
    names = [name for name, _ in stream]
    assert names[-1] == "thread.run.completed"
    assert resource["id"] == message_id
    terminal, = [data for name, data in stream if name == "thread.message.completed"]
    assert resource == terminal
    text = resource["content"][0]["text"]
    assert text["value"] == part["text"]
    native, = part["annotations"]
    ref, = text["annotations"]
    marker = "[file:" + native["file_id"] + "]"
    assert ref["type"] == "file_citation"
    assert ref["file_citation"] == {"file_id": native["file_id"]}
    assert ref["end_index"] == native["index"]
    message_deltas = [row["delta"]["content"][0] for name, row in stream
                      if name == "thread.message.delta"]
    assert "".join(row["text"].get("value", "") for row in message_deltas) == part["text"]
    references = [ref for row in message_deltas for ref in row["text"].get("annotations", [])]
    tool_deltas = [row for name, row in stream if name == "thread.run.step.delta"]
    steps = [row for name, row in stream if name == "thread.run.step.completed"]
    done, = [row for row in steps if row["step_details"]["type"] == "tool_calls"]
    expected_call = {"type": "file_search", "id": search["id"], "file_search": {}}
    assert done["step_details"]["tool_calls"] == [expected_call]
    if before:
        assert (ref["start_index"], ref["text"]) == (native["index"], "")
        assert not references and not tool_deltas
        return
    assert references == [dict(ref, index=0)]
    assert ref["text"] == marker == text["value"][ref["start_index"]:ref["end_index"]]
    assert ref["start_index"] == native["index"] - len(marker)
    delta, = tool_deltas
    assert delta["id"] == done["id"]
    assert delta["delta"]["step_details"]["tool_calls"] == [dict(expected_call, index=0)]
    assert names.index("thread.run.step.delta") < names.index("thread.run.step.completed")
    assert names.index("thread.run.step.completed") < names.index("thread.message.delta")
    return len(stream), ref


def main():
    host = json.loads((HERE / "host.json").read_bytes())
    original = (HERE.parents[2] / host["original"]).read_bytes()
    assert hashlib.sha256(original).hexdigest() == host["original_sha256"]
    record = json.loads(original)
    assert record["chunks"][-1]["response"] == record["result"]
    assert [x["sequence_number"] for x in record["chunks"]] == list(range(81))
    search, msg = record["result"]["output"]
    part, = msg["content"]
    assert search["type"] == "file_search_call" and search["status"] == "completed"
    assert part["annotations"][0]["filename"] == "EVALUATION.md"
    wire = json.loads(gzip.decompress((HERE / "wire.json.gz").read_bytes()))
    check_projection(wire["before"], True, search, part, msg["id"])
    frames, ref = check_projection(wire["after"], False, search, part, msg["id"])
    assert host["arch"] == "aarch64" and "Thor" in host["model"] and host["gpu_starts"] == 0
    assert len(host["registered_source_sha256"]) == 5
    tests = (HERE / "contracts.txt").read_text()
    assert tests.count("[FAIL]") == 2 and "2 tests, 0 passed, 2 failed, 0 skipped" in tests
    assert tests.count("[PASS]") == 7 and "7 tests, 7 passed, 0 failed, 0 skipped" in tests
    clients = json.loads((HERE / "clients.json").read_bytes())
    assert set(clients) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                            "node-6.34.0", "node-7.47.0"}
    for sdk, row in clients.items():
        assert row["version"] == sdk.split("-")[1] and row["frames"] == frames
        assert (row["file"], row["start"], row["end"]) == (
            ref["file_citation"]["file_id"], ref["start_index"], ref["end_index"])
        assert row["annotation_deltas"] == row["completed_tool_steps"] == 1
        assert row["search"] == search["id"]
        assert row["tool_callbacks"] == ["created"] + ["done"] * (3 if sdk.startswith("python") else 1)
        if sdk.startswith("node"):
            assert row["snapshot_has_delta_index"] == (sdk == "node-6.34.0")
    print(f"Verified one tool start, one tool completion and one file citation across {frames} native events and six SDKs.")


if __name__ == "__main__":
    main()
