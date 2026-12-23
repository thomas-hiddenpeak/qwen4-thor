"""Bind signed browser clock results to private Response and child transcripts."""

import json
import re

from tools.serve_responses.agent_program_receipt import digest, stored
from tools.serve_service.package import require


MINUTE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z")
CONCRETE_TIME = re.compile(r"\b\d{4}[-/]\d{1,2}|\b\d{1,2}:\d{2}|\b\d{10,}\b")
REMINDER = "Current UTC time: "


def assistant_text(item):
    require(item["role"] == "assistant" and item["status"] == "completed" and
            item["content"] and all(part["type"] == "output_text" for part in item["content"]),
            "incomplete or nontext assistant message")
    return "".join(part["text"] for part in item["content"]).strip()


def verify_child(data, answer):
    output = data["response"]["output"]
    root_items = [item for item in output
                  if item.get("agent", {}).get("agent_name", "root") == "root"]
    actions = [item for item in root_items if item["type"] == "multi_agent_call"]
    outcomes = [item for item in root_items if item["type"] == "multi_agent_call_output"]
    spawn = [item for item in actions if item["action"] == "spawn_agent"]
    require(len(spawn) == 1, "expected one delegated clock reader")
    args = json.loads(spawn[0]["arguments"])
    require(args["name"] == "reader" and isinstance(args["task"], str) and
            "utc" in args["task"].lower() and not CONCRETE_TIME.search(args["task"]),
            "parent supplied a concrete time or delegated another task")
    waits = {item["call_id"] for item in actions if item["action"] == "wait_agent"
             and json.loads(item["arguments"]).get("target") == "root/reader"}
    queued, completed = False, False
    for item in outcomes:
        returned = json.loads(item["output"][0]["text"])
        if returned.get("agent_name") != "root/reader":
            continue
        if item["action"] == "spawn_agent" and item["call_id"] == spawn[0]["call_id"]:
            queued |= returned.get("status") == "queued"
        if item["action"] == "wait_agent" and item["call_id"] in waits:
            completed |= (returned.get("status") == "completed" and
                          str(returned.get("output", "")).strip() == answer)
    children = [item for item in output if item["type"] == "message" and
                item.get("agent", {}).get("agent_name") == "root/reader"]
    require(queued and completed and len(children) == 1 and
            assistant_text(children[0]) == answer, "child, wait result and parent differ")
    tree = data["agent_tree"]
    require(len(tree) == 1 and tree[0]["name"] == "root/reader" and
            tree[0]["parent"] == "root" and tree[0]["status"] == "completed",
            "stored child identity differs")
    history = tree[0]["messages"]
    require([msg["role"] for msg in history] == ["user", "assistant"] and
            history[0]["content"] == args["task"] and
            history[1]["content"].strip() == answer and REMINDER not in json.dumps(history),
            "stored transcript contains a different task, answer or private reminder")
    return {"child_item": children[0]["id"], "task": args["task"],
            "spawn": spawn[0]["call_id"], "waits": sorted(waits)}


def verify(objects, sdk):
    return verify_selected(objects, sdk, ("direct", "child", "disabled"))


def verify_selected(objects, sdk, labels):
    """Validate each named turn against its own issued sessions and native events."""
    require(labels and len(set(labels)) == len(labels) and
            set(labels) <= {"direct", "ordinary", "child", "disabled"},
            "invalid clock turn selection")
    owner = digest(b"client:alpha")
    old_id, new_id = sdk["original_session"], sdk["fresh_session"]
    require(old_id != new_id, "workflow grants must differ")
    sessions = [stored(objects, owner, "chatkit_session", identifier)
                for identifier in (old_id, new_id)]
    require(all(s["session"]["workflow"]["id"] == sdk["workflow"] for s in sessions) and
            sessions[0]["workflow_revision"] < sessions[1]["workflow_revision"],
            "sessions did not snapshot two revisions of the same workflow")
    require(len({sdk[label]["thread"] for label in labels}) == len(labels),
            "clock control reused a thread")
    result = {}
    for label in labels:
        turn = sdk[label]
        thread = stored(objects, owner, "chatkit_thread", turn["thread"])
        enabled = label != "disabled"
        require(thread["created_by"] == (old_id if enabled else new_id) and
                thread["workflow"] == sdk["workflow"], "thread belongs to another signed grant")
        rid = thread["last_response"]
        data = stored(objects, owner, "response", rid)
        response = data["response"]
        answer = turn["answer"]
        require(response["id"] == rid and response["status"] == "completed" and
                data["chatkit_thread_id"] == turn["thread"] and
                data.get("chatkit_time_awareness", False) is enabled and
                bool((data["request"].get("multi_agent") or {}).get("enabled")) == enabled,
                "stored Response is bound to a different setting or thread")
        if enabled:
            require(MINUTE.fullmatch(answer) and turn["earliest"] <= answer <= turn["latest"],
                    "model answer is outside the observed UTC interval")
        else:
            require(answer == "NO_CLOCK", "new grant exposed a clock")
        output = response["output"]
        root = [item for item in output if item["type"] == "message" and
                item.get("agent", {}).get("agent_name", "root") == "root"]
        require(len(root) == 1 and root[0]["id"] == turn["answer_id"] and
                assistant_text(root[0]) == answer, "SDK and native root message differ")
        visible = [item["id"] for item in thread["items"] if item["type"] == "chatkit.assistant_message"]
        require(visible == [root[0]["id"]] and REMINDER not in json.dumps(thread["items"]),
                "unexpected public answer or private reminder")
        events = data["events"]
        require(data["events_retained"] and events[-1]["type"] == "response.completed" and
                events[-1]["response"]["id"] == rid and any(
                    event["type"] == "response.output_text.done" and
                    event.get("item_id") == root[0]["id"] and event.get("text", "").strip() == answer
                    for event in events), "missing native root stream or terminal")
        child = None
        if label == "child":
            child = verify_child(data, answer)
            require(child["child_item"] not in visible, "private child appeared in browser history")
        else:
            require(not data.get("agent_tree") and
                    not any(item["type"].startswith("multi_agent_") for item in output),
                    "direct request unexpectedly delegated")
        result[label] = {"response": rid, "thread": turn["thread"], "item": root[0]["id"],
                         "minute_or_control": answer, "earliest": turn["earliest"],
                         "latest": turn["latest"], "child": child}
    return result
