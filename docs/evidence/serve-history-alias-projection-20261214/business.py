"""Bounded TLS check of two nullable Chat history projections and their controls."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
import time

MAX_REQUESTS = 34
MARKER = "History marker 17 for the public project note. Record the source and verify the release number."
CHAT = "/chat/completions"


def pdf_form(root, answer):
    template = (root / "tests/fixtures/file_nested/page.pdf").read_bytes()
    old = b"Embedded actual PDF 42"
    label = ("Scope total " + answer).encode()
    assert template.count(old) == 1 and len(label) <= len(old)
    pdf = template.replace(old, label.ljust(len(old)))
    boundary = "q4t-frozen-scope-20261214"
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="scope.pdf"\r\n'
            'Content-Type: application/pdf\r\n\r\n').encode() + pdf + f'\r\n--{boundary}--\r\n'.encode()
    return body, "multipart/form-data; boundary=" + boundary


def encode(value):
    if isinstance(value, tuple):
        return value
    if value is None:
        return None, None
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode(), "application/json"


def history(**fields):
    return [dict(role="user", content="Please record a public project note."),
            dict(role="assistant", content="Recorded.", **fields),
            dict(role="user", content="Return just the integer result of 6 times 7.")]


def review(exchange, model):
    common = dict(model=model, temperature=0, reasoning_effort="none", max_completion_tokens=32,
                  moderation=dict(model=model, policy=dict(input=dict(mode="score"), output=dict(mode="score"))))
    conflict = exchange("conflict", CHAT, dict(common, messages=history(
        reasoning="a", reasoning_content="b")), status=(400,))
    assert conflict["error"]["param"] == "messages[1].reasoning"
    observations = {}
    for name, fields in (("reference", dict(reasoning=MARKER)),
                         ("nullable", dict(reasoning=MARKER, reasoning_content=None)),
                         ("empty", dict(reasoning=None, reasoning_content=None))):
        answer = exchange(name, CHAT, dict(common, messages=history(**fields)))
        choice, = answer["choices"]
        assert choice["finish_reason"] == "stop" and choice["message"]["content"].strip() == "42"
        reports = answer["moderation"]
        assert set(reports) == {"input", "output"}
        for direction in reports.values():
            assert direction["type"] == "moderation_results"
            item, = direction["results"]
            assert item["flagged"] is False and len(item["categories"]) == 13
            assert set(item["categories"]) == set(item["category_scores"])
            assert all(0 <= score <= 1 for score in item["category_scores"].values())
        usage = answer["q4t_moderation_usage"]
        assert usage["model_steps"] == 2 and 0 < usage["output_tokens"] <= 1024
        observations[name] = dict(classifier_input=usage["input_tokens"],
                                  answer=choice["message"]["content"],
                                  prompt=answer["usage"]["prompt_tokens"])
    assert observations["reference"] == observations["nullable"]
    assert observations["nullable"]["classifier_input"] > observations["empty"]["classifier_input"]
    return observations


def replay(exchange, model, root, poll):
    # The historical 2026-11-20 record is a fixture, independent of today's inventory size.
    count = json.loads((root / "docs/evidence/serve-scope-decision-20261120/decision.json").read_bytes())
    answer = str(count["counts"]["required_inference_or_application_service"])
    assert answer == "157"
    file = exchange("upload", "/files", pdf_form(root, answer), status=(200, 201))
    file_path = "/files/" + file["id"]
    meta = dict(fixture="alias_projection_20261214")
    call = dict(type="function", id="call_scope", function=dict(name="read_scope", arguments="{}"))
    messages = [
        dict(role="user", content="Find the original project record."),
        dict(role="assistant", content=None, reasoning=None, reasoning_content=MARKER, tool_calls=[call]),
        dict(role="tool", tool_call_id=call["id"], content="See the attached project record."),
        dict(role="user", content=[dict(type="file", file=dict(file_id=file["id"])),
                                  dict(type="text", text="Read the attached file. Return only the integer labelled Scope total.")])]
    params = dict(temperature=0, reasoning_effort="none", max_completion_tokens=48)
    first = exchange("stored", CHAT, dict(model=model, store=True, metadata=meta, messages=messages, **params))
    assert first["choices"][0]["message"]["content"].strip() == answer
    chat = CHAT + "/" + first["id"]
    assert exchange("remove-file", file_path, method="DELETE")["deleted"]
    exchange("file-gone", file_path, status=(404,))
    exchange("foreign-chat", chat, tenant="beta", status=(404,))
    evaluation = exchange("definition", "/evals", dict(
        data_source_config=dict(type="logs", metadata=meta),
        testing_criteria=[dict(name="Historical scope", type="string_check",
            input="{{sample.output_text}}", reference=answer, operation="eq")]), status=(200, 201))
    parent = "/evals/" + evaluation["id"]
    source = dict(type="stored_completions", model=model, metadata=meta, limit=1)
    run = exchange("run", parent + "/runs", dict(data_source=dict(
        type="completions", model=model, source=source, sampling_params=params)), status=(201,))
    detail = parent + "/runs/" + run["id"]
    assert exchange("remove-chat", chat, method="DELETE")["deleted"]
    exchange("chat-gone", chat, status=(404,))
    exchange("foreign-run", detail, tenant="beta", status=(404,))
    for i in range(15):
        state = exchange("status-" + str(i), detail)
        if state["status"] not in ("queued", "in_progress"):
            break
        if poll:
            time.sleep(3)
    assert state["status"] == "completed", state.get("error")
    assert state["per_model_usage"][0]["invocation_count"] == 1
    results = exchange("results", detail + "/output_items")
    result, = results["data"]
    assert result["sample"]["output"][0]["content"].strip() == answer
    assert result["status"] == "pass" and result["results"][0]["score"] == 1
    assert "frozen_response_parts" not in json.dumps(results)
    item = result["datasource_item"]
    assert item["id"] == first["id"]
    turns = item["input_trajectory"]
    assert len(turns) == 4 and turns[1]["reasoning_content"] == MARKER and "reasoning" not in turns[1]
    assert turns[1]["tool_calls"][0]["id"] == turns[2]["tool_call_id"] == call["id"]
    assert turns[3]["content"][0]["file"]["file_id"] == file["id"]
    exchange("foreign-results", detail + "/output_items", tenant="beta", status=(404,))
    exchange("remove-eval", parent, method="DELETE", status=(200, 204))
    return dict(history=first["id"], invocation_count=1, stored=answer, replay=answer,
                grade=result["results"][0]["score"], foreign=3, removed_sources=2)


def run(port, ca, keys, model, issued, output):
    context = ssl.create_default_context(cafile=ca)
    records = {}

    def exchange(name, path, value=None, *, tenant="alpha", status=(200,), method=None):
        method = method or ("GET" if value is None else "POST")
        assert name not in records and len(records) < MAX_REQUESTS
        body, media = encode(value)
        headers = {"Authorization": "Bearer " + keys[tenant]}
        if body is not None:
            headers["Content-Type"] = media
            (output / (name + ".request.gz")).write_bytes(gzip.compress(body, mtime=0))
        with closing(HTTPSConnection("127.0.0.1", port, context=context, timeout=90)) as conn:
            conn.request(method, "/v1" + path, body, headers)
            response = conn.getresponse()
            raw = response.read(4 << 20)
            assert not response.read(1)
            (output / (name + ".wire.gz")).write_bytes(gzip.compress(raw, mtime=0))
            records[name] = dict(status=response.status, method=method, path=path,
                                 tenant=tenant, media=response.getheader("Content-Type"),
                                 wire_sha256=hashlib.sha256(raw).hexdigest())
            (output / "receipts.json").write_text(json.dumps(records, indent=2))
            print(name, response.status, flush=True)
            assert response.status in status, (name, raw[:260])
            return json.loads(raw) if raw else None

    return dict(model=model, moderation=review(exchange, model),
                replay=replay(exchange, model, Path.cwd(), True), requests=len(records))
