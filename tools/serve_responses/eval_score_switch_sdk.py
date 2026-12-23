"""Read the same Evals runs before and after the service guardian changes payload."""
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import re
import socket
import sys
from urllib.parse import urlsplit

import openai


def run(config):
    assert openai.__version__ == config["version"]
    url = urlsplit(config["base"])
    assert (url.scheme, url.hostname, url.path) == ("http", "127.0.0.1", "/v1")
    assert Path("/proc/self/ns/net").stat().st_ino != config["parent_netns"]
    assert socket.if_nameindex() == [(1, "lo")]
    previous = config["previous"]
    evaluation = previous["evaluation"]
    requests = []

    def observe(response):
        identity = response.headers.get("x-request-id", "")
        assert re.fullmatch(r"req-[0-9a-f]{32}", identity)
        requests.append(dict(id=identity, method=response.request.method,
                             path=response.request.url.path, status=response.status_code))

    def wire(raw):
        # Exercise the installed typed decoder before comparing the HTTP body.
        assert raw.parse() is not None
        return raw.http_response.json()

    with ExitStack() as clients:
        def client(key):
            transport = openai.DefaultHttpxClient(
                trust_env=False, event_hooks={"response": [observe]})
            return clients.enter_context(openai.OpenAI(
                base_url=config["base"], api_key=key, max_retries=0,
                timeout=50, http_client=transport))

        owner, peer = client(config["owner"]), client(config["peer"])
        definition = wire(owner.evals.with_raw_response.retrieve(evaluation))
        assert "range" not in definition["testing_criteria"][0]
        assert definition["testing_criteria"][1]["range"] == [-1.5, 2.5]
        for saved in (previous["shared"], previous["created"]):
            args = dict(eval_id=evaluation)
            run = wire(owner.evals.runs.with_raw_response.retrieve(saved["id"], **args))
            page = wire(owner.evals.runs.output_items.with_raw_response.list(
                saved["id"], limit=10, **args))
            assert (run["status"], run["result_counts"], run["per_model_usage"]) == (
                "completed", saved["counts"], saved["usage"])
            assert not page["has_more"]
            assert sorted(page["data"], key=lambda r: r["datasource_item"]["index"]) == saved["rows"]
        try:
            peer.evals.runs.retrieve(previous["shared"]["id"], eval_id=evaluation)
        except openai.NotFoundError:
            pass
        else:
            raise AssertionError("foreign customer could read the saved evaluation")

        invalid = copy.deepcopy(definition["testing_criteria"])
        invalid[1]["range"] = [2, -1]
        try:
            admitted = owner.evals.create(name="Probe inverted scale",
                data_source_config={"type": "custom", "item_schema": {"type": "object"}},
                testing_criteria=invalid)
        except openai.BadRequestError as error:
            assert error.param == "testing_criteria[1].range"
            invalid_status = 400
        else:
            invalid_status = requests[-1]["status"]
            owner.evals.delete(admitted.id)
        assert invalid_status == config["invalid_status"]
        historical_status = None
        if legacy_id := config.get("legacy_id"):
            historical = wire(owner.evals.with_raw_response.retrieve(legacy_id))
            assert historical["testing_criteria"][1]["range"] == [2, -1]
            source = {"type": "jsonl", "source": {"type": "file_content", "content": [
                {"item": {"revision": str(config["source_revision"]), "index": 0},
                 "sample": {"output_text": str(config["source_revision"])}}]}}
            try:
                peer.evals.runs.create(legacy_id, data_source=source)
            except openai.NotFoundError:
                pass
            else:
                raise AssertionError("foreign customer could submit a run")
            try:
                owner.evals.runs.create(legacy_id, data_source=source)
            except openai.BadRequestError as error:
                assert error.param == "testing_criteria[1].range"
                historical_status = error.status_code
            else:
                raise AssertionError("invalid historical definition produced a new run")
            page = wire(owner.evals.runs.with_raw_response.list(legacy_id))
            assert page["data"] == [] and not page["has_more"]
        answer = None
        if config["phase"] == "fallback":
            current, prior = config["source_revision"], config["prior_revision"]
            result = peer.chat.completions.create(
                model=config["model"], temperature=0, max_tokens=32,
                extra_body={"reasoning_effort": "none"},
                messages=[{"role": "user", "content":
                    f"The project release record gives current revision {current} "
                    f"and previous revision {prior}. Return only the current revision number."}])
            answer = result.choices[0].message.content.strip()
            assert answer == str(current)
    assert len({r["id"] for r in requests}) == len(requests)
    result = dict(sdk=openai.__version__, evaluation=evaluation,
                  runs=[previous["shared"]["id"], previous["created"]["id"]],
                  rows=[r["id"] for r in previous["shared"]["rows"] + previous["created"]["rows"]],
                  new_invalid_http=invalid_status, foreign_read=404, release_answer=answer, requests=requests)
    if historical_status is not None:
        result["historical_invalid_run_http"] = historical_status
    return result


if __name__ == "__main__":
    json.dump(run(json.load(sys.stdin)), sys.stdout)
