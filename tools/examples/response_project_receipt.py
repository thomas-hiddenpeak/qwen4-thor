"""Recover a two-turn release lookup from a private, per-operation directory.

The application owns the directory, scope (endpoint and tenant), and approved
record. Send each creation once. After an interruption use only the lookup
client with the saved body and key. Never dispatch unverified stream deltas.
"""
import hashlib
import json
import os
import re
import secrets

from tools.examples import chat_client
from tools.examples.project_records import ProjectRecords
from tools.project_tasks import store
from tools.serve_responses.stream_client import response_client_calls


class UnresolvedRead(RuntimeError):
    """A previous process claimed the read but left no usable result."""


def _save(path, value):
    store.write_new(path, store.encode(dict(value=value, sha256=store.digest(value))))


def _load(path):
    if store.private(path).st_size > 65536:
        raise ValueError("oversized lookup receipt")
    data = path.read_bytes()
    value = json.loads(data)["value"]
    if data != store.encode(dict(value=value, sha256=store.digest(value))):
        raise ValueError("invalid lookup receipt")
    return value


def _scope(scope):
    if not isinstance(scope, str) or not 1 <= len(scope) <= 1024:
        raise ValueError("expected a trusted endpoint and tenant scope")
    return store.digest(scope)


def _release_tool(model, record, sha256):
    if (not isinstance(model, str) or not 1 <= len(model) <= 256
            or not isinstance(record, str)
            or not re.fullmatch(r"docs/evidence/[A-Za-z0-9_-]+/issued\.json", record)
            or not isinstance(sha256, str) or not re.fullmatch("[0-9a-f]{64}", sha256)):
        raise ValueError("expected a model and a pinned public issuance record")
    return dict(name="read_release_record", strict=True,
                description="Read the device publication revision.",
                parameters=dict(type="object", properties={}, required=[],
                                additionalProperties=False))


def prepare(directory, *, scope, model, record, sha256):
    """Persist both keys and the first body before starting a new operation."""
    tool = dict(type="function", **_release_tool(model, record, sha256))
    job = secrets.token_hex(16)
    body = dict(model=model, temperature=0, reasoning=dict(effort="none"),
                max_output_tokens=128, store=True, background=True, stream=False,
                metadata=dict(job=job, turn="call"), tools=[tool],
                parallel_tool_calls=False,
                tool_choice=dict(type="function", name=tool["name"]),
                instructions="Call read_release_record with {} to obtain the real revision.",
                input="Please look up the actual device publication revision now.")
    intent = dict(version=1, scope=_scope(scope), record=record, sha256=sha256,
                  call=dict(key=job + "-call", body=body), answer_key=job + "-answer")
    root = store.local(directory)
    root.mkdir(mode=0o700)
    store.private(root, True)
    store.sync(root.parent)
    _save(root / "intent", intent)
    return intent["call"]


def _intent(directory, scope):
    root = store.local(directory)
    store.private(root, True)
    intent = _load(root / "intent")
    if intent["version"] != 1 or intent["scope"] != _scope(scope):
        raise ValueError("wrong lookup version or scope")
    return root, intent


def original(directory, *, scope):
    """Return the original creation for receipt lookup, never automatic resend."""
    return _intent(directory, scope)[1]["call"]


def _binding(intent, resource):
    body = intent["call"]["body"]
    if (resource.get("store") is not True or resource.get("background") is not True
            or resource.get("metadata") != body["metadata"]
            or not re.fullmatch(r"resp_[A-Za-z0-9_-]{1,123}", resource.get("id", ""))):
        raise ValueError("unrelated stored operation")
    calls = response_client_calls(resource, request=body)
    if len(calls) != 1:
        raise ValueError("expected one completed release lookup")
    call = calls[0]
    if (call["type"] != "function_call" or call["name"] != "read_release_record"
            or not isinstance(call["arguments"], str)
            or json.loads(call["arguments"]) != {}
            or not isinstance(call["call_id"], str) or not call["call_id"]):
        raise ValueError("unexpected release tool or arguments")
    return dict(intent=store.digest(intent), response_id=resource["id"],
                call_id=call["call_id"], arguments=store.digest(call["arguments"]))


def _read_revision(intent):
    # This example accepts the published three-line header only. Refuse a
    # changed file or layout instead of supplying a guessed revision.
    source = ProjectRecords(store.ROOT).read(dict(
        path=intent["record"], start_line=4, line_count=3))["source"]
    match = re.fullmatch(r'4:\s*"publication": \{\n5:\s*"status": "PASS",'
                         r'\n6:\s*"publication_revision": ([1-9][0-9]*),',
                         source["text"])
    if source["truncated"] or source["sha256"] != intent["sha256"] or not match:
        raise ValueError("issuance record changed or malformed")
    return dict(publication_revision=int(match[1]), citation=source["citation"],
                sha256=source["sha256"])


def answer_request(directory, *, scope, resource):
    """Accept a recovered completed JSON resource, then read at most once.

    Returns (saved creation, source proof, executed_now). Only the process
    reporting executed_now may initiate the second creation. All other callers
    must look up its receipt, even if a network send cannot be confirmed.
    """
    root, intent = _intent(directory, scope)
    binding = _binding(intent, resource)
    claim, result = root / "claim", root / "result"
    with store.lock(root / "intent"):
        if os.path.lexists(claim):
            if _load(claim) != binding:
                raise ValueError("different call already claimed this operation")
            if not os.path.lexists(result):
                raise UnresolvedRead("inspect the interrupted read before continuing")
            saved = _load(result)
            if saved["binding"] != binding:
                raise ValueError("unrelated release lookup result")
            return saved["answer"], saved["source"], False
        if os.path.lexists(result):
            raise UnresolvedRead("result without a claim")
        _save(claim, binding)
        source = _read_revision(intent)
        revision = json.dumps(dict(publication_revision=source["publication_revision"]))
        first = intent["call"]["body"]
        followup = dict(first, stream=True, stream_options=dict(include_obfuscation=False),
                        previous_response_id=binding["response_id"], tool_choice="none",
                        metadata=dict(first["metadata"], turn="answer"),
                        instructions="Respond with only the numeric publication_revision "
                                     "from the returned tool result.",
                        input=[dict(type="function_call_output", call_id=binding["call_id"],
                                    output=revision)])
        answer = dict(body=followup, key=intent["answer_key"])
        _save(result, dict(binding=binding, answer=answer, source=source))
        return answer, source, True


class _ChatEvents:
    """Pin the first response that delivered complete SSE events to this job."""

    def __init__(self, root, intent):
        self.path = root / "received"
        self.head = bytes.fromhex(store.digest(intent))
        self.digest = self.head
        self.size = len(self.head)
        self.pending = bytearray()

    def create(self):
        store.write_new(self.path, self.head)

    def read(self):
        if not os.path.lexists(self.path):
            raise UnresolvedRead("missing Chat event record")
        before = store.private(self.path)
        if before.st_size > store.MAX_WIRE_BYTES:
            raise UnresolvedRead("oversized Chat event record")
        raw = self.path.read_bytes()
        if not raw.startswith(self.head):
            raise UnresolvedRead("unrelated Chat event record")
        offset, digest = len(self.head), self.head
        received = bytearray()
        while offset < len(raw):
            size = int.from_bytes(raw[offset:offset + 4], "big")
            check = raw[offset + 4:offset + 36]
            frame = raw[offset + 36:offset + 36 + size]
            if not size or len(frame) != size or hashlib.sha256(digest + frame).digest() != check:
                raise UnresolvedRead("damaged Chat event record")
            received.extend(frame)
            offset, digest = offset + 36 + size, check
        return bytes(received) or None

    def __call__(self, line):
        # ChatClient calls the sink once per line, before dispatch. A heartbeat
        # carries no evidence. A cut inside a frame must not commit that frame.
        if self.size + len(self.pending) + len(line) + 36 > store.MAX_WIRE_BYTES:
            raise UnresolvedRead("Chat event budget exceeded")
        if line.removeprefix(b"\xef\xbb\xbf").startswith(b"data:"):
            self.pending.extend(line)
        if not self.pending or line not in (b"\n", b"\r", b"\r\n"):
            return
        frame = bytes(self.pending) + line
        digest = hashlib.sha256(self.digest + frame).digest()
        record = len(frame).to_bytes(4, "big") + digest + frame
        before = store.private(self.path)
        fd = os.open(self.path, os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW)
        try:
            current = os.fstat(fd)
            if (not os.path.samestat(before, current) or current.st_size != self.size or
                    os.write(fd, record) != len(record)):
                raise UnresolvedRead("incomplete Chat event write")
            os.fsync(fd)
        finally:
            os.close(fd)
        self.pending.clear()
        self.size += len(record)
        self.digest = digest


class ChatReleaseLookup:
    """Two stored Chat turns with explicit restart and one local read at most.

    The caller owns a private directory per operation. An interrupted POST
    only permits lookup. The process that commits the tool result is the
    only one allowed to initiate the answer POST.
    """

    def __init__(self, directory, api, *, tenant, model, record, sha256):
        self.root = store.local(directory)
        self.api = api
        self.tenant = _scope(tenant)
        self.source = dict(record=record, sha256=sha256)
        self.tool = _release_tool(model, record, sha256)
        self.model = model

    def _scope(self):
        # An API key rotation requires explicit reconciliation. Persist only
        # the digest, never the authorization value.
        return store.digest([str(self.root), self.api.base, self.tenant,
                             self.api.api_key, self.model, self.source])

    def _first(self):
        return dict(model=self.model, temperature=0, seed=42, max_tokens=128,
                    chat_template_kwargs=dict(enable_thinking=False), store=True, stream=True,
                    stream_options=dict(include_usage=True, include_obfuscation=False),
                    messages=[dict(role="system", content="Call read_release_record with {} "
                                   "to obtain the real revision."),
                              dict(role="user", content="Please look up the actual device "
                                   "publication revision now.")],
                    tools=[dict(type="function", function=self.tool)],
                    tool_choice=dict(type="function", function=dict(name=self.tool["name"])),
                    parallel_tool_calls=False)

    def start(self, *, capabilities):
        job = secrets.token_hex(16)
        intent = dict(version="chat-release-v2", scope=self._scope(), **self.source,
                      call=dict(body=self._first(), key=job + "-call"), answer_key=job + "-answer")
        chat_client._check_creation_receipt(intent["call"]["body"], intent["call"]["key"],
                                            capabilities, None)
        self.root.mkdir(mode=0o700)
        store.private(self.root, True)
        store.sync(self.root.parent)
        _ChatEvents(self.root, intent).create()
        _save(self.root / "intent", intent)
        return self._run(capabilities, start=True)

    def resume(self, *, capabilities):
        """Reconcile existing turns. Never recreate an unconfirmed request."""
        return self._run(capabilities, start=False)

    def _run(self, capabilities, *, start):
        root = store.local(self.root)
        store.private(root, True)
        with store.lock(root / "intent"):
            intent = _load(root / "intent")
            if (intent.get("version") not in ("chat-release-v1", "chat-release-v2")
                    or intent["scope"] != self._scope()
                    or intent["record"] != self.source["record"] or intent["sha256"] != self.source["sha256"]
                    or intent["call"]["body"] != self._first()):
                raise ValueError("unrelated Chat operation")
            claim, result, final = (root / name for name in ("claim", "result", "final"))
            if os.path.lexists(claim):
                binding = _load(claim)
                if binding["intent"] != store.digest(intent):
                    raise ValueError("unrelated Chat tool claim")
                if not os.path.lexists(result):
                    raise UnresolvedRead("interrupted read requires reconciliation")
                saved = _load(result)
                if saved["claim"] != store.digest(binding) or saved["source"]["sha256"] != intent["sha256"]:
                    raise ValueError("unrelated Chat tool result")
                if os.path.lexists(final):
                    receipt = _load(final)
                    if receipt["result"] != store.digest(saved):
                        raise ValueError("unrelated Chat answer")
                    return receipt["answer"]
                send = self.api.recover_stored_completion
            else:
                if os.path.lexists(result) or os.path.lexists(final):
                    raise UnresolvedRead("Chat receipt missing its claim")
                first = self.api.create_stored_completion if start else self.api.recover_stored_completion
                options = {}
                if intent["version"] == "chat-release-v2":
                    events = _ChatEvents(root, intent)
                    received = events.read()
                    if received is None:
                        options["sink"] = events
                    elif start:
                        raise UnresolvedRead("another process already received this Chat")
                    else:
                        options["received_sse"] = received
                turn = first(capabilities=capabilities, **intent["call"], **options)
                binding = self._claim(intent, turn)
                _save(claim, binding)
                source = _read_revision(intent)
                follow = self._followup(intent["call"]["body"], turn, binding["call_id"], source)
                saved = dict(claim=store.digest(binding), source=source, body=follow)
                _save(result, saved)
                send = self.api.create_stored_completion
            answer = send(saved["body"], key=intent["answer_key"], capabilities=capabilities)
            revision = saved["source"]["publication_revision"]
            if (answer.id == binding["completion_id"] or answer.finish_reason != "stop"
                    or answer.message.get("content") != str(revision)):
                raise ValueError("answer does not match the pinned publication")
            proof = dict(completion_id=answer.id, call_id=binding["call_id"], **saved["source"])
            _save(final, dict(result=store.digest(saved), answer=proof))
            return proof

    def _claim(self, intent, turn):
        calls = turn.message.get("tool_calls") or []
        if (turn.finish_reason != "tool_calls" or len(calls) != 1
                or calls[0]["type"] != "function"
                or calls[0]["function"]["name"] != self.tool["name"]
                or chat_client.load_json(calls[0]["function"]["arguments"]) != {}):
            raise ValueError("unexpected release tool or arguments")
        return dict(intent=store.digest(intent), completion_id=turn.id,
                    call_id=calls[0]["id"], message=store.digest(turn.message))

    @staticmethod
    def _followup(body, turn, call_id, source):
        value = json.dumps(dict(publication_revision=source["publication_revision"]))
        messages = chat_client.append_tool_results(body["messages"], turn, {call_id: value})
        messages.append(dict(role="user", content="Reply with only the numeric publication_revision "
                             "from the returned tool result."))
        follow = dict(body, messages=messages, stream=False, tool_choice="none")
        del follow["stream_options"]
        return follow
