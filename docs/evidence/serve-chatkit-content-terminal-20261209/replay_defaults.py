"""Compare the original default Responses messages with the browser and ChatKit."""
import argparse
import asyncio
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(test, reason):
    if not test:
        raise ValueError(reason)


def checked_members(directory, receipt):
    spec = receipt["archive"]
    data = (directory / spec["file"]).read_bytes()
    require(sha(data) == spec["sha256"], "Browser archive digest differs")
    result = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        require(tar.getnames() == sorted(spec["members"]), "Unexpected archive members")
        for entry in tar:
            require(entry.isfile(), "Capture must be a regular file")
            raw = tar.extractfile(entry).read()
            require(sha(raw) == spec["members"][entry.name], entry.name + " differs")
            result[entry.name] = raw
    return result


async def compare(directory, chatkit):
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(chatkit.resolve(strict=True))]
    import chatkit.agents
    from chatkit.types import ThreadStreamEvent
    from openai.types.responses import ResponseStreamEvent
    from pydantic import TypeAdapter
    from replay import project
    from replay_http import browser_message

    receipt = json.loads((directory / "default-attempt.json").read_bytes())
    require(sha(Path(chatkit.agents.__file__).read_bytes()) == receipt["reference"]["converter_sha256"],
            "ChatKit converter differs from the recorded revision")
    require(receipt["result"] == "incomplete" and receipt["lease_status"] == "COMMAND_FAILED",
            "The original attempt is a failed business check")
    files = checked_members(directory, receipt)
    responses = TypeAdapter(ResponseStreamEvent)
    browser = TypeAdapter(ThreadStreamEvent)
    inputs = set()
    for label, observed in receipt["roles"].items():
        message = json.loads(files[label + "/message-events.json"])
        raw = files[label + "/browser-stream.wire"]
        require(sha(raw) == observed["browser_sha256"], "Different original browser stream")
        frames = []
        for line in raw.splitlines():
            if line.startswith(b"data: "):
                browser.validate_json(line[6:], strict=True)
                frames.append(json.loads(line[6:]))
        item = observed["item"]
        actual = browser_message(frames, item)
        upstream = await project(message, responses)
        require(len(upstream) == observed["official_browser_frames"] and
                len(actual) == observed["native_browser_frames"], "Message frame count differs")
        require(actual[-1] == upstream[-1] and actual[-1]["type"] == "thread.item.done",
                "Final assistant message differs")
        answer = actual[-1]["content"][0]["text"]
        require(sha(answer.encode()) == observed["answer_sha256"], "Final text differs")
        inputs.add(observed["stored_request_sha256"])
        if observed["part"] == "output_text":
            require(actual == upstream and answer.strip() == str(receipt["revision"]),
                    "Expected ordered text frames and the registered revision")
        else:
            require(observed["part"] == "refusal" and not observed["answer_contained_revision"],
                    "Unexpected stored refusal outcome")
            delta_kind = "assistant_message.content_part.text_delta"
            end_kind = "assistant_message.content_part.done"
            extra = [frame["update"] for frame in actual
                     if frame.get("update", {}).get("type") in (delta_kind, end_kind)]
            expected_deltas = [e["delta"] for e in message if e["type"] == "response.refusal.delta"]
            end, = [e for e in message if e["type"] == "response.refusal.done"]
            require([e["delta"] for e in extra[:-1]] == expected_deltas and
                    "".join(expected_deltas) == end["refusal"] == answer,
                    "Browser changed an incremental refusal")
            require(extra[-1]["type"] == end_kind and extra[-1]["content"] == actual[-1]["content"][0],
                    "Browser changed the refusal at part completion")
            shared = [frame for frame in actual
                      if frame.get("update", {}).get("type") not in (delta_kind, end_kind)]
            require(shared == upstream, "Ordered reference events differ for the refusal")
        print(f"{label}: {len(actual)} browser frames, {len(upstream)} reference frames, same final text")
    require(set(receipt["roles"]) == {"primary-light", "fallback-primary"} and len(inputs) == 1,
            "Original runs lack paired request identities")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chatkit_source", type=Path)
    parser.add_argument("--directory", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    asyncio.run(compare(args.directory, args.chatkit_source))
