"""Verify both SDK continuations against their own stopped acceptance store."""

import hashlib
import json
import re

from tools.serve_service.package import require


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stored(objects, owner, kind, identifier):
    require(isinstance(identifier, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", identifier),
            "invalid acceptance object id")
    raw = (objects / f"{owner}.{kind}.{identifier}.json").read_bytes()
    envelope = json.loads(raw)
    prefix = b'{"record":'
    suffix = b',"sha256":"' + envelope["sha256"].encode("ascii") + b'"}'
    require(raw.startswith(prefix) and raw.endswith(suffix) and
            digest(raw[len(prefix):-len(suffix)]) == envelope["sha256"],
            "acceptance record checksum differs")
    record = envelope["record"]
    require((record["owner"], record["kind"], record["id"]) == (owner, kind, identifier),
            "response record belongs to a different object")
    return record["data"]


def only(items, kind):
    rows = [item for item in items if item["type"] == kind]
    require(len(rows) == 1, f"expected one {kind}, found {len(rows)}")
    return rows[0]


def check_program(data, callback, selection, citation):
    history = data["history"]
    output = data["response"]["output"]
    parent = only(history, "program")
    parent_id = parent["call_id"]
    caller = {"type": "program", "caller_id": parent_id}
    function = only(history, "function_call")
    result = only(history, "function_call_output")
    first = "call_p_" + digest(f"{parent_id}:0".encode())[:56]
    require(function["caller"] == result["caller"] == caller and
            function["name"] == "select_project_record" and
            function["call_id"] == result["call_id"] == callback == first and
            json.loads(function["arguments"]) == {}, "different client call or parent program")
    returned = json.loads(result["output"])
    require(returned == selection, "client-selected record differs")
    # The VM observes object insertion order. Bind the next invocation to that
    # exact first result just as Responses does when reopening the program.
    entry = json.dumps({"index": 0, "value": returned}, ensure_ascii=False, separators=(",", ":"))
    second = "mcp_p_" + digest(f"{parent_id}:1:{digest(entry.encode())}".encode())[:56]
    remote = only(output, "mcp_call")
    terminal = only(output, "program_output")
    require(remote["id"] == second and remote["name"] == "read_project_record" and
            remote["server_label"] == "project" and remote["status"] == "completed" and
            json.loads(remote["arguments"]) == selection and
            json.loads(remote["output"])["structuredContent"]["source"]["citation"] == citation,
            "MCP call or document is not bound to the selected record")
    require(terminal["call_id"] == parent_id and terminal["status"] == "completed" and
            terminal["result"] == citation and output.index(remote) < output.index(terminal),
            "program ended without its registered MCP result")
    return dict(response=data["response"]["id"], program=parent_id, function=first,
                mcp=second, terminal=terminal["id"])


def application_programs(objects, sdk, selection, scope):
    owner = digest(scope.encode())
    session = stored(objects, owner, "agent_session", sdk["agent_session"])
    thread = stored(objects, owner, "chatkit_thread", sdk["thread"])
    links = session["turns"]
    require(len(links) == 2 and all(link["id"] == sdk["agent_turn_id"] for link in links),
            "unexpected Agent turn sequence")
    agent = stored(objects, owner, "response", links[-1]["response_id"])
    browser = stored(objects, owner, "response", thread["last_response"])
    require(agent["agent_session_id"] == sdk["agent_session"] and
            browser["chatkit_thread_id"] == sdk["thread"] and
            browser["chatkit_mcp_session_id"] == sdk["issued_session"] and
            agent["response"]["previous_response_id"] == links[0]["response_id"],
            "application response or browser grant differs")
    answer = {}
    for app, data in (("agent", agent), ("browser", browser)):
        answer[app] = check_program(data, sdk[app + "_callback"], selection, sdk["citation"])
    require(answer["agent"]["mcp"] == sdk["agent_mcp"] and
            all(answer["agent"][field] != answer["browser"][field] for field in answer["agent"]),
            "Agent SDK result or independent browser continuation differs")
    return answer
