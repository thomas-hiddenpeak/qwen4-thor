"""Replay Evals responses with one installed Python SDK and the selected service's reader."""
from contextlib import ExitStack
import gzip
import importlib
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl

import openai


def read(client, row, readers, definition, source):
    parts = row["path"].split("/")
    assert parts[1:3] == ["v1", "evals"]
    if row["method"] == "POST":
        if len(parts) == 3:
            client.evals.create(name="label admission at managed switch",
                                data_source_config={"type": "logs"},
                                testing_criteria=definition["testing_criteria"])
        else:
            assert parts[4:] == ["runs"]
            client.evals.runs.create(parts[3], data_source=source)
        raise AssertionError("SDK accepted a recorded HTTP error")
    assert row["method"] == "GET"
    if len(parts) == 4:
        response = client.evals.with_raw_response.retrieve(parts[3])
        return response.parse(to=readers.EvalDefinition)
    if len(parts) == 6:
        response = client.evals.runs.with_raw_response.retrieve(parts[5], eval_id=parts[3])
        return response.parse(to=readers.EvalRun)
    assert parts[6:] == ["output_items"]
    items = client.evals.runs.output_items.with_raw_response
    response = items.list(parts[5], eval_id=parts[3], order="asc", limit=10)
    return response.parse(to=readers.EvalPage[readers.EvalOutputItem])


def main():
    client_dir, wire, phase, sdk = sys.argv[1:]
    sys.path.insert(0, client_dir)
    from tools.serve_responses import eval_client as readers

    assert Path(readers.__file__).resolve().is_relative_to(Path(client_dir).resolve())
    assert sdk == "python-" + openai.__version__
    transport_module = openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0]
    http = importlib.import_module(transport_module)
    capture = json.loads(gzip.decompress(Path(wire).read_bytes()))[phase]
    selected = [row for row in capture["requests"] if row["path"].startswith("/v1/evals")]
    assert len(selected) == 8
    steps = iter(selected)

    def reply(request):
        row = next(steps)
        assert (request.method, request.url.path) == (row["method"], row["path"])
        assert sorted(request.url.params.multi_items()) == sorted(parse_qsl(row["query"]))
        assert request.headers["authorization"] == "Bearer " + row["tenant"]
        return http.Response(row["status"], json=row["reply"],
                             headers={"x-request-id": row["id"]})

    observed = {"typed": 0, "bad_request": 0, "not_found": 0}
    with ExitStack() as stack:
        users = {tenant: stack.enter_context(openai.OpenAI(
            api_key=tenant, base_url="http://capture.invalid/v1", max_retries=0,
            _strict_response_validation=True,
            http_client=openai.DefaultHttpxClient(transport=http.MockTransport(reply),
                                                  trust_env=False)))
                 for tenant in ("owner", "peer")}
        definition = selected[0]["reply"]
        source = selected[1]["reply"]["data_source"]
        for row in selected:
            try:
                result = read(users[row["tenant"]], row, readers, definition, source)
                assert row["status"] == 200 and result.to_dict() == row["reply"]
                observed["typed"] += 1
            except openai.APIStatusError as error:
                classes = {400: openai.BadRequestError, 404: openai.NotFoundError}
                assert isinstance(error, classes[row["status"]])
                expected = row["reply"]["error"]
                assert (error.status_code, error.code, error.param) == (
                    row["status"], expected["code"], expected["param"])
                assert error.response.headers["x-request-id"] == row["id"]
                observed["bad_request" if row["status"] == 400 else "not_found"] += 1
    assert next(steps, None) is None
    print(json.dumps(dict(sdk=sdk, role=phase, rows=capture["rows"], **observed)))


if __name__ == "__main__":
    main()
