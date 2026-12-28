"""Local interruption and binding contracts for a two-turn project lookup."""
from copy import deepcopy
from contextlib import asynccontextmanager, nullcontext
import asyncio
import threading
from email.message import Message
import gzip
import hashlib
import io
import json
import os
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error

from tools.examples import response_project_receipt as lookup
from tools.project_tasks import store


def damage_receipt(root):
    path = root / "intent"
    data = json.loads(path.read_bytes())
    data["sha256"] = "0" * 64
    path.write_bytes(store.encode(data))


def without_tool(call, kind):
    if kind == "refusal":
        message = dict(type="message", id="msg_declined", role="assistant", status="completed",
                       content=[dict(type="refusal", refusal="private reason")])
        return dict(call, output=[message])
    terminal = dict(call, status=kind, completed_at=None, output=[])
    if kind == "incomplete":
        terminal["incomplete_details"] = dict(reason="max_output_tokens")
    if kind == "failed":
        terminal["error"] = dict(code="server_error", message="private reason")
    return terminal


def check_clean_cuts(case, path, resume, calls):
    data = path.read_bytes()
    count = len(calls)
    offset = 32
    try:
        while offset < len(data):
            with case.subTest(file=path.name, length=offset):
                path.write_bytes(data[:offset])
                with case.assertRaises(lookup.UnresolvedRead):
                    resume()
                case.assertEqual(len(calls), count)
                case.assertEqual(path.read_bytes(), data[:offset])
            offset += 36 + int.from_bytes(data[offset:offset + 4], "big")
        case.assertEqual(offset, len(data))
        case.assertGreater(offset, 32)
    finally:
        path.write_bytes(data)


def check_version_binding(case, resume, calls):
    path = case.root / "intent"
    data = path.read_bytes()
    count = len(calls)
    intent = lookup._load(path)
    earlier = {"chat-release-v5": ("chat-release-v4", "chat-release-v3"),
               "responses-release-v7": ("responses-release-v6", "responses-release-v5", "responses-release-v4",
                                        "responses-release-v3")}
    case.assertIn(intent["version"], earlier)
    try:
        for version in earlier[intent["version"]]:
            changed = dict(intent, version=version)
            path.write_bytes(store.encode(dict(value=changed, sha256=store.digest(changed))))
            with case.assertRaisesRegex(ValueError, "unrelated"):
                resume()
            case.assertEqual(len(calls), count)
    finally:
        path.write_bytes(data)


class RecordedChat:
    """Exercise ChatClient over the recorded transport, including lost replies."""

    def __init__(self):
        path = store.ROOT / "docs/evidence/serve-chat-creation-receipt-20261217/observation.json.gz"
        with gzip.open(path) as data:
            business = json.load(data)["after"]["business"]
        self.wire = business["wire"]
        self.requests = {r["name"]: r for r in business["requests"]}
        self.caps = json.loads(self.wire["capabilities"])
        self.calls = []
        self.interrupt = None
        self.reject = False
        self.api = lookup.chat_client.ChatClient("https://q4t.invalid/v1", api_key="fixture")
        self.api.opener = self
        self.options = dict(tenant="alpha", model=self.caps["model"],
                            record="docs/evidence/serve-storage-guard-release-20261216/issued.json",
                            sha256=business["reads"][0]["source"]["sha256"])

    def structured(self):
        schema = dict(type="object", properties={"publication_revision": dict(type="integer")},
                      required=["publication_revision"], additionalProperties=False)
        for name in ("answer-first", "answer-lookup"):
            expected = json.loads(self.requests[name]["body"])
            expected["messages"][-1]["content"] = (
                "Return the publication_revision integer from the tool result in the requested JSON object.")
            expected = lookup.chat_client.with_json_schema(expected, schema, name="release")
            self.requests[name]["body"] = json.dumps(expected)
            wire = json.loads(self.wire[name])
            wire["choices"][0]["message"]["content"] = '{"publication_revision": 792}'
            self.wire[name] = json.dumps(wire)

    def open(self, request, timeout):
        assert request.full_url == self.api.base + "/chat/completions" and request.get_method() == "POST"
        body = json.loads(request.data)
        key = request.get_header("Idempotency-key")
        turn = "tool" if body["stream"] else "answer"
        action = "lookup" if body.get("q4t_replay_only") else "first"
        name = turn + "-" + action
        expected = self.requests[name]
        assert json.loads(expected["body"]) == body
        assert key.endswith("-call" if turn == "tool" else "-answer")
        self.calls.append((name, key))
        if self.interrupt == name:
            raise ConnectionResetError("lost reply")
        if self.reject:
            raise urllib.error.HTTPError(request.full_url, 409, "unknown", {},
                                         io.BytesIO(self.wire["missing"].encode()))
        response = io.BytesIO(self.wire[name].encode())
        response.status = expected["status"]
        response.headers = Message()
        response.headers["Content-Type"] = expected["headers"]["content-type"]
        return response


def chat_tool_terminal(client, *, finish="stop", refusal="private note", tool=None):
    rows = [json.loads(s[6:]) for s in client.wire["tool-lookup"].split("\r\n\r\n")[:-2]]
    delta = rows[1]["choices"][0]
    if tool is not None:
        delta["delta"]["tool_calls"][0]["function"].update(name=tool, arguments="{")
    else:
        delta["delta"] = dict(refusal=refusal) if refusal is not None else dict(content="partial")
    rows[-2]["choices"][0]["finish_reason"] = finish
    return "".join("data: " + json.dumps(row) + "\r\n\r\n" for row in rows) + "data: [DONE]\r\n\r\n"


class ChatReleaseTests(unittest.TestCase):
    def setUp(self):
        work = store.ROOT / "build"
        work.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(tmp.cleanup)
        self.root = store.local(tmp.name) / "operation"
        self.client = RecordedChat()
        self.caps = self.client.caps
        read = patch.object(lookup, "_read_revision", wraps=lookup._read_revision)
        self.read = read.start()
        self.addCleanup(read.stop)

    def job(self, **changes):
        return lookup.ChatReleaseLookup(self.root, self.client.api, **dict(self.client.options, **changes))

    def test_chat_proof_only_does_not_commit_an_interrupted_history(self):
        job = self.job()
        proof = job.start(capabilities=self.caps)
        tip, pending = self.root / "answer-tip", self.root / "answer-tip.next"
        tip.rename(pending)
        original = pending.read_bytes()
        with self.assertRaises(lookup.UnresolvedRead):
            job.resume()
        self.assertFalse(tip.exists())
        self.assertEqual(pending.read_bytes(), original)
        self.assertEqual(job.resume(capabilities=self.caps), proof)
        self.assertEqual(tip.read_bytes(), original)
        self.assertFalse(pending.exists())
        self.assertEqual(job.resume(), proof)
        self.assertEqual(len(self.client.calls), 2)
        self.read.assert_called_once()

    def test_chat_proof_only_never_initializes_legacy_history(self):
        job = self.job()
        self.root.mkdir(mode=0o700)
        version = "chat-release-v1"
        lookup._save(self.root / "intent", dict(
            version=version, scope=job._scope(version=version), **job.source,
            call=dict(body=job._first(), key="a"*32+"-call"), answer_key="a"*32+"-answer"))
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            job.resume(capabilities=self.caps)
        history = self.root / "answer-history"
        history.unlink()
        with self.assertRaises(lookup.ReleaseLookupError) as error:
            job.resume(capabilities=None)
        self.assertEqual(error.exception.code, "lookup_no_proof")
        self.assertFalse(history.exists())
        proof = job.resume(capabilities=self.caps)
        self.assertEqual(job.resume(), proof)
        self.assertEqual([name for name, _ in self.client.calls],
                         ["tool-lookup", "answer-first", "answer-lookup"])
        self.read.assert_called_once()

    def test_structured_chat_preserves_format_across_lost_replies_and_local_reopen(self):
        self.client.structured()
        self.client.interrupt = "tool-first"
        with self.assertRaises(ConnectionResetError):
            self.job(structured=True).start(capabilities=self.caps)
        with self.assertRaises(ValueError):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 1)
        self.read.assert_not_called()
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job(structured=True).resume(capabilities=self.caps)
        self.read.assert_called_once()
        body = lookup._load(self.root / "result")["body"]
        self.assertEqual(body["response_format"], dict(type="json_schema", json_schema=dict(
            name="release", strict=True, schema=dict(type="object", additionalProperties=False,
                required=["publication_revision"], properties={"publication_revision": {"type": "integer"}}))))
        self.assertEqual(json.loads(body["messages"][-2]["content"]), {"publication_revision": 792})
        with self.assertRaises(ValueError):
            self.job().resume(capabilities=self.caps)
        # No fresh decoding is needed for the recovery of an existing answer.
        caps = dict(self.caps, structured_output=dict(available=False))
        proof = self.job(structured=True).resume(capabilities=caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.job(structured=True).resume(capabilities=None), proof)
        with self.assertRaises(ValueError):
            self.job().resume(capabilities=None)
        names, keys = zip(*self.client.calls)
        self.assertEqual(names, ("tool-first", "tool-lookup", "answer-first", "answer-lookup"))
        self.assertEqual(keys[::2], keys[1::2])
        self.assertNotEqual(keys[0], keys[2])
        self.read.assert_called_once()

    def test_structured_chat_preflight_never_starts_an_unusable_or_plain_job(self):
        for value in (None, "true", 1):
            with self.assertRaises(ValueError):
                self.job(structured=value)
        for value in (None, {}, dict(available=True, response_format=["text"]),
                      dict(available=False, response_format=["json_schema"]),
                      dict(available=True, response_format="json_schema")):
            with self.assertRaisesRegex(ValueError, "Schema"):
                self.job(structured=True).start(capabilities=dict(self.caps, structured_output=value))
        self.assertFalse(self.root.exists())
        self.assertEqual(self.client.calls, [])
        self.client.interrupt = "tool-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        self.assertNotIn("answer_format", lookup._load(self.root / "intent"))
        with self.assertRaises(ValueError):
            self.job(structured=True).resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 1)
        self.read.assert_not_called()

    def test_structured_chat_changed_revision_cannot_be_replaced_by_recovery(self):
        self.client.structured()
        first = json.loads(self.client.wire["answer-first"])
        first["choices"][0]["message"]["content"] = '{"publication_revision": 793}'
        self.client.wire["answer-first"] = json.dumps(first)
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.job(structured=True).start(capabilities=self.caps)
        self.assertTrue((self.root / "answer-tip").exists())
        with self.assertRaises(lookup.UnresolvedRead):
            self.job(structured=True).resume(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_structured_chat_compares_the_decimal_revision_even_above_2_to_53(self):
        job = self.job(structured=True)
        body = lookup.chat_client.with_json_schema(job._first(), lookup._release_schema())
        for number in ("1.0000000000000002e17", "100000000000000020.0", "100000000000000020"):
            content = '{"publication_revision":' + number + '}'
            reply = SimpleNamespace(finish_reason="stop", message=dict(content=content))
            lookup.chat_client.validate_structured_receipt(body, reply)
            self.assertTrue(job._matches(content, 100000000000000020))
            self.assertFalse(job._matches(content, 100000000000000016))
        self.assertFalse(job._matches('{"publication_revision":true}', 1))

    def test_structured_chat_rejects_ambiguous_and_refused_answers(self):
        self.client.structured()
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job(structured=True).start(capabilities=self.caps)
        wire = json.loads(self.client.wire["answer-lookup"])
        message = wire["choices"][0]["message"]
        for bad in ('{"publication_revision": true}', '{"publication_revision": "792"}',
                    '{"publication_revision": 792.0000000000000001}', '{"publication_revision": 792, "x": 1}',
                    '{"publication_revision": 793, "publication_revision": 792}', '{}', '792'):
            message["content"] = bad
            self.client.wire["answer-lookup"] = json.dumps(wire)
            with self.subTest(bad=bad), self.assertRaises(lookup.chat_client.ProtocolError):
                self.job(structured=True).resume(capabilities=self.caps)
            self.assertFalse((self.root / "final").exists())
        message.update(content=None, refusal="declined")
        self.client.wire["answer-lookup"] = json.dumps(wire)
        with self.assertRaisesRegex(ValueError, "lookup refused"):
            self.job(structured=True).resume(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_lost_both_replies_and_local_completion(self):
        self.client.interrupt = "tool-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().resume(capabilities=self.caps)
        self.read.assert_called_once()
        proof = self.job().resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(proof["sha256"], self.client.options["sha256"])
        self.assertEqual(self.job().resume(capabilities=self.caps), proof)
        with self.assertRaises(FileExistsError):
            self.job().start(capabilities=self.caps)
        names, keys = zip(*self.client.calls)
        self.assertEqual(names, ("tool-first","tool-lookup","answer-first","answer-lookup"))
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(keys[2], keys[3])
        self.assertNotEqual(keys[0], keys[2])
        self.read.assert_called_once()

    def test_missing_second_receipt_only_queries(self):
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        self.client.reject = True
        for _ in range(2):
            with self.assertRaises(lookup.chat_client.RemoteError) as error:
                self.job().resume(capabilities=self.caps)
            self.assertEqual(error.exception.code, "stored_write_outcome_unknown")
        self.assertEqual([name for name,_ in self.client.calls],
                         ["tool-first","answer-first","answer-lookup","answer-lookup"])
        self.read.assert_called_once()

    def test_claim_without_result_requires_inspection(self):
        self.read.side_effect = OSError("interrupted")
        with self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 1)

    def test_reject_changed_endpoint_tenant_key_or_record(self):
        proof = self.job().start(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        for patch in [dict(tenant="beta"), dict(model="other"), dict(sha256="f"*64)]:
            with self.assertRaises(ValueError):
                self.job(**patch).resume(capabilities=self.caps)
        for key, value in [("api_key", "other"), ("base", "https://other.invalid/v1")]:
            with self.subTest(key=key):
                saved = getattr(self.client.api, key)
                setattr(self.client.api, key, value)
                with self.assertRaises(ValueError):
                    self.job().resume(capabilities=self.caps)
                setattr(self.client.api, key, saved)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 2)
        self.assertNotIn(b"fixture", (self.root / "intent").read_bytes())

    def test_chat_identity_rotation_during_either_turn_stops_the_handoff(self):
        root = self.root
        for structured in (False, True):
            for step in ("tool", "read", "answer", "proof"):
                with self.subTest(structured=structured, step=step):
                    self.root = root.with_name(f"rotation-{structured}-{step}")
                    self.client = client = RecordedChat()
                    if structured:
                        client.structured()
                    self.read.reset_mock()
                    send = client.open
                    observe = lookup._ChatAnswerHistory.observe

                    def rotate(request, timeout):
                        response = send(request, timeout)
                        if len(client.calls) == 1 and step == "tool":
                            client.api.api_key = "other"
                        elif len(client.calls) == 2 and step == "answer":
                            client.api.base = "https://other.invalid/v1"
                        return response

                    def after_read(intent):
                        source = self.read(intent)
                        if step == "read":
                            client.api.api_key = "other"
                        return source

                    def after_answer(history, answer, accepted):
                        observe(history, answer, accepted)
                        if step == "proof":
                            client.api.api_key = "other"

                    client.open = rotate
                    with (patch.object(lookup, "_read_revision", after_read),
                          patch.object(lookup._ChatAnswerHistory, "observe", after_answer),
                          self.assertRaisesRegex(ValueError, "identity changed")):
                        self.job(structured=structured).start(capabilities=self.caps)
                    self.assertEqual(len(client.calls), 1 if step in ("tool", "read") else 2)
                    self.assertEqual(self.read.call_count, int(step != "tool"))
                    self.assertEqual((self.root / "claim").exists(), step != "tool")
                    self.assertFalse((self.root / "final").exists())
                    self.assertNotIn(b"other", (self.root / "intent").read_bytes())

    def test_chat_answer_ledger_survives_interruption_without_repeating_the_read(self):
        self.client.structured()
        save = lookup._save

        def stop_before_final(path, value):
            if path.name == "final":
                raise OSError("publication interrupted")
            save(path, value)

        with patch.object(lookup, "_save", stop_before_final), self.assertRaises(OSError):
            self.job(structured=True).start(capabilities=self.caps)
        files = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.assertNotIn("final", files)
        self.assertIn("answer-tip", files)
        wire = json.loads(self.client.wire["answer-lookup"])
        counts = wire["usage"]
        changed = dict(counts, completion_tokens=counts["completion_tokens"]+1,
                       total_tokens=counts["total_tokens"]+1)
        report = dict(type="error", code="unavailable", message="test detail")
        for patch_fields in (dict(usage=changed), dict(service_tier="flex"),
                             dict(moderation=dict(input=report, output=report),
                                  q4t_moderation_usage=dict(input_tokens=1, output_tokens=2, model_steps=1))):
            self.client.wire["answer-lookup"] = json.dumps(dict(wire, **patch_fields))
            with self.assertRaisesRegex(lookup.UnresolvedRead, "stored Chat answer changed"):
                self.job(structured=True).resume(capabilities=self.caps)
            self.assertEqual(files, {p.name: p.read_bytes() for p in self.root.iterdir()})
        self.client.wire["answer-lookup"] = json.dumps(dict(
            wire, usage={k: float(v) for k, v in counts.items()}, metadata={"label": "changed"}))
        proof = self.job(structured=True).resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.job(structured=True).resume(capabilities=None), proof)
        self.assertEqual([k for k, _ in self.client.calls],
                         ["tool-first", "answer-first"] + ["answer-lookup"]*4)
        self.assertEqual(len({key for _, key in self.client.calls[1:]}), 1)
        self.read.assert_called_once()

    def test_chat_ledger_never_accepts_an_earlier_chain_start(self):
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        intent = lookup._load(self.root / "intent")
        self.assertEqual(intent["version"], "chat-release-v5")
        path = self.root / "answer-history"
        seed = ["answer-history", ["chat", lookup._load(self.root / "result")]]
        current = path.read_bytes()
        self.assertEqual(current, bytes.fromhex(store.digest([*seed, "chat-release-v5"])))
        for legacy in (seed, [*seed, "responses-release-v5"], [*seed, "chat-release-v4"]):
            path.write_bytes(bytes.fromhex(store.digest(legacy)))
            with self.assertRaises(lookup.UnresolvedRead):
                self.job().resume(capabilities=self.caps)
        path.write_bytes(current)
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.read.assert_called_once()

    def test_v4_chat_history_accepts_only_the_two_seeds_for_this_operation(self):
        self.client.structured()
        self.client.interrupt = "answer-first"
        job = self.job(structured=True)
        version = "chat-release-v4"
        self.root.mkdir(mode=0o700)
        intent = dict(version=version, scope=job._scope(version=version), **job.source,
                      answer_format="json_schema", call=dict(body=job._first(), key="a"*32+"-call"),
                      answer_key="a"*32+"-answer")
        lookup._save(self.root / "intent", intent)
        lookup._ChatEvents(self.root, intent).create()
        with self.assertRaises(ConnectionResetError):
            job.resume(capabilities=self.caps)
        path = self.root / "answer-history"
        saved = lookup._load(self.root / "result")
        seed = ["answer-history", ["chat", saved]]
        current = bytes.fromhex(store.digest([*seed, "responses-release-v5"]))
        earlier = bytes.fromhex(store.digest(seed))
        self.assertEqual(path.read_bytes(), current)
        for unrelated in ([*seed, "responses-release-v6"], ["answer-history", ["chat", {}]]):
            path.write_bytes(bytes.fromhex(store.digest(unrelated)))
            with self.assertRaises(lookup.UnresolvedRead):
                job.resume(capabilities=self.caps)
        path.write_bytes(earlier)
        proof = job.resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        history = path.read_bytes()
        self.assertEqual(history[:32], earlier)
        path.write_bytes(current + history[32:])
        with self.assertRaises(lookup.UnresolvedRead):
            job.resume(capabilities=None)
        path.write_bytes(history)
        self.assertEqual(job.resume(capabilities=None), proof)
        self.assertEqual([name for name, _ in self.client.calls],
                         ["tool-lookup", "answer-first", "answer-lookup"])
        self.read.assert_called_once()

    def test_wrong_complete_answer_cannot_be_replaced_by_a_correct_lookup(self):
        self.client.wire["answer-first"] = self.client.wire["answer-first"].replace('"792"', '"793"')
        with self.assertRaises(ValueError):
            self.job().start(capabilities=self.caps)
        evidence = (self.root / "answer-history").read_bytes()
        with self.assertRaisesRegex(lookup.UnresolvedRead, "answer changed"):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(evidence, (self.root / "answer-history").read_bytes())
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()
        self.assertEqual([name for name, _ in self.client.calls], ["tool-first", "answer-first", "answer-lookup"])

    def test_matching_revision_in_refused_answer_cannot_close_lookup(self):
        wire = json.loads(self.client.wire["answer-first"])
        wire["choices"][0]["message"]["refusal"] = "declined"
        self.client.wire["answer-first"] = json.dumps(wire)
        with self.assertRaisesRegex(ValueError, "lookup refused") as refused:
            self.job().start(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(refused.exception), "lookup_refused")
        history = (self.root / "answer-history").read_bytes()
        with self.assertRaisesRegex(lookup.UnresolvedRead, "answer changed") as conflict:
            self.job().resume(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(conflict.exception), "lookup_unresolved")
        self.assertFalse((self.root / "final").exists())
        self.assertEqual(history, (self.root / "answer-history").read_bytes())
        self.read.assert_called_once()

    def test_answer_lookup_checks_even_an_empty_refusal(self):
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        wire = json.loads(self.client.wire["answer-lookup"])
        wire["choices"][0]["message"]["refusal"] = ""
        self.client.wire["answer-lookup"] = json.dumps(wire)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "lookup refused"):
                self.job().resume(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.assertEqual([name for name, _ in self.client.calls],
                         ["tool-first", "answer-first", "answer-lookup", "answer-lookup"])
        self.read.assert_called_once()

    def test_null_refusal_allows_confirming_the_revision(self):
        wire = json.loads(self.client.wire["answer-first"])
        wire["choices"][0]["message"]["refusal"] = None
        self.client.wire["answer-first"] = json.dumps(wire)
        proof = self.job().start(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.job().resume(capabilities=self.caps), proof)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 2)

    def test_check_local_proof_against_claim_source_and_first_answer(self):
        proof = self.job().start(capabilities=self.caps)
        path = self.root / "final"
        current = lookup._load(path)
        for change in (dict(publication_revision=1), dict(publication_revision=792.0),
                       dict(sha256="f"*64), dict(citation="other"), dict(call_id="different"),
                       dict(completion_id=lookup._load(self.root / "claim")["completion_id"]),
                       dict(completion_id="bad"), dict(completion_id="chatcmpl-auto-" + "f"*32)):
            path.unlink()
            lookup._save(path, dict(current, answer=dict(proof, **change)))
            with self.assertRaises((ValueError, lookup.UnresolvedRead)):
                self.job().resume(capabilities=self.caps)
        path.unlink()
        lookup._save(path, dict(current, history="0"*64))
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        (self.root / "final").write_bytes(b"{")
        with self.assertRaises(ValueError):
            self.job().resume(capabilities=self.caps)
        (self.root / "claim").unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 2)

    def test_exit_after_answer_sync_keeps_identity_before_final(self):
        save = lookup._save

        def crash(path, data):
            if path.name == "final":
                raise OSError("before final commit")
            save(path, data)

        with patch.object(lookup, "_save", crash), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        original = self.client.wire["answer-lookup"]
        data = json.loads(original)
        for change in (dict(id="chatcmpl-auto-" + "f"*32), dict(created=data["created"]+1)):
            self.client.wire["answer-lookup"] = json.dumps(dict(data, **change))
            with self.assertRaisesRegex(lookup.UnresolvedRead, "answer changed"):
                self.job().resume(capabilities=self.caps)
        self.client.wire["answer-lookup"] = original
        self.assertEqual(self.job().resume(capabilities=self.caps)["completion_id"], data["id"])
        self.assertEqual([name for name, _ in self.client.calls],
                         ["tool-first", "answer-first"] + ["answer-lookup"]*3)
        self.read.assert_called_once()

    def test_broken_history_stops_before_chat_lookup(self):
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        path = self.root / "answer-history"
        previous = path.read_bytes()
        for broken in (b"", previous[:-1], previous + b"x"):
            path.write_bytes(broken)
            with self.assertRaises(lookup.UnresolvedRead):
                self.job().resume(capabilities=self.caps)
        path.unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 2)

    def test_pending_history_commit_is_finished_before_lookup(self):
        with patch.object(lookup._ChatAnswerHistory, "_publish", side_effect=OSError), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "answer-tip.next").exists())
        proof = self.job().resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertFalse((self.root / "answer-tip.next").exists())
        history = self.root / "answer-history"
        history.write_bytes(history.read_bytes()[:32])
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 3)

    def test_stream_diagnostic_preserves_call_after_repeated_interruption(self):
        first = self.client.wire["tool-first"].split("\r\n\r\n")
        call = json.loads(first[1][6:])["choices"][0]["delta"]["tool_calls"][0]["id"]
        error = 'data: {"error":\r\ndata: {"message":"busy","code":"lookup_refused"}}\r\n\r\n'
        self.client.wire["tool-first"] = "\r\n\r\n".join(first[:2] + [error])
        with self.assertRaises(lookup.chat_client.RemoteError) as reported:
            self.job().start(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(reported.exception), "lookup_remote")
        received = self.root / "received"
        saved = received.read_bytes()
        wire = self.client.wire["tool-lookup"]
        for changed, failure in ((error, lookup.chat_client.RemoteError),
                                 (wire.replace(call, "wrong"), lookup.chat_client.ProtocolError)):
            self.client.wire["tool-lookup"] = changed
            with self.assertRaises(failure):
                self.job().resume(capabilities=self.caps)
            self.assertEqual(received.read_bytes(), saved)
            self.assertFalse((self.root / "claim").exists())
            self.read.assert_not_called()
        self.client.wire["tool-lookup"] = wire
        self.assertEqual(self.job().resume(capabilities=self.caps)["call_id"], call)
        self.assertEqual([name for name, _ in self.client.calls],
                         ["tool-first", "tool-lookup", "tool-lookup", "tool-lookup", "answer-first"])
        self.assertEqual(len({key for _, key in self.client.calls[:-1]}), 1)
        self.read.assert_called_once()

    def test_diagnostic_only_replaced_after_successful_prefix_commit(self):
        self.client.wire["tool-first"] = 'data: {"error":{"message":"busy"}}\n\n'
        with self.assertRaises(lookup.chat_client.RemoteError):
            self.job().start(capabilities=self.caps)
        path = self.root / "received"
        original = path.read_bytes()
        path.write_bytes(original[:32])
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 1)
        path.write_bytes(original)
        with patch.object(lookup.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(original, path.read_bytes())
        self.read.assert_not_called()
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.read.assert_called_once()

    def test_wrong_replay_identity_cannot_replace_diagnostic(self):
        self.client.wire["tool-first"] = 'data: {"error":{"message":"busy"}}\n\n'
        with self.assertRaises(lookup.chat_client.RemoteError):
            self.job().start(capabilities=self.caps)
        received = self.root / "received"
        saved = received.read_bytes()
        wire = self.client.wire["tool-lookup"]
        role = json.loads(wire.splitlines()[0][6:])
        for field in ("model", "id"):
            self.client.wire["tool-lookup"] = wire.replace(role[field], "wrong")
            with self.assertRaises(lookup.chat_client.ProtocolError):
                self.job().resume(capabilities=self.caps)
            self.assertEqual(received.read_bytes(), saved)
            self.read.assert_not_called()
        self.client.wire["tool-lookup"] = wire
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.read.assert_called_once()

    def test_error_after_replayed_done_preserves_earlier_usage(self):
        error = 'data: {"error":{"message":"busy"}}\n\n'
        self.client.wire["tool-first"] = self.client.wire["tool-first"].split("data: [DONE]")[0] + error
        with self.assertRaises(lookup.chat_client.RemoteError):
            self.job().start(capabilities=self.caps)
        received = self.root / "received"
        saved = received.read_bytes()
        wire = self.client.wire["tool-lookup"]
        self.client.wire["tool-lookup"] = wire + error
        with self.assertRaisesRegex(lookup.chat_client.ProtocolError, "after DONE"):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(received.read_bytes(), saved)
        self.read.assert_not_called()
        self.client.wire["tool-lookup"] = wire
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.read.assert_called_once()

    def test_replay_legacy_chat_stream_diagnostics_with_original_key(self):
        for version in ("chat-release-v2", "chat-release-v3"):
            with self.subTest(version=version):
                self.root = self.root.with_name(version)
                self.client.calls.clear()
                self.root.mkdir(mode=0o700)
                job = self.job()
                intent = dict(version=version, scope=job._scope(version=version), **job.source,
                              call=dict(body=job._first(), key="a" * 32 + "-call"),
                              answer_key="a" * 32 + "-answer")
                lookup._save(self.root / "intent", intent)
                capture = lookup._ChatEvents(self.root, intent)
                capture.create()
                capture.record(b'data: {"error":{"message":"busy"}}\r\n\r\n')
                self.assertEqual(job.resume(capabilities=self.caps)["publication_revision"], 792)
                self.assertEqual(self.client.calls, [("tool-lookup", intent["call"]["key"]),
                                                     ("answer-first", intent["answer_key"])])
        self.assertEqual(self.read.call_count, 2)

    def test_invalid_or_late_diagnostic_cannot_authorize_lookup(self):
        wire = self.client.wire["tool-first"]
        valid = dict(error=dict(message="busy"))
        for i, (prefix, payload) in enumerate((
                ("", dict(valid, choices=[])), ("", dict(error=None)),
                ("", dict(error=dict(message="busy", type=42))),
                ("", dict(error=dict(message="busy", code={}))),
                ("", dict(error=dict(message="busy", choices=[]))),
                (wire, valid))):
            with self.subTest(case=i):
                self.root = self.root.with_name(str(i))
                self.client.wire["tool-first"] = prefix + "data: " + json.dumps(payload) + "\n\n"
                with self.assertRaises((lookup.chat_client.RemoteError, lookup.chat_client.ProtocolError)):
                    self.job().start(capabilities=self.caps)
                with self.assertRaises(lookup.chat_client.ProtocolError):
                    self.job().resume(capabilities=self.caps)
                self.assertEqual(len(self.client.calls), i + 1)
                self.assertFalse((self.root / "claim").exists())
        self.read.assert_not_called()

    def test_chat_claim_checks_captured_turn_before_lookup_and_local_proof(self):
        wire = self.client.wire["tool-first"] = self.client.wire["tool-lookup"]
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        self.client.interrupt = None
        intent = lookup._load(self.root / "intent")
        claim = lookup._load(self.root / "claim")
        path = self.root / "received"
        prefix = "\r\n\r\n".join(wire.split("\r\n\r\n")[:2]) + "\r\n\r\n"
        changed = (
            "", chat_tool_terminal(self.client),
            wire.replace('"' + claim["completion_id"] + '"', '"chatcmpl-auto-' + 'a' * 32 + '"'),
            wire.replace(claim["call_id"], "call_other"),
            prefix.replace('"arguments":"{}"', '"arguments":"["'),
            wire.replace('"created":1797454467', '"created":1797454468'),
            wire.replace('"created":1797454467,', ''),
            prefix.replace('"created":1797454467,', ''),
            wire.replace(',"service_tier":"default"', ''),
            wire.replace('"logprobs":null', '"logprobs":{"content":[],"refusal":null}', 1),
            prefix.replace('"logprobs":null', '"logprobs":{"content":[],"refusal":null}', 1),
            wire.replace('"default"', '"flex"'),
            wire.replace('"prompt_tokens":345', '"prompt_tokens":346')
                .replace('"total_tokens":363', '"total_tokens":364'),
        )
        self.assertEqual(len(set(changed + (wire,))), len(changed) + 1)
        for finished in (False, True):
            original = path.rename(self.root / "original")
            for i, raw in enumerate(changed):
                with self.subTest(finished=finished, case=i):
                    capture = lookup._ChatEvents(self.root, intent)
                    capture.create()
                    for line in raw.encode().splitlines(keepends=True):
                        capture(line)
                    before = {p: p.read_bytes() for p in self.root.iterdir()}
                    with self.assertRaises((lookup.UnresolvedRead, ValueError)):
                        self.job().resume(capabilities=self.caps)
                    self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
                    self.assertEqual(len(self.client.calls), 2 + finished)
                    path.unlink()
            original.rename(path)
            self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.assertEqual([name for name, _ in self.client.calls], ["tool-first", "answer-first", "answer-lookup"])
        self.read.assert_called_once()

    def test_chat_claim_reconstructs_followup_before_reopening_history(self):
        self.client.interrupt = "answer-first"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        path = self.root / "result"
        saved = lookup._load(path)
        for index in (-3, -2, -1, 0):
            with self.subTest(index=index):
                altered = deepcopy(saved)
                altered["body"]["messages"][index]["content"] = "changed"
                path.unlink()
                lookup._save(path, altered)
                with self.assertRaisesRegex(lookup.ReleaseLookupError, "unrelated Chat follow-up"):
                    self.job().resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 2)
        self.read.assert_called_once()

    def test_chat_first_decision_stays_local_even_if_lookup_now_offers_a_call(self):
        for i, (options, code) in enumerate((
                ({}, "lookup_refused"), (dict(refusal=""), "lookup_refused"),
                (dict(finish="length"), "lookup_no_call"),
                (dict(finish="length", tool="read_release_record"), "lookup_no_call"),
                (dict(finish="content_filter", refusal=None), "lookup_no_call"))):
            with self.subTest(options=options):
                self.root = self.root.with_name(str(i))
                self.client.calls.clear()
                self.client.wire["tool-first"] = chat_tool_terminal(self.client, **options)
                with self.assertRaises(lookup.ReleaseLookupError) as error:
                    self.job().start(capabilities=self.caps)
                self.assertEqual(error.exception.code, code)
                self.assertEqual({p.name for p in self.root.iterdir()}, {"intent", "received", "result", "call-end"})
                for name in ("result", "call-end"):
                    self.assertNotIn(b"private note", (self.root / name).read_bytes())
                with self.assertRaises(lookup.ReleaseLookupError) as again:
                    self.job().resume(capabilities=None)
                self.assertEqual(again.exception.code, code)
                self.assertEqual([k for k, _ in self.client.calls], ["tool-first"])
        self.read.assert_not_called()

    def test_chat_invalid_or_incomplete_turn_does_not_record_a_decision(self):
        for i, wire in enumerate((chat_tool_terminal(self.client, refusal=None),
                                  chat_tool_terminal(self.client, finish="length", tool="other"),
                                  chat_tool_terminal(self.client).split("data: [DONE]")[0],
                                  chat_tool_terminal(self.client) + "data: [DONE]\r\n\r\n")):
            with self.subTest(i=i):
                self.root = self.root.with_name(str(i))
                self.client.wire["tool-first"] = wire
                with self.assertRaises(ValueError) as error:
                    self.job().start(capabilities=self.caps)
                self.assertEqual(lookup.release_lookup_error_code(error.exception), "lookup_invalid")
                self.assertEqual({p.name for p in self.root.iterdir()}, {"intent", "received"})
        self.read.assert_not_called()

    def test_chat_first_decision_survives_interrupted_publication_without_authorizing_retry(self):
        self.client.wire["tool-first"] = chat_tool_terminal(self.client)
        save = lookup._save

        def crash(path, row):
            if path.name == "call-end":
                raise OSError("interrupted")
            save(path, row)

        with patch.object(lookup, "_save", crash), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "result").exists())
        self.assertFalse((self.root / "call-end").exists())
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 1)
        self.read.assert_not_called()

    def test_chat_first_decision_rejects_inconsistent_records_before_io(self):
        self.client.wire["tool-first"] = chat_tool_terminal(self.client)
        with self.assertRaises(lookup.ReleaseLookupError):
            self.job().start(capabilities=self.caps)
        for name in ("claim", "final", "answer-history", "answer-tip", "answer-tip.next",
                     "result", "call-end", "received"):
            with self.subTest(name=name):
                path = self.root / name
                if path.exists():
                    path.rename(self.root / "original")
                else:
                    lookup._save(path, {})
                files = {p: p.read_bytes() for p in self.root.iterdir()}
                with self.assertRaises(lookup.UnresolvedRead):
                    self.job().resume(capabilities=self.caps)
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, files)
                if path.exists():
                    path.unlink()
                else:
                    (self.root / "original").replace(path)
        path = self.root / "received"
        path.rename(self.root / "original")
        capture = lookup._ChatEvents(self.root, lookup._load(self.root / "intent"))
        capture.create()
        for line in self.client.wire["tool-lookup"].encode().splitlines(keepends=True):
            capture(line)
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 1)
        self.read.assert_not_called()

    def test_old_chat_tasks_keep_first_terminal_on_recovery(self):
        self.client.wire["tool-lookup"] = chat_tool_terminal(self.client)
        for version in ("chat-release-v1", "chat-release-v2", "chat-release-v3"):
            with self.subTest(version=version):
                self.root = self.root.with_name(version)
                self.client.calls.clear()
                self.root.mkdir(mode=0o700)
                job = self.job()
                intent = dict(version=version, scope=job._scope(version=version), **job.source,
                              call=dict(body=job._first(), key="c" * 32 + "-call"),
                              answer_key="c" * 32 + "-answer")
                lookup._save(self.root / "intent", intent)
                if version != "chat-release-v1":
                    lookup._ChatEvents(self.root, intent).create()
                for caps in (self.caps, None):
                    with self.assertRaises(lookup.ReleaseLookupError) as error:
                        job.resume(capabilities=caps)
                    self.assertEqual(error.exception.code, "lookup_refused")
                self.assertEqual(self.client.calls, [("tool-lookup", intent["call"]["key"])])
        self.read.assert_not_called()

    def test_incomplete_tool_turn_has_no_read_authority(self):
        self.client.wire["tool-first"] = self.client.wire["tool-first"].split("data: [DONE]")[0]
        with self.assertRaises(lookup.chat_client.ProtocolError):
            self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.read.assert_called_once()

    def cut_before_arguments_finish(self):
        first = self.client.wire["tool-first"].split("\r\n\r\n")
        self.client.wire["tool-first"] = "\r\n\r\n".join(first[:2] + ["data: {"])
        with self.assertRaises(lookup.chat_client.ProtocolError):
            self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        return json.loads(first[1][6:])["choices"][0]["delta"]["tool_calls"][0]["id"]

    def test_tool_mismatch_after_disconnect_keeps_original_evidence(self):
        call_id = self.cut_before_arguments_finish()
        saved = (self.root / "received").read_bytes()
        self.assertIn(call_id.encode(), saved)
        self.assertNotIn(b"fixture", saved)
        wire = self.client.wire["tool-lookup"]
        for changed in (wire.replace(call_id, "new_call"),
                        wire.replace('"arguments":"{}"', '"arguments":" {}"')):
            self.client.wire["tool-lookup"] = changed
            with self.assertRaisesRegex(lookup.chat_client.ProtocolError, "conflicts"):
                self.job().resume(capabilities=self.caps)
            self.read.assert_not_called()
            self.assertFalse((self.root / "claim").exists())
            self.assertEqual((self.root / "received").read_bytes(), saved)
        self.client.wire["tool-lookup"] = wire
        self.assertEqual(self.job().resume(capabilities=self.caps)["call_id"], call_id)
        self.read.assert_called_once()

    def test_truncated_tool_prefix_cannot_authorize_a_read_or_proof(self):
        call = self.cut_before_arguments_finish()
        path = self.root / "received"

        def resume():
            return self.job().resume(capabilities=self.caps)

        check_clean_cuts(self, path, resume, self.client.calls)
        check_version_binding(self, resume, self.client.calls)
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())
        proof = resume()
        self.assertEqual(proof["call_id"], call)
        check_clean_cuts(self, path, resume, self.client.calls)
        self.assertEqual(resume(), proof)
        self.read.assert_called_once()

    def test_v4_tail_write_interruptions_and_cross_operation_swap(self):
        self.root.mkdir(mode=0o700)
        log = lookup._EventLog(self.root / "events", ["test"], pin_tail=True)
        log.create()
        log.record(b"one")
        saved = log.path.read_bytes()
        other = lookup._EventLog(log.path, ["different"], pin_tail=True)
        with self.assertRaises(lookup.UnresolvedRead):
            next(other.frames())
        pwrite = os.pwrite
        for target, length in ((len(saved), 5), (0, 0), (0, 15)):
            def short(fd, data, offset):
                return pwrite(fd, data[:length] if offset == target else data, offset)

            with patch.object(lookup.os, "pwrite", short), self.assertRaises(lookup.UnresolvedRead):
                log.record(b"two")
            with self.assertRaises(lookup.UnresolvedRead):
                next(log.frames())
            log.path.write_bytes(saved)
        log.record(b"two")
        self.assertEqual(list(log.frames()), [b"one", b"two"])

    def test_repeated_interruptions_pin_longer_replays_only(self):
        frames = self.client.wire["tool-first"].split("\r\n\r\n")
        replay = self.client.wire["tool-lookup"]
        call = json.loads(frames[1][6:])["choices"][0]["delta"]["tool_calls"][0]["id"]
        path = self.root / "received"
        for count, name in [(1, "tool-first"), (2, "tool-lookup"), (3, "tool-lookup")]:
            self.client.wire[name] = "\r\n\r\n".join(frames[:count] + [""])
            job = self.job()
            with self.assertRaises(lookup.chat_client.ProtocolError):
                (job.start if count == 1 else job.resume)(capabilities=self.caps)
            self.assertEqual(call.encode() in path.read_bytes(), count > 1)
        saved = path.read_bytes()
        for wire in (frames[0] + "\r\n\r\n", replay.replace(call, "different"),
                     replay.replace('"arguments":"{}"', '"arguments":"{ }"')):
            self.client.wire["tool-lookup"] = wire
            with self.assertRaises(lookup.chat_client.ProtocolError):
                self.job().resume(capabilities=self.caps)
            self.assertEqual(saved, path.read_bytes())
            self.read.assert_not_called()
        self.client.wire["tool-lookup"] = replay
        self.assertEqual(self.job().resume(capabilities=self.caps)["call_id"], call)
        self.read.assert_called_once()

    def test_failed_prefix_replacement_leaves_old_record_usable(self):
        call = self.cut_before_arguments_finish()
        path = self.root / "received"
        saved = path.read_bytes()
        with patch.object(lookup.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(saved, path.read_bytes())
        self.read.assert_not_called()
        self.assertTrue((self.root / "received.next").exists())
        self.assertEqual(self.job().resume(capabilities=self.caps)["call_id"], call)
        self.read.assert_called_once()

    def test_never_query_with_missing_or_changed_v2_event_record(self):
        self.cut_before_arguments_finish()
        path = self.root / "received"
        saved = path.read_bytes()
        for changed in (b"", b"other", saved[:-1], saved + b"x",
                        saved.replace(b"read_release_record", b"read_release_rec0rd"),
                        b"x" * (store.MAX_WIRE_BYTES + 1)):
            path.write_bytes(changed)
            with self.assertRaises(lookup.UnresolvedRead):
                self.job().resume(capabilities=self.caps)
        path.unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        path.symlink_to(self.root / "intent")
        with self.assertRaises(store.ContractError):
            self.job().resume(capabilities=self.caps)
        self.assertEqual(len(self.client.calls), 1)
        self.read.assert_not_called()

    def test_heartbeat_and_torn_first_frame_never_bind_a_call(self):
        self.client.wire["tool-first"] = ": heartbeat\r\n\r\ndata: {"
        with self.assertRaises(lookup.chat_client.ProtocolError):
            self.job().start(capabilities=self.caps)
        self.assertEqual((self.root / "received").stat().st_size, 32)
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        self.read.assert_called_once()

    def test_capture_limit_and_short_write_fail_before_read(self):
        self.root.mkdir(mode=0o700)
        capture = lookup._ChatEvents(self.root, {"key": "a"})
        capture.create()
        with self.assertRaises(lookup.UnresolvedRead):
            capture(b"data: " + b"x" * store.MAX_WIRE_BYTES)
        capture(b"data: {}\n")
        with patch.object(lookup.os, "write", return_value=1):
            with self.assertRaises(lookup.UnresolvedRead):
                capture(b"\n")
        self.assertEqual(list(capture.frames()), [])
        self.assertIsNone(capture.prepare({}, start=False))
        self.read.assert_not_called()


class RecordedResponses:
    """Use the two native JSON resources, with synthetic progress and SSE framing."""

    def __init__(self):
        path = store.ROOT / "docs/evidence/serve-project-receipt-recovery-20261217/observation.json.gz"
        with gzip.open(path) as f:
            business = json.load(f)["after"]["business"]
        wire = business["wire"]
        self.caps = json.loads(wire["capabilities"])
        self.call = json.loads(wire["call-detail"])
        self.answer = json.loads(wire["answer-detail"])
        self.options = dict(tenant="alpha", model=self.call["model"],
                            record="docs/evidence/serve-storage-guard-release-20261216/issued.json",
                            sha256=business["applications"]["dispatch"]["proof"]["sha256"])
        self.base_url = "https://q4t.invalid/v1"
        self.api_key = "sample-credential"
        self.responses = self
        self.requests = []
        self.interrupt = self.pending = self.cut = None
        self.call_status = self.answer_status = 200
        self.duplicate_at = None
        self.stream_failure = None

    def structured(self, text='{"publication_revision": 792}'):
        schema = dict(type="object", properties=dict(publication_revision=dict(type="integer")),
                      additionalProperties=False, required=["publication_revision"])
        for reply in (self.call, self.answer):
            reply["tools"][0]["output_schema"] = deepcopy(schema)
        self.answer["text"]["format"] = dict(type="json_schema", name="release", strict=True,
                                              schema=schema)
        self.answer["instructions"] = ("Return the publication_revision integer from the tool "
                                       "result in the requested JSON object.")
        self.answer["output"][0]["content"][0]["text"] = text

    def with_options(self, *, max_retries):
        assert max_retries == 0

        def request(endpoint, options, *args, **kwargs):
            assert options.follow_redirects is False
            result = endpoint(*args, **kwargs)
            if kwargs.get("stream"):
                return result
            assert options.headers["X-Stainless-Raw-Response"] == "true"
            wire = SimpleNamespace(status_code=self.call_status, headers={"content-type": "application/json"},
                                   content=json.dumps(result).encode())
            return SimpleNamespace(http_response=wire, parse=lambda: result)

        client = SimpleNamespace(request=request, base_url=self.base_url,
                                 default_query=getattr(self, "default_query", {}))

        def send(endpoint, *args, **kwargs):
            return client.request(endpoint, SimpleNamespace(follow_redirects=True),
                                  *args, **kwargs)

        client.responses = SimpleNamespace(
            create=lambda **kw: send(self.create, **kw),
            retrieve=lambda rid, **kw: send(self.retrieve, rid, **kw))
        return client

    @staticmethod
    def progress(obj, status):
        return dict(obj, status=status, completed_at=None, usage=None, output=[])

    def create(self, *, extra_body, extra_headers, stream):
        target = self.answer if stream else self.call
        label = "answer" if stream else "call"
        verb = "lookup" if extra_body.get("q4t_replay_only") else "create"
        name = label + "-" + verb
        assert extra_headers["Idempotency-Key"] == extra_body["metadata"]["job"] + "-" + label
        assert extra_body["stream"] is stream
        target["metadata"] = dict(extra_body["metadata"])
        self.requests.append((name, extra_headers["Idempotency-Key"], deepcopy(extra_body)))
        if self.interrupt == name:
            raise ConnectionResetError("lost reply")
        if not stream:
            return self.progress(target, self.pending) if self.pending else target
        class Events:
            response = SimpleNamespace(status_code=self.answer_status, headers={"content-type": "text/event-stream"})

            def __iter__(stream):
                if self.duplicate_at is not None or self.stream_failure is not None:
                    frames = ["data: " + json.dumps(event) + "\n\n" for event in self.events()]
                    if self.stream_failure is not None:
                        cut, wire = self.stream_failure
                        frames = frames[:cut] + [wire]
                    else:
                        frames[self.duplicate_at] = frames[self.duplicate_at].replace(
                            'data: {', 'data: {"sequence_number":-1,', 1)
                    return stream._decoder.iter_bytes(["".join(frames).encode()])
                return iter(self.events()[:self.cut])

        events = Events()
        if self.duplicate_at is not None or self.stream_failure is not None:
            def decode(chunks):
                for chunk in chunks:
                    for frame in chunk.split(b"\n\n"):
                        if frame:
                            yield json.loads(frame.removeprefix(b"data: "))
            events._decoder = SimpleNamespace(iter_bytes=decode)
        return nullcontext(events)

    def retrieve(self, response_id):
        assert response_id in (self.call["id"], self.answer["id"])
        target = self.call if response_id == self.call["id"] else self.answer
        self.requests.append(("call-get" if target is self.call else "answer-get", response_id))
        return self.progress(target, self.pending) if self.pending else target

    def events(self):
        message = self.answer["output"][0]
        part = message["content"][0]
        item = dict(output_index=0)
        content = dict(item, content_index=0, item_id=message["id"])
        progress = self.progress(self.answer, "in_progress")
        values = [
            ("created", dict(response=progress)),
            ("in_progress", dict(response=progress)),
            ("output_item.added", dict(item, item=dict(message, status="in_progress", content=[]))),
            ("content_part.added", dict(content, part=dict(part, text=""))),
            ("output_text.delta", dict(content, delta=part["text"], logprobs=[])),
            ("output_text.done", dict(content, text=part["text"], logprobs=[])),
            ("content_part.done", dict(content, part=part)),
            ("output_item.done", dict(item, item=message)),
            ("completed", dict(response=self.answer)),
        ]
        return [dict(row, type="response." + name, sequence_number=i)
                for i, (name, row) in enumerate(values)]


class ResponsesRecoveryTests(unittest.TestCase):
    def setUp(self):
        work = store.ROOT / "build"
        work.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(tmp.cleanup)
        self.root = store.local(tmp.name) / "operation"
        self.api = RecordedResponses()
        self.caps = self.api.caps
        read = patch.object(lookup, "_read_revision", wraps=lookup._read_revision)
        self.read = read.start()
        self.addCleanup(read.stop)

    def job(self, **changes):
        return lookup.ResponsesReleaseLookup(self.root, self.api, **dict(self.api.options, **changes))

    def resume(self):
        return self.job().resume(capabilities=self.caps)

    def test_unexpected_user_never_authorizes_a_read_or_recreates_the_call(self):
        self.check_unexpected_field('user', 'user')

    def test_unexpected_cache_key_never_authorizes_a_read_or_recreates_the_call(self):
        self.check_unexpected_field('prompt_cache_key', 'cache key')

    def check_unexpected_field(self, field, reason):
        self.api.call[field] = 'unrelated'
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, reason):
            self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        for name in ('claim', 'result', 'final', 'call-id'):
            self.assertFalse((self.root / name).exists())
        del self.api.call[field]
        proof = self.resume()
        self.assertEqual(proof['publication_revision'], 792)
        self.assertEqual(self.resume(), proof)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests], ['call-create', 'call-lookup', 'answer-create'])
        self.assertEqual(self.api.requests[0][1], self.api.requests[1][1])

    def test_proof_only_never_repairs_a_stream_or_retrieves_by_id(self):
        job = self.job()
        self.api.cut = 4
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            job.start(capabilities=self.caps)
        pin = self.root / "answer-id"
        for options in ({}, {"capabilities": None}):
            before = {p.name: p.read_bytes() for p in self.root.iterdir()}
            with self.assertRaises(lookup.ReleaseLookupError) as failure:
                job.resume(**options)
            self.assertEqual(failure.exception.code, "lookup_no_proof")
            self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, before)
            pin.unlink(missing_ok=True)
        self.assertEqual(len(self.api.requests), 2)
        proof = self.resume()
        self.assertTrue(pin.is_file())
        self.assertEqual(job.resume(), proof)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_proof_only_does_not_publish_a_pending_tip(self):
        job = self.job()
        proof = job.start(capabilities=self.caps)
        tip, pending = self.root / "answer-tip", self.root / "answer-tip.next"
        tip.rename(pending)
        original = pending.read_bytes()
        with self.assertRaises(lookup.UnresolvedRead):
            job.resume()
        self.assertEqual(pending.read_bytes(), original)
        self.assertFalse(tip.exists())
        self.assertEqual(self.resume(), proof)
        self.assertEqual(tip.read_bytes(), original)
        self.assertFalse(pending.exists())
        self.assertEqual(job.resume(), proof)
        self.assertEqual(len(self.api.requests), 2)
        self.read.assert_called_once()

    def test_rotated_call_reply_stops_before_claim_and_reopens_by_key(self):
        old = self.api.api_key
        create = self.api.create

        def rotate(**kw):
            reply = create(**kw)
            self.api.api_key = "another"
            return reply

        with patch.object(self.api, "create", side_effect=rotate):
            with self.assertRaisesRegex(ValueError, "scope changed"):
                self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())
        self.api.api_key = old
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "answer-create"])
        self.read.assert_called_once()

    def test_pending_handoff_checks_identity_after_saving_the_id(self):
        self.api.pending = "queued"
        job = self.job()
        save = lookup._save

        def change_on_pin(path, value):
            save(path, value)
            if path.name == "call-id":
                job.api.project = "other"

        with patch.object(lookup, "_save", side_effect=change_on_pin):
            with self.assertRaisesRegex(ValueError, "scope changed") as failure:
                job.start(capabilities=self.caps)
        self.assertIsNone(failure.exception.__context__)
        self.read.assert_not_called()
        job.api.project = self.api.pending = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-get", "answer-create"])
        self.read.assert_called_once()

    def test_rotation_during_answer_stops_before_first_event(self):
        original = self.api.events

        def events():
            self.api.project = "other"
            return original()

        with patch.object(self.api, "events", side_effect=events):
            with self.assertRaisesRegex(ValueError, "scope changed"):
                self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "answer-id").exists())
        self.assertFalse((self.root / "final").exists())
        self.api.project = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "answer-create", "answer-lookup"])
        self.read.assert_called_once()

    def test_cached_proof_rechecks_original_scope_after_loading(self):
        job = self.job()
        proof = job.start(capabilities=self.caps)
        original = job._proof

        def switch(*args):
            self.api.organization = "other"
            return original(*args)

        with patch.object(job, "_proof", side_effect=switch):
            with self.assertRaisesRegex(ValueError, "scope changed"):
                job.resume(capabilities=None)
        self.api.organization = None
        self.assertEqual(self.resume(), proof)
        self.assertEqual(len(self.api.requests), 2)
        self.read.assert_called_once()

    def test_truncated_answer_prefix_stops_before_get_and_offline_proof(self):
        self.api.cut = 5
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        path = self.root / "answer-events"
        check_clean_cuts(self, path, self.resume, self.api.requests)
        check_version_binding(self, self.resume, self.api.requests)
        self.assertFalse((self.root / "final").exists())
        proof = self.resume()
        self.assertEqual(proof["publication_revision"], 792)
        check_clean_cuts(self, path, self.resume, self.api.requests)
        self.assertEqual(self.resume(), proof)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_item_only_projection_never_authorizes_the_project_read(self):
        for key in ("created_at", "tools"):
            del self.api.call[key]
        with self.assertRaises(ValueError):
            self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())

    def test_changed_tool_echo_stops_before_claim_or_final(self):
        self.api.structured()
        schema = self.api.call["tools"][0].pop("output_schema")
        with self.assertRaisesRegex(ValueError, "client tool declaration"):
            self.job(structured=True).start(capabilities=self.caps)
        self.assertFalse((self.root / "claim").exists())
        self.read.assert_not_called()
        self.api.call["tools"][0]["output_schema"] = schema
        self.api.answer["tools"][0]["strict"] = False
        with self.assertRaisesRegex(ValueError, "client tool declaration"):
            self.job(structured=True).resume(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertFalse((self.root / "answer-id").exists())
        self.assertFalse((self.root / "final").exists())
        self.api.answer["tools"][0]["strict"] = True
        self.assertEqual(self.job(structured=True).resume(capabilities=self.caps)["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "answer-create", "answer-lookup"])
        self.read.assert_called_once()

    def test_structured_query_pins_the_format_across_both_turns(self):
        self.api.structured()
        self.api.interrupt = "call-create"
        with self.assertRaises(ConnectionResetError):
            self.job(structured=True).start(capabilities=self.caps)
        with self.assertRaisesRegex(ValueError, "unrelated Responses operation"):
            self.resume()
        self.read.assert_not_called()
        self.api.interrupt = "answer-create"
        with self.assertRaises(ConnectionResetError):
            self.job(structured=True).resume(capabilities=self.caps)
        self.api.cut = 5
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(structured=True).resume(capabilities=self.caps)
        with self.assertRaisesRegex(ValueError, "unrelated Responses operation"):
            self.resume()
        proof = self.job(structured=True).resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.job(structured=True).resume(capabilities=None), proof)
        with self.assertRaises(ValueError):
            self.resume()
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "answer-create", "answer-lookup", "answer-get"])
        first, _, answer, _, _ = self.api.requests
        schema = first[2]["tools"][0]["output_schema"]
        self.assertNotIn("text", first[2])
        self.assertEqual(schema, self.api.call["tools"][0]["output_schema"])
        self.assertEqual(answer[2]["text"]["format"], self.api.answer["text"]["format"])
        self.assertEqual(json.loads(answer[2]["input"][0]["output"]), {"publication_revision": 792})

    def test_structured_answer_is_separate_from_plain_and_legacy_queries(self):
        for bad in (1, None, "true", {}):
            with self.assertRaises(ValueError):
                self.job(structured=bad)
        self.assertFalse(self.root.exists())
        for version in ("responses-release-v1", "responses-release-v2", "responses-release-v3"):
            intent = self.job()._expected("a" * 32, version)
            lookup._begin(self.root, intent)
            with self.assertRaises(ValueError):
                self.job(structured=True).resume(capabilities=self.caps)
            (self.root / "intent").unlink()
            self.root.rmdir()
        self.assertFalse(self.api.requests)
        self.read.assert_not_called()

    def test_wrong_structured_revision_cannot_be_corrected_by_changing_history(self):
        self.api.structured('{"publication_revision": 791}')
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.job(structured=True).start(capabilities=self.caps)
        self.api.structured()
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(structured=True).resume(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_structured_lookup_rejects_ambiguous_or_unrelated_json(self):
        for index, text in enumerate((
                '{"publication_revision":792.00000000000000001}',
                '{"publication_revision":791,"publication_revision":792}',
                '{"publication_revision":true}', '{"publication_revision":"792"}',
                '{"publication_revision":792,"extra":1}', '792')):
            with self.subTest(text=text):
                self.root = self.root.with_name(f"invalid-{index}")
                self.api.structured(text)
                with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                    self.job(structured=True).start(capabilities=self.caps)
                self.assertFalse((self.root / "final").exists())

    def test_structured_answer_cannot_hide_a_commentary_refusal(self):
        self.api.structured()
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(structured=True).start(capabilities=self.caps)
        rows = self.api.answer["output"]
        rows.insert(0, dict(type="message", id="msg_note", role="assistant", status="completed",
                            phase="commentary", content=[dict(type="refusal", refusal="Declined")]))
        with self.assertRaisesRegex(ValueError, "pinned publication") as denied:
            self.job(structured=True).resume(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(denied.exception), "lookup_refused")
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_structured_recovery_takes_only_the_last_message(self):
        self.api.structured()
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(structured=True).start(capabilities=self.caps)
        rows = self.api.answer["output"]
        rows[0]["phase"] = "final_answer"
        note = dict(deepcopy(rows[0]), id="msg_interim", phase="commentary")
        note["content"][0]["text"] = '{"publication_revision": 791}'
        rows.insert(0, note)
        proof = self.job(structured=True).resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.read.assert_called_once()

    def test_structured_recovery_rejects_a_changed_echo_before_proving(self):
        self.api.structured()
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(structured=True).start(capabilities=self.caps)
        self.api.answer["text"]["format"]["strict"] = False
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(structured=True).resume(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_refusal_never_authorizes_a_read_on_create_or_lookup(self):
        note = dict(type="message", id="msg_extra", role="assistant", status="completed",
                    content=[dict(type="refusal", refusal="Declined")])
        self.api.call["output"].insert(0, note)
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "client action"):
            self.job().start(capabilities=self.caps)
        note["phase"] = "commentary"
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "client action"):
            self.resume()
        self.read.assert_not_called()
        for name in ("call-id", "claim", "result", "final"):
            self.assertFalse((self.root / name).exists())
        note["content"] = [dict(type="output_text", text="Checking")]
        self.api.call["output_text"] = "Checking"
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "call-lookup", "answer-create"])
        self.read.assert_called_once()

    def test_valid_terminal_without_dispatch_cannot_become_a_tool_after_lookup(self):
        parent = self.root
        for kind in ("refusal", "incomplete", "failed", "cancelled"):
            with self.subTest(kind=kind):
                self.root = parent.with_name(kind)
                self.api = RecordedResponses()
                self.api.interrupt = "call-create"
                with self.assertRaises(ConnectionResetError):
                    self.job().start(capabilities=self.caps)
                self.api.interrupt = None
                good = self.api.call
                self.api.call = without_tool(good, kind)
                code = "lookup_refused" if kind == "refusal" else "lookup_no_call"
                for _ in range(2):
                    with self.assertRaises(lookup.ReleaseLookupError) as err:
                        self.resume()
                    self.assertEqual(err.exception.code, code)
                    self.api.call = good
                self.assertEqual([r[0] for r in self.api.requests], ["call-create", "call-lookup"])
                for name in ("claim", "final", "answer-id"):
                    self.assertFalse((self.root / name).exists())
                for path in self.root.iterdir():
                    self.assertNotIn(b"private reason", path.read_bytes())
                self.read.assert_not_called()

    def test_invalid_first_terminal_leaves_original_key_usable(self):
        good = self.api.call
        broken = without_tool(good, "cancelled")
        del broken["output"]
        bad_message = dict(type="message", status="incomplete", id="msg_one")
        bad_reasoning = dict(type="reasoning", status="completed", id="rs_one")
        for i, row in enumerate([broken] + [dict(broken, output=value) for value in (
                None, {}, [None], [{}], [bad_message], [bad_reasoning],
                [dict(bad_message, type="other")], [dict(bad_message, type="function_call")])]):
            self.api.call = row
            with self.assertRaises(ValueError):
                (self.job().resume if i else self.job().start)(capabilities=self.caps)
            files = {p.name: p.read_bytes() for p in self.root.iterdir()}
            if i == 0:
                self.assertEqual(set(files), {"intent", "poll-key", "call-poll-history"})
                initial = files
            self.assertEqual(files, initial)
            self.read.assert_not_called()
        self.api.call = good
        self.assertEqual(self.resume()["publication_revision"], 792)
        keys = {r[1] for r in self.api.requests[:-1]}
        self.assertEqual(len(keys), 1)
        self.read.assert_called_once()

    def test_incomplete_call_preserves_partial_arguments_without_dispatch(self):
        good = self.api.call
        partial = dict(good["output"][0], arguments="{", status="incomplete")
        self.api.call = dict(without_tool(good, "incomplete"), incomplete_details={}, output=[partial])
        with self.assertRaises(lookup.ReleaseLookupError) as err:
            self.job().start(capabilities=self.caps)
        self.assertEqual(err.exception.code, "lookup_no_call")
        self.api.call = good
        with self.assertRaises(lookup.ReleaseLookupError) as again:
            self.resume()
        self.assertEqual(again.exception.code, "lookup_no_call")
        self.assertEqual(len(self.api.requests), 1)
        self.read.assert_not_called()

    def test_torn_first_turn_decision_and_missing_halves_keep_operation_unresolved(self):
        self.api.call = without_tool(self.api.call, "refusal")
        save = lookup._save

        def interrupt(path, data):
            if path.name == "call-end":
                raise OSError("interrupted")
            save(path, data)

        with patch.object(lookup, "_save", interrupt), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        result = self.root / "result"
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        save(self.root / "call-end", dict(result=store.digest(lookup._load(result))))
        result.unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.assertEqual(len(self.api.requests), 1)
        self.read.assert_not_called()

    def test_pending_call_get_cannot_authorize_a_read_with_a_final_answer(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        self.api.pending = None
        self.api.call["output"].append(dict(
            type="message", id="msg_last", role="assistant", status="completed",
            phase="final_answer", content=[dict(type="output_text", text="792")]))
        self.api.call["output_text"] = "792"
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "client action"):
            self.resume()
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "call-get"])
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())

    def test_correct_number_after_a_refusal_cannot_prove_the_revision(self):
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        rows = self.api.answer["output"]
        rows.insert(0, dict(type="message", id="msg_note", role="assistant", status="completed",
                            phase="commentary", content=[dict(type="refusal", refusal="Declined")]))
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.resume()
        del rows[0]
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "answer-create", "answer-get", "answer-get"])

    def test_invalid_call_headers_do_not_authorize_a_project_read(self):
        self.api.call_status = 206
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create"])
        self.read.assert_not_called()
        self.assertFalse((self.root / "call-id").exists())

    def test_invalid_answer_headers_do_not_advance_the_cursor(self):
        self.api.answer_status = 202
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertFalse((self.root / "answer-id").exists())
        self.api.answer_status = 200
        self.resume()
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-lookup"])

    def test_ambiguous_first_event_uses_original_answer_key(self):
        self.api.duplicate_at = 0
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "answer-id").exists())
        self.api.duplicate_at = None
        self.resume()
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-lookup"])
        self.assertEqual(self.api.requests[1][1], self.api.requests[2][1])

    def test_legacy_service_error_reopens_only_the_original_answer(self):
        diagnostic = dict(message="private note", code="lookup_refused")
        wire = ('event: message\r\ndata: {"\\u0065rror":\r\ndata: ' +
                json.dumps(diagnostic) + ', "response_id":"resp_untrusted"}\r\n\r\n')
        for cut in (0, 5, 9):
            with self.subTest(cut=cut):
                self.root = self.root.with_name("nested-" + str(cut))
                self.api.requests.clear()
                self.read.reset_mock()
                self.api.stream_failure = (cut, wire)
                with self.assertRaises(lookup.responses.ResponseStreamError) as error:
                    self.job().start(capabilities=self.caps)
                exc = error.exception
                self.assertEqual(lookup.release_lookup_error_code(exc), "lookup_remote")
                self.assertEqual(exc.event["error"], diagnostic)
                self.assertEqual(exc.code, "lookup_refused")
                self.assertIsNone(exc.response_id)
                self.assertFalse((self.root / "final").exists())
                self.assertEqual((self.root / "answer-id").exists(), cut > 0)
                self.api.stream_failure = None
                self.assertEqual(self.resume()["response_id"], self.api.answer["id"])
                self.read.assert_called_once()
                self.assertEqual([r[0] for r in self.api.requests],
                                 ["call-create", "answer-create", "answer-get" if cut else "answer-lookup"])
                if not cut:
                    self.assertEqual(self.api.requests[1][1], self.api.requests[2][1])

    def test_damaged_nested_diagnostic_is_not_a_service_decision(self):
        wire = 'data: {"error":{"message":"private note","code":true}}\n\n'
        self.api.stream_failure = (5, wire)
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError) as error:
            self.job().start(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(error.exception), "lookup_invalid")
        self.assertFalse((self.root / "final").exists())
        self.assertEqual(self.resume()["response_id"], self.api.answer["id"])
        self.read.assert_called_once()

    def test_ambiguous_delta_recovers_only_by_confirmed_id(self):
        self.api.duplicate_at = 4
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "answer-id").is_file())
        proof = self.resume()
        self.assertEqual(proof["response_id"], self.api.answer["id"])
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])

    def test_beta_intent_rejects_cross_entry_before_sending(self):
        for value in (None, 0, 1, "true", {}):
            with self.assertRaises(ValueError):
                self.job(beta=value).start(capabilities=self.caps)
        self.assertFalse(self.root.exists())
        beta = self.job(beta=True)
        intent = beta._expected("a" * 32)
        lookup._begin(self.root, intent)
        with self.assertRaises(ValueError):
            self.resume()
        for selector in (False, True, "beta=false", None):
            changed = dict(intent, selector=selector)
            if selector is None:
                del changed["selector"]
            (self.root / "intent").unlink()
            lookup._save(self.root / "intent", changed)
            for job in (self.job(), beta):
                with self.assertRaises(ValueError):
                    job.resume(capabilities=self.caps)
        self.assertEqual(self.api.requests, [])
        self.read.assert_not_called()

    def test_beta_rejects_default_and_legacy_operations(self):
        for version in ("responses-release-v1", "responses-release-v2", "responses-release-v3"):
            intent = self.job()._expected("b" * 32, version)
            self.assertNotIn("selector", intent)
            if not self.root.exists():
                lookup._begin(self.root, intent)
            else:
                (self.root / "intent").unlink()
                lookup._save(self.root / "intent", intent)
            with self.assertRaises(ValueError):
                self.job(beta=True).resume(capabilities=self.caps)
        self.assertEqual(self.api.requests, [])
        self.read.assert_not_called()

    def require_beta_routes(self):
        original = self.api.with_options
        routes = []

        def fallback(**kwargs):
            client = original(**kwargs)
            api = client.responses

            def routed(method):
                def send(*args, **opts):
                    self.assertEqual(opts.pop("extra_query"), {"beta": "true"})
                    self.assertNotIn("beta", opts.get("extra_body", {}))
                    routes.append(method)
                    return getattr(api, method)(*args, **opts)
                return send

            client.responses = SimpleNamespace(create=routed("create"), retrieve=routed("retrieve"))
            return client

        self.api.with_options = fallback
        return routes

    def test_beta_lost_receipts_polling_and_cut_answer(self):
        routes = self.require_beta_routes()
        self.api.interrupt = "call-create"
        with self.assertRaises(ConnectionResetError):
            self.job(beta=True).start(capabilities=self.caps)
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job(beta=True).resume(capabilities=self.caps)
        self.read.assert_not_called()
        self.api.pending = None
        self.api.interrupt = "answer-create"
        with self.assertRaises(ConnectionResetError):
            self.job(beta=True).resume(capabilities=self.caps)
        self.api.cut = 5
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job(beta=True).resume(capabilities=self.caps)
        proof = self.job(beta=True).resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(proof, self.job(beta=True).resume(capabilities=None))
        self.check_offline_revision_type(self.job(beta=True), proof)
        with self.assertRaises(ValueError):
            self.resume()
        self.assertEqual(routes, ["create", "create", "retrieve", "create", "create", "retrieve"])
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "call-get",
                          "answer-create", "answer-lookup", "answer-get"])
        self.read.assert_called_once()

    def test_poll_call_changes_stop_before_read_and_keep_the_last_progress(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        self.api.pending = "in_progress"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        files = {p: p.read_bytes() for p in self.root.iterdir()}
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        initial = self.api.call["created_at"]
        for stage, timestamp in (("queued", initial), ("in_progress", initial + 1),
                                 (None, initial + 1), (None, None)):
            self.api.pending, self.api.call["created_at"] = stage, timestamp
            with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                self.resume()
            self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
            self.read.assert_not_called()
        self.api.call["created_at"] = initial
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create"] + ["call-get"] * 7 + ["answer-create"])

    def test_call_progress_survives_a_cut_before_id_and_rejects_a_foreign_key(self):
        self.api.pending = "in_progress"
        save = lookup._save

        def cut(path, value):
            if path.name == "call-id":
                raise InterruptedError("exit before id publication")
            save(path, value)

        with patch.object(lookup, "_save", cut), self.assertRaises(InterruptedError):
            self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "call-id").exists())
        key = self.root / "poll-key"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        original = key.read_bytes()
        for bad in (b"short", bytes(32)):
            key.write_bytes(bad)
            with self.assertRaises(lookup.UnresolvedRead):
                self.resume()
            self.assertEqual(len(self.api.requests), 1)
            self.read.assert_not_called()
        key.write_bytes(original)
        self.api.pending = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "call-get", "answer-create"])
        self.read.assert_called_once()

    def test_answer_get_reconciles_progress_with_the_stream_before_handoff(self):
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        files = {p: p.read_bytes() for p in self.root.iterdir()}
        original = self.api.answer["created_at"]
        for status, timestamp in (("queued", original), ("in_progress", original + 1)):
            self.api.pending, self.api.answer["created_at"] = status, timestamp
            with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                self.resume()
            self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
        self.api.answer["created_at"] = original
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        self.api.pending = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "answer-create"] + ["answer-get"] * 4)

    def test_sparse_answer_stream_does_not_erase_identity_from_pending_get(self):
        self.api.cut = 2
        events = self.api.events

        def sparse():
            frames = [deepcopy(event) for event in events()]
            for event in frames[:2]:
                del event["response"]["created_at"]
            return frames

        with patch.object(self.api, "events", side_effect=sparse), self.assertRaises(
                lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "answer-id").exists())
        self.api.pending = "in_progress"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        self.api.pending = None
        self.api.answer["created_at"] += 1
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertFalse((self.root / "final").exists())
        self.api.answer["created_at"] -= 1
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def test_pending_tip_recovers_and_proof_checks_both_complete_poll_journals(self):
        self.api.pending = "in_progress"
        with patch.object(lookup._PollHistory, "_publish", side_effect=InterruptedError), self.assertRaises(
                InterruptedError):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "call-poll-tip.next").exists())
        files = {p: p.read_bytes() for p in self.root.iterdir()}
        with self.assertRaises(lookup.ReleaseLookupError):
            self.job().resume()
        self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
        self.api.pending, self.api.cut = None, 4
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertFalse((self.root / "call-poll-tip.next").exists())
        self.api.pending = "in_progress"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        self.api.pending = None
        proof = self.resume()
        count = len(self.api.requests)
        for turn in ("call", "answer"):
            path = self.root / (turn + "-poll-history")
            check_clean_cuts(self, path, self.resume, self.api.requests)
            tip = self.root / (turn + "-poll-tip")
            original = path.read_bytes()
            tip.rename(self.root / "removed")
            path.write_bytes(original[:32])
            with self.assertRaises(lookup.UnresolvedRead):
                self.job().resume()
            path.write_bytes(original)
            (self.root / "removed").rename(tip)
        self.assertEqual(self.job().resume(), proof)
        self.assertEqual(len(self.api.requests), count)
        self.read.assert_called_once()

    def check_local_journal_conflict(self):
        files = {p.name: store.digest(p.read_bytes().hex()) for p in self.root.iterdir()}
        count = len(self.api.requests)
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.assertEqual(len(self.api.requests), count)
        self.assertEqual(files, {p.name: store.digest(p.read_bytes().hex()) for p in self.root.iterdir()})

    def test_old_staged_poll_cannot_overwrite_a_newer_tip(self):
        self.api.pending = "queued"
        with patch.object(lookup._PollHistory, "_publish", side_effect=OSError), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        history = self.root / "call-poll-history"
        pending = self.root / "call-poll-tip.next"
        queued, staged = history.read_bytes(), pending.read_bytes()
        self.api.pending = "in_progress"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        current = history.read_bytes()
        history.write_bytes(queued)
        store.write_new(pending, staged)
        self.api.pending = "queued"
        self.check_local_journal_conflict()
        self.read.assert_not_called()
        history.write_bytes(current)
        pending.unlink()
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.api.pending = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def test_appended_second_poll_requires_the_exact_first_tip(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        self.api.pending = "in_progress"
        with patch.object(lookup._PollHistory, "_publish", side_effect=OSError), self.assertRaises(OSError):
            self.resume()
        tip = self.root / "call-poll-tip"
        original = tip.read_bytes()
        tip.unlink()
        self.check_local_journal_conflict()
        store.write_new(tip, (self.root / "call-poll-tip.next").read_bytes())
        self.check_local_journal_conflict()
        self.read.assert_not_called()
        tip.write_bytes(original)
        self.api.pending = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def check_staged_answer_poll(self, boundary, conflict):
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.api.pending = "in_progress"
        with patch.object(lookup._PollHistory, boundary, side_effect=OSError), self.assertRaises(OSError):
            self.resume()
        path = self.root / ("answer-events" if conflict == "events" else "answer-history")
        original = path.read_bytes()
        path.unlink()
        if conflict == "events":
            log = lookup._AnswerEvents(self.root, lookup._load(self.root / "result")["answer"],
                                       lookup._RESPONSES_FORMAT)
            log.create()
            for row in self.api.events()[:2]:
                event = deepcopy(row)
                event["response"]["created_at"] += 1
                log.record(store.encode(event))
        self.api.pending = None
        self.check_local_journal_conflict()
        path.unlink(missing_ok=True)
        store.write_new(path, original)
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def test_staged_answer_poll_checks_history_before_append(self):
        self.check_staged_answer_poll("_append", "history")

    def test_staged_answer_poll_checks_history_before_publish(self):
        self.check_staged_answer_poll("_publish", "history")

    def test_staged_answer_poll_checks_stream_before_append(self):
        self.check_staged_answer_poll("_append", "events")

    def test_staged_answer_poll_checks_stream_before_publish(self):
        self.check_staged_answer_poll("_publish", "events")

    def test_pending_reservation_recovers_before_append_without_another_create(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        self.api.pending = "in_progress"
        with patch.object(lookup._PollHistory, "_append", side_effect=OSError), self.assertRaises(OSError):
            self.resume()
        staged = self.root / "call-poll-tip.next"
        raw = staged.read_bytes()
        self.api.pending = "queued"
        row = lookup._load(staged)
        staged.unlink()
        lookup._save(staged, dict(row, digest="0" * 64))
        files = {p: p.read_bytes() for p in self.root.iterdir()}
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
        self.assertEqual(len(self.api.requests), 2)
        staged.write_bytes(raw)
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertFalse(staged.exists())
        self.read.assert_not_called()
        self.api.pending = None
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-get", "call-get", "call-get", "answer-create"])

    def test_v6_pending_directory_keeps_its_original_layout_and_proof(self):
        intent = self.job()._expected("b" * 32, "responses-release-v6")
        lookup._begin(self.root, intent)
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        self.api.pending = None
        proof = self.resume()
        self.assertEqual(self.job().resume(), proof)
        self.assertFalse(any("poll" in p.name for p in self.root.iterdir()))
        self.assertNotIn("poll", lookup._load(self.root / "final"))
        self.read.assert_called_once()

    def test_pending_lookup_id_then_answer_cut_and_local_proof(self):
        self.api.interrupt = "call-create"
        with self.assertRaises(ConnectionResetError):
            self.job().start(capabilities=self.caps)
        for state in ("queued", "in_progress"):
            self.api.pending = state
            with self.assertRaises(lookup.responses.ResponsePending) as exc:
                self.resume()
            self.assertEqual(exc.exception.response_id, self.api.call["id"])
            self.read.assert_not_called()
        self.api.pending = None
        self.api.cut = 5
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertTrue((self.root / "answer-id").is_file())
        self.api.pending = "in_progress"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.resume()
        self.api.pending = None
        proof = self.resume()
        self.assertEqual(proof["response_id"], self.api.answer["id"])
        self.assertEqual(proof["previous_response_id"], self.api.call["id"])
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.job().resume(capabilities=None), proof)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "call-get", "call-get",
                          "answer-create", "answer-get", "answer-get"])
        for path in self.root.iterdir():
            self.assertNotIn(self.api.api_key.encode(), path.read_bytes())

    def test_both_sends_ambiguous_preserve_bodies_and_keys(self):
        for name, start in (("call-create", True), ("answer-create", False)):
            self.api.interrupt = name
            job = self.job()
            with self.assertRaises(ConnectionResetError):
                (job.start if start else job.resume)(capabilities=self.caps)
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "answer-create", "answer-lookup"])
        for i in (0, 2):
            one, two = self.api.requests[i:i+2]
            self.assertEqual(one[1], two[1])
            self.assertEqual(dict(one[2], q4t_replay_only=True), two[2])

    def test_unsupported_capabilities_and_credential_scope(self):
        with self.assertRaises(ValueError):
            self.job().start(capabilities={})
        self.assertFalse(self.root.exists())
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        for change in (dict(tenant="beta"), dict(sha256="0" * 64), dict(model="other")):
            with self.assertRaises(ValueError):
                self.job(**change).resume(capabilities=self.caps)
        for field in ("base_url", "api_key"):
            with patch.object(self.api, field, "other"), self.assertRaises(ValueError):
                self.resume()
        with store.lock(self.root / "intent"), self.assertRaises(BlockingIOError):
            self.resume()
        with self.assertRaises(FileExistsError):
            self.job().start(capabilities=self.caps)
        self.assertEqual(len(self.api.requests), 1)
        self.read.assert_not_called()

    def test_default_query_stops_before_initial_or_recovery_post(self):
        self.api.default_query = {"beta": "true"}
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError,
                                    "Unexpected SDK query"):
            self.job().start(capabilities=self.caps)
        self.assertFalse(self.root.exists())
        lookup._begin(self.root, self.job()._expected("a" * 32))
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError,
                                    "Unexpected SDK query"):
            self.resume()
        self.assertEqual(self.api.requests, [])
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())

    def test_reader_without_single_request_support_stops_before_creation(self):
        def retries_only(api):
            return api.with_options(max_retries=0)

        for helper in (None, retries_only):
            with self.subTest(helper=helper), patch.multiple(
                    lookup.responses, _recovery_client=helper, _response_api=None):
                with self.assertRaisesRegex(ValueError, "same source checkout"):
                    self.job().start(capabilities=self.caps)
        for missing in ("_message_phase", "_dispatch_answer", "_check_client_tool_echo",
                        "_stream_diagnostic", "_RecoveryDecoder", "_RecoveryRecords"):
            with patch.object(lookup.responses, missing, None):
                with self.assertRaisesRegex(ValueError, "same source checkout"):
                    self.job().start(capabilities=self.caps)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.api.requests, [])
        self.read.assert_not_called()

    def check_offline_revision_type(self, job, proof):
        path = self.root / "final"
        receipt = lookup._load(path)
        path.rename(self.root / "original-final")
        receipt["answer"]["publication_revision"] = float(proof["publication_revision"])
        lookup._save(path, receipt)
        with self.assertRaises(lookup.ReleaseLookupError) as error:
            job.resume(capabilities=None)
        self.assertEqual(error.exception.code, "lookup_invalid")
        (self.root / "original-final").replace(path)
        self.assertEqual(job.resume(capabilities=None), proof)

    def test_checked_result_and_typed_final_precede_any_answer_recovery(self):
        proof = self.job().start(capabilities=self.caps)
        self.check_offline_revision_type(self.job(), proof)
        path = self.root / "result"
        saved = lookup._load(path)
        path.rename(self.root / "original-result")
        for source in (None, dict(saved["source"], citation="[other:L4-L6]")):
            with self.subTest(source=source):
                lookup._save(path, dict(saved, source=source))
                with self.assertRaises(lookup.ReleaseLookupError):
                    self.resume()
                path.unlink()
        (self.root / "original-result").replace(path)
        self.assertEqual(self.resume(), proof)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create"])
        self.read.assert_called_once()

    def test_answer_poll_id_may_be_missing_but_must_not_be_invalid(self):
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        pin = self.root / "answer-id"
        original = lookup._load(pin)
        pin.rename(self.root / "original")
        for value in (None, False, 1, "", "bad", "resp_" + "z" * 124, [], {}):
            with self.subTest(value=value):
                lookup._save(pin, dict(original, id=value))
                files = {p: p.read_bytes() for p in self.root.iterdir()}
                with self.assertRaises(lookup.ReleaseLookupError) as error:
                    self.resume()
                self.assertEqual(error.exception.code, "lookup_invalid")
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, files)
                pin.unlink()
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create"])
        self.assertFalse((self.root / "final").exists())
        proof = self.resume()
        self.assertEqual(proof, self.resume())
        self.assertEqual(lookup._load(pin), original)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_invalid_answer_id_preserves_interrupted_history_commit(self):
        with patch.object(lookup._AnswerHistory, "_publish", side_effect=OSError), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "answer-tip.next").exists())
        pin = self.root / "answer-id"
        original = lookup._load(pin)
        pin.rename(self.root / "original")
        for value, error in ((None, lookup.ReleaseLookupError),
                             ("resp_other", lookup.responses.ResponseStreamProtocolError)):
            with self.subTest(value=value):
                lookup._save(pin, dict(original, id=value))
                files = {p: p.read_bytes() for p in self.root.iterdir()}
                with self.assertRaises(error):
                    self.resume()
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, files)
                self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create"])
                pin.unlink()
        (self.root / "original").replace(pin)
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertFalse((self.root / "answer-tip.next").exists())
        self.read.assert_called_once()

    def test_creation_disagrees_with_history_before_repair_or_offline_proof(self):
        with patch.object(lookup._AnswerHistory, "_publish", side_effect=OSError), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        (self.root / "answer-id").rename(self.root / "original-id")
        path = self.root / "answer-events"
        original = path.read_bytes()
        path.unlink()
        log = lookup._AnswerEvents(self.root, lookup._load(self.root / "result")["answer"],
                                   lookup._RESPONSES_FORMAT)
        log.create()
        event = self.api.events()[0]
        event["response"]["id"] = "resp_other"
        log.record(store.encode(event))
        other = path.read_bytes()
        for finished in (False, True):
            with self.subTest(finished=finished):
                path.write_bytes(other)
                files = {p: p.read_bytes() for p in self.root.iterdir()}
                error = lookup.responses.ResponseStreamProtocolError if finished else lookup.UnresolvedRead
                with self.assertRaises(error):
                    self.resume()
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, files)
                path.write_bytes(original)
                self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_claim_keeps_first_poll_binding_during_recovery_and_offline(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        self.api.pending = None
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        pin = self.root / "call-id"
        original = lookup._load(pin)
        for finished in (False, True):
            for change in (dict(id="resp_other"), dict(operation="a" * 64), dict(extra=1)):
                pin.rename(self.root / "original")
                lookup._save(pin, dict(original, **change))
                files = {p: p.read_bytes() for p in self.root.iterdir()}
                before = list(self.api.requests)
                with self.assertRaises(lookup.UnresolvedRead):
                    self.resume()
                self.assertEqual(self.api.requests, before)
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, files)
                self.assertEqual((self.root / "final").exists(), finished)
                (self.root / "original").replace(pin)
            self.assertEqual(self.resume()["previous_response_id"], original["id"])
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "call-get", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_unrelated_polling_record_and_unknown_read(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job().start(capabilities=self.caps)
        path = self.root / "call-id"
        path.rename(self.root / "original")
        lookup._save(path, dict(operation="foreign", id=self.api.call["id"]))
        with self.assertRaises(ValueError):
            self.resume()
        self.assertEqual(len(self.api.requests), 1)
        (self.root / "original").replace(path)
        self.api.pending = None
        self.read.side_effect = OSError("lost tool result")
        with self.assertRaises(OSError):
            self.resume()
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.read.assert_called_once()
        self.assertEqual(len(self.api.requests), 2)

    def test_only_the_bound_first_turn_can_authorize_a_project_read(self):
        self.api.structured()
        task = self.job(structured=True)
        self.api.interrupt = "call-create"
        with self.assertRaises(ConnectionResetError):
            task.start(capabilities=self.caps)
        self.api.interrupt = None
        initial = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.assertEqual(set(initial), {"intent", "poll-key", "call-poll-history"})
        item, = self.api.call["output"]
        result = dict(type="function_call_output", id="out_other", call_id="other",
                      status="completed", output='{"publication_revision": 1}')
        for output in ([item, result], [result, item]):
            self.api.call["output"] = output
            with self.assertRaises(lookup.responses.ResponseStreamProtocolError) as err:
                task.resume(capabilities=self.caps)
            self.assertEqual(lookup.release_lookup_error_code(err.exception), "lookup_invalid")
            self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir()}, initial)
            self.read.assert_not_called()
        self.api.call["output"] = [item]
        proof = task.resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(task.resume(capabilities=self.caps), proof)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-lookup", "call-lookup", "call-lookup", "answer-create"])

    def test_bad_snapshot_cannot_bind_an_answer_or_start_a_read(self):
        self.api.call["instructions"] = "other"
        with self.assertRaises(ValueError):
            self.job().start(capabilities=self.caps)
        self.read.assert_not_called()
        self.api.call["instructions"] = self.api.requests[0][2]["instructions"]
        original = self.api.events
        def unrelated():
            events = original()
            events[0]["response"]["metadata"] = {}
            return events
        with patch.object(self.api, "events", unrelated), self.assertRaises(ValueError):
            self.resume()
        self.assertFalse((self.root / "answer-id").exists())
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual(self.api.requests[-1][0], "answer-lookup")
        self.read.assert_called_once()

    def test_interim_revision_is_not_a_final_proof(self):
        self.api.answer["output"][0]["phase"] = "commentary"
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.api.answer["output"][0]["phase"] = "final_answer"
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "phase"):
            self.resume()
        self.assertFalse((self.root / "final").exists())
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_interim_and_final_revision_use_one_read(self):
        message = self.api.answer["output"][0]
        message["phase"] = "commentary"
        final = dict(deepcopy(message), id="msg_final", phase="final_answer")
        message["content"][0]["text"] = "791"
        self.api.cut = 5
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.api.answer["output"].append(final)
        proof = self.resume()
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.resume(), proof)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    def test_late_error_cannot_erase_a_verified_terminal(self):
        original = self.api.events
        for kind in ("phase", "failed", "incomplete"):
            with self.subTest(kind=kind):
                self.root = self.root.with_name(kind)
                self.api.requests.clear()
                self.read.reset_mock()

                def changed():
                    rows = [deepcopy(event) for event in original()]
                    end = rows[-1]["response"]
                    if kind == "phase":
                        end["output"][0]["phase"] = "commentary"
                    else:
                        rows[-1]["type"] = "response." + kind
                        end.update(status=kind, completed_at=None)
                        if kind == "failed":
                            end.update(error=dict(code="server_error", message="failure"))
                        else:
                            end.update(incomplete_details=dict(reason="max_output_tokens"))
                    return rows

                self.api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
                with patch.object(self.api, "events", changed), self.assertRaises(
                        lookup.responses.ResponseStreamError):
                    self.job().start(capabilities=self.caps)
                self.assertFalse((self.root / "final").exists())
                saved = (self.root / "answer-history").read_bytes()
                with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "phase or content"):
                    self.resume()
                self.assertEqual((self.root / "answer-history").read_bytes(), saved)
                self.assertFalse((self.root / "final").exists())
                self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
                self.read.assert_called_once()

    def test_terminal_accounting_survives_late_error_and_clean_reopen(self):
        self.api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
        with self.assertRaises(lookup.responses.ResponseStreamError):
            self.job().start(capabilities=self.caps)
        record = self.root / "answer-history"
        saved = record.read_bytes()
        original = deepcopy(self.api.answer)
        usage = original["usage"]
        self.api.answer = dict(original, usage=dict(usage, input_tokens_details=dict(cached_tokens=0)))
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "cache writes"):
            self.resume()
        self.assertEqual(record.read_bytes(), saved)
        for changed in (dict(completed_at=original["completed_at"] + 1),
                        dict(usage=dict(usage, input_tokens=usage["input_tokens"] - 1,
                                        output_tokens=usage["output_tokens"] + 1)),
                        dict(usage=dict(usage, input_tokens_details=dict(cached_tokens=0, cache_write_tokens=1)))):
            self.api.answer = dict(original, **changed)
            with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "terminal details"):
                self.resume()
            self.assertFalse((self.root / "final").exists())
            self.assertEqual(record.read_bytes(), saved)
        self.api.answer = dict(original, completed_at=float(original["completed_at"]))
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create"] + ["answer-get"] * 5)
        self.read.assert_called_once()

    def test_structured_terminal_settings_survive_a_late_error(self):
        self.api.structured()
        self.api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
        job = self.job(structured=True)
        with self.assertRaises(lookup.responses.ResponseStreamError):
            job.start(capabilities=self.caps)
        saved = {p.name: p.read_bytes() for p in self.root.iterdir()}
        original = deepcopy(self.api.answer)
        for key, value in (("user", "another-user"), ("safety_identifier", "other"), ("personality", "friendly"),
                           ("top_p", 0.7), ("service_tier", "priority"), ("truncation", "auto"),
                           ("prompt_cache_key", "another-cache"), ("prompt_cache_retention", "24h"),
                           ("prompt_cache_options", {"mode": "explicit", "ttl": "30m"})):
            with self.subTest(key=key):
                self.api.answer = dict(original, **{key: value})
                # Reject conflicting echoes before comparing the terminal ledger.
                if key in ("user", "safety_identifier", "personality"):
                    reason = f"Response differs from original field: {key}$"
                elif key in ("top_p", "service_tier", "truncation"):
                    reason = f"native default: {key}$"
                else:
                    reason = {"prompt_cache_key": "cache key differs",
                              "prompt_cache_retention": "cache retention differs",
                              "prompt_cache_options": "cache settings differ"}[key]
                with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, reason):
                    job.resume(capabilities=self.caps)
                self.assertEqual(saved, {p.name: p.read_bytes() for p in self.root.iterdir()})
        self.api.answer = dict(original, top_p=1.0, prompt_cache_retention="in-memory")
        proof = job.resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(job.resume(capabilities=None), proof)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create"] + ["answer-get"] * 10)
        self.read.assert_called_once()

    def test_answer_settings_bind_terminal_only_fields_and_do_not_store_identifiers(self):
        self.root.mkdir(mode=0o700)
        reply = dict(self.api.answer, user="private-user", safety_identifier="private-tag")
        history = lookup._AnswerHistory(self.root, {})
        history.create()
        history.observe(reply)
        before = history.path.read_bytes()
        self.assertNotIn(b"private-", before)
        for key, value in (("created_at", reply["created_at"] + 1), ("model", "other"),
                           ("user", None), ("safety_identifier", None), ("top_p", True),
                           ("text", {}), ("tools", [{}]), ("instructions", "other"),
                           ("access_programs", ["unexpected"]), ("q4t_access_program", "other"),
                           ("q4t_audio", {"voice": "changed"})):
            with self.subTest(key=key):
                other = lookup._AnswerHistory(self.root, {})
                other.restore()
                with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "terminal details"):
                    other.observe(dict(reply, **{key: value}))
                self.assertEqual(history.path.read_bytes(), before)

    def test_v5_retains_terminal_accounting_and_its_original_seed(self):
        version = "responses-release-v5"
        lookup._begin(self.root, self.job()._expected("b" * 32, version))
        self.api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
        with self.assertRaises(lookup.responses.ResponseStreamError):
            self.resume()
        saved = lookup._load(self.root / "result")
        record = self.root / "answer-history"
        before = record.read_bytes()
        self.assertEqual(before[:32], bytes.fromhex(store.digest(["answer-history", saved["answer"], version])))
        self.api.answer["completed_at"] += 1
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "terminal details"):
            self.resume()
        self.api.answer["completed_at"] -= 1
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual(record.read_bytes(), before)
        self.read.assert_called_once()

    def test_terminal_history_pins_diagnostics_and_separate_moderation_charges(self):
        self.root.mkdir(mode=0o700)
        for key, previous, changed in (("error", dict(code="server_error", message="first diagnosis"),
                                        dict(code="server_error", message="second diagnosis")),
                                       ("incomplete_details", dict(reason="max_output_tokens"),
                                        dict(reason="content_filter")),
                                       ("moderation", dict(flagged=False), dict(flagged=True)),
                                       ("q4t_moderation_usage", dict(total_tokens=10), dict(total_tokens=11))):
            with self.subTest(key=key):
                root = self.root / key
                root.mkdir(mode=0o700)
                state = {"error": "failed", "incomplete_details": "incomplete"}.get(key, "completed")
                original = dict(self.api.answer, status=state, output=[], **{key: previous})
                saved = lookup._AnswerHistory(root, {})
                saved.create()
                saved.observe(original)
                before = saved.path.read_bytes()
                self.assertNotIn(b"first diagnosis", before)
                reopened = lookup._AnswerHistory(root, {})
                reopened.restore()
                with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "terminal details"):
                    reopened.observe(dict(original, **{key: changed}))
                reopened.observe(original)
                self.assertEqual(saved.path.read_bytes(), before)

    def test_ledger_numeric_views_preserve_cache_and_review_counts(self):
        view = dict(completed_at=20.0, usage=dict(input_tokens_details=dict(cache_write_tokens=1.0)),
                    moderation={"input": {"scores": [1.0, 0.8]}}, q4t_moderation_usage=dict(input_tokens=2.0))
        expected = [20, {"input_tokens_details": {"cache_write_tokens": 1}},
                    {"input": {"scores": [1, 0.8]}}, {"input_tokens": 2}]
        self.assertEqual(store.encode(lookup._answer_ledger(view)), store.encode(expected))
        for value in (True, "1", 1.5):
            changed = dict(view, usage=dict(input_tokens_details=dict(cache_write_tokens=value)))
            self.assertNotEqual(store.encode(lookup._answer_ledger(changed)), store.encode(expected))

    def test_v4_prefix_retains_its_digest_and_checked_event_tail(self):
        version = "responses-release-v4"
        intent = self.job()._expected("a" * 32, version)
        lookup._begin(self.root, intent)
        self.api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
        with self.assertRaises(lookup.responses.ResponseStreamError):
            self.resume()
        saved = lookup._load(self.root / "result")
        history = (self.root / "answer-history").read_bytes()
        self.assertEqual(history[:32], bytes.fromhex(store.digest(["answer-history", saved["answer"]])))
        self.assertEqual(json.loads(history[68:])["prefix"], store.digest(["completed", self.api.answer["output"]]))
        check_clean_cuts(self, self.root / "answer-events", self.resume, self.api.requests)
        self.assertEqual(self.resume()["publication_revision"], 792)
        check_clean_cuts(self, self.root / "answer-events", self.resume, self.api.requests)
        self.assertEqual((self.root / "answer-history").read_bytes(), history)
        self.read.assert_called_once()

    def test_invalid_terminal_before_disconnect_does_not_pin_history(self):
        original = self.api.events

        def malformed():
            events = [deepcopy(event) for event in original()]
            events[-1]["response"]["output"][0]["id"] = "msg_other"
            return events

        self.api.stream_failure = (9, 'data: {"error":{"message":"late","code":"error"}}\n\n')
        with patch.object(self.api, "events", malformed), self.assertRaisesRegex(
                lookup.responses.ResponseStreamProtocolError, "different message"):
            self.job().start(capabilities=self.caps)
        self.assertTrue((self.root / "answer-id").exists())
        self.assertFalse((self.root / "answer-tip").exists())
        self.assertFalse((self.root / "final").exists())
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def test_projected_failures_need_output_details_and_valid_siblings(self):
        original = self.api.events
        omitted = object()
        for i, output in enumerate((omitted, None, [None], [{}], [{"type": "message"}],
                                    [{"type": "other"}], [])):
            with self.subTest(index=i):
                self.root = self.root.with_name(f"projected-{i}")
                self.api.requests.clear()
                self.read.reset_mock()

                def projected():
                    rows = [deepcopy(event) for event in original()]
                    end = rows[-1]["response"]
                    end.update(status="failed", completed_at=None,
                               error=dict(code="server_error", message="failure"))
                    if output is omitted:
                        del end["output"]
                    else:
                        end["output"] = output
                    return [*rows[:2], dict(rows[-1], type="response.failed", sequence_number=2)]

                with patch.object(self.api, "events", projected), self.assertRaises(ValueError) as failure:
                    self.job().start(capabilities=self.caps)
                self.assertEqual(lookup.release_lookup_error_code(failure.exception), "lookup_invalid")
                self.assertEqual((self.root / "answer-tip").exists(), output == [])
                self.assertFalse((self.root / "final").exists())
                if output == []:
                    with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                        self.resume()
                else:
                    self.assertEqual(self.resume()["publication_revision"], 792)
                self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
                self.read.assert_called_once()

    def test_answer_history_rejects_incomplete_diagnostics_and_trailing_items(self):
        for state in ("failed", "incomplete"):
            reply = dict(self.api.answer, status=state, completed_at=None)
            for invalid in (reply, dict(reply, error=None, incomplete_details=None)):
                history = lookup._AnswerHistory(self.root, {})
                with self.assertRaises(lookup.ReleaseLookupError):
                    history.observe(invalid)
            end = without_tool(reply, state)
            item = reply["output"][0]
            for tail in (None, item, {"type": "other", "status": "completed", "id": "alien"}):
                with self.assertRaises(lookup.ReleaseLookupError):
                    history.observe(dict(end, output=[item, tail]))
        self.assertFalse(self.root.exists())

    def test_interrupted_terminal_commit_requires_matching_get(self):
        with patch.object(lookup._AnswerHistory, "_publish", side_effect=OSError), self.assertRaises(OSError):
            self.job().start(capabilities=self.caps)
        pending = self.root / "answer-tip.next"
        self.assertTrue(pending.exists())
        self.assertFalse((self.root / "final").exists())
        self.api.answer["output"][0]["phase"] = "final_answer"
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertFalse(pending.exists())
        self.assertFalse((self.root / "final").exists())
        del self.api.answer["output"][0]["phase"]
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def test_first_explicit_phase_in_terminal_survives_resume(self):
        original = self.api.events

        def terminal_only():
            rows = [deepcopy(row) for row in original()]
            for i in (2, 7):
                rows[i]["item"].pop("phase", None)
            return rows

        item = self.api.answer["output"][0]
        item["phase"] = "commentary"
        with patch.object(self.api, "events", terminal_only), self.assertRaisesRegex(
                ValueError, "pinned publication"):
            self.job().start(capabilities=self.caps)
        item["phase"] = "final_answer"
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "phase"):
            self.resume()
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_lookup_phase_prefix_can_only_grow(self):
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        rows = self.api.answer["output"]
        item = rows[0]
        item["phase"] = "commentary"
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.resume()
        path = self.root / "answer-history"
        initial = path.read_bytes()
        for change in (dict(phase="final_answer"), dict(phase=None), dict(id="msg_other"),
                       dict(agent=dict(agent_name="other")), dict(content=[])):
            rows[0] = dict(item, **change)
            with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                self.resume()
            self.assertFalse((self.root / "final").exists())
        rows[0] = item
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.resume()
        self.assertEqual(path.read_bytes(), initial)
        rows.append(dict(item, id="msg_new", phase="final_answer"))
        proof = self.resume()
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(self.resume(), proof)
        self.assertGreater(path.stat().st_size, len(initial))
        path.write_bytes(initial)
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.read.assert_called_once()

    def test_answer_history_damage_or_missing_file_stops_before_send(self):
        self.api.answer["output"][0]["phase"] = "commentary"
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.job().start(capabilities=self.caps)
        path = self.root / "answer-history"
        history = path.read_bytes()
        path.unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        for bad in (b"", history[:32], history[:-1], history + b"!", b"x" * 32 + history[32:]):
            store.write_new(path, bad)
            with self.assertRaises(lookup.UnresolvedRead):
                self.resume()
            path.unlink()
        store.write_new(path, history)
        (self.root / "answer-tip").unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.assertEqual(len(self.api.requests), 2)
        self.assertFalse((self.root / "final").exists())
        self.read.assert_called_once()

    def test_v2_recovery_preserves_existing_receipts(self):
        old = self.job()
        expected = old._expected
        self.api.cut = 5
        with patch.object(old, "_expected", side_effect=lambda job, version=None:
                          expected(job, "responses-release-v2")):
            with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                old.start(capabilities=self.caps)
        # Simulate a cut under v2 before this reader was installed.
        history = self.root / "answer-history"
        self.assertEqual(history.stat().st_size, 32)
        history.unlink()
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        proof = self.resume()
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(proof, self.resume())
        # A previously completed v2 receipt never acquired a history.
        final = self.root / "final"
        receipt = lookup._load(final)
        del receipt["history"]
        final.unlink()
        lookup._save(final, receipt)
        (self.root / "answer-history").unlink()
        (self.root / "answer-tip").unlink()
        self.assertEqual(self.resume(), proof)
        self.assertFalse((self.root / "answer-history").exists())
        self.assertEqual(len(self.api.requests), 3)
        self.read.assert_called_once()

    def test_wrong_answer_then_changed_parent_never_commit(self):
        part = self.api.answer["output"][0]["content"][0]
        part["text"] = "793"
        with self.assertRaisesRegex(ValueError, "pinned publication"):
            self.job().start(capabilities=self.caps)
        part["text"] = "792"
        self.api.answer["previous_response_id"] = "resp_other"
        with self.assertRaises(ValueError):
            self.resume()
        self.assertFalse((self.root / "final").exists())
        self.api.answer["previous_response_id"] = self.api.call["id"]
        # A different text for the same answer cannot replace the first
        # stream, even if the new text is the correct publication revision.
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.resume()
        self.assertFalse((self.root / "final").exists())
        self.assertEqual(len(self.api.requests), 4)
        self.read.assert_called_once()

    def test_corrupted_proof_is_not_returned_or_reissued(self):
        self.job().start(capabilities=self.caps)
        self.assertEqual(self.resume()["publication_revision"], 792)
        final = self.root / "final"
        data = lookup._load(final)
        for change in (dict(response_id="resp_wrong"), dict(call_id="call_other"),
                       dict(publication_revision=1), dict(previous_response_id="resp_stale")):
            final.unlink()
            lookup._save(final, dict(data, answer=dict(data["answer"], **change)))
            with self.assertRaises(ValueError):
                self.resume()
        (self.root / "final").write_bytes(b"{")
        with self.assertRaises(ValueError):
            self.resume()
        (self.root / "claim").unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        self.assertEqual(len(self.api.requests), 2)
        self.read.assert_called_once()

    def test_received_text_and_item_are_bound_before_retrieval(self):
        for label in ("prefix", "changed", "different-item", "done"):
            with self.subTest(label=label):
                self.root = self.root.with_name(label)
                self.api = RecordedResponses()
                parts = self.api.events
                def events():
                    rows = parts()
                    if label == "different-item":
                        rows[2]["item"]["id"] = "msg_other"
                        return rows[:3]
                    text = "9" if label == "changed" else "7"
                    rows[4]["delta"] = rows[5]["text"] = text
                    return rows[:6 if label == "done" else 5]
                with patch.object(self.api, "events", events), self.assertRaises(
                        lookup.responses.ResponseStreamProtocolError):
                    self.job().start(capabilities=self.caps)
                if label == "prefix":
                    self.assertEqual(self.resume()["publication_revision"], 792)
                else:
                    with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                        self.resume()
                    self.assertFalse((self.root / "final").exists())
                self.assertEqual([r[0] for r in self.api.requests],
                                 ["call-create", "answer-create", "answer-get"])
        self.assertEqual(self.read.call_count, 4)

    def test_synced_creation_survives_exit_before_id_receipt(self):
        original = lookup._save
        def cut(path, value):
            if path.name == "answer-id":
                raise InterruptedError("exit before pin")
            original(path, value)
        with patch.object(lookup, "_save", cut), self.assertRaises(InterruptedError):
            self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "answer-id").exists())
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual(self.api.requests[-1], ("answer-get", self.api.answer["id"]))
        self.assertEqual(len(self.api.requests), 3)
        self.read.assert_called_once()

    def test_missing_damaged_or_oversize_log_stops_before_io(self):
        self.api.cut = 5
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.job().start(capabilities=self.caps)
        record = self.root / "answer-events"
        good = record.read_bytes()
        record.unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.resume()
        for bad in (b"", good[:32], good[:-1], b"z" * 32 + good[32:],
                    good + b"x", b"x" * (store.MAX_WIRE_BYTES + 1)):
            with self.subTest(length=len(bad)):
                store.write_new(record, bad)
                with self.assertRaises(lookup.UnresolvedRead):
                    self.resume()
                record.unlink()
        self.assertEqual(len(self.api.requests), 2)
        store.write_new(record, good)
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.read.assert_called_once()

    def test_v1_known_id_still_resumes_without_inventing_events(self):
        old = self.job()
        expected = old._expected
        self.api.cut = 5
        with patch.object(old, "_expected", side_effect=lambda job, version=None:
                          expected(job, "responses-release-v1")):
            with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
                old.start(capabilities=self.caps)
        self.assertFalse((self.root / "answer-events").exists())
        self.assertEqual(self.resume()["publication_revision"], 792)
        self.assertEqual(len(self.api.requests), 3)
        self.read.assert_called_once()


class ReleaseLookup(unittest.TestCase):
    def setUp(self):
        work = store.ROOT / "build"
        work.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(tmp.cleanup)
        self.root = store.local(tmp.name) / "operation"
        self.scope = "https://test.invalid/v1 | alpha"
        self.path = "docs/evidence/record/issued.json"
        self.digest = hashlib.sha256(b"fixture").hexdigest()
        self.source = dict(source=dict(sha256=self.digest, truncated=False,
                           citation=f"[{self.path}:L4-L6]",
                           text='4:   "publication": {\n5:     "status": "PASS",'
                                '\n6:     "publication_revision": 27,'))
        mock = patch.object(lookup.ProjectRecords, "read", return_value=self.source)
        self.read = mock.start()
        self.addCleanup(mock.stop)
        self.options = dict(scope=self.scope, model="fixture",
                            record=self.path, sha256=self.digest)
        self.first = lookup.prepare(self.root, **self.options)
        self.call = dict(type="function_call", id="fc_1", call_id="call_1",
                         name="read_release_record", arguments="{}", status="completed")
        echo = ("model", "background", "store", "metadata", "temperature",
                "max_output_tokens", "instructions", "reasoning", "tool_choice",
                "parallel_tool_calls", "tools")
        self.resource = dict(object="response", id="resp_one", output=[self.call],
                             status="completed", **{k: deepcopy(self.first["body"][k])
                                                    for k in echo})

    def dispatch(self, resource=None):
        return lookup.answer_request(self.root, scope=self.scope,
                                     resource=self.resource if resource is None else resource)

    def test_manual_intent_checked_before_dispatch_or_lookup(self):
        path = self.root / "intent"
        original = lookup._load(path)
        path.rename(self.root / "before")
        for changes in (dict(version=True), dict(call={}), dict(answer_key=self.first["key"]),
                        dict(call=dict(self.first, key="other")), dict(record="other"),
                        dict(call=dict(self.first, body=dict(self.first["body"], temperature=False)))):
            with self.subTest(fields=list(changes)):
                lookup._save(path, dict(original, **changes))
                for fn in (self.dispatch, lambda: lookup.original(self.root, scope=self.scope)):
                    with self.assertRaises(lookup.ReleaseLookupError) as error:
                        fn()
                    self.assertEqual(error.exception.code, "lookup_invalid")
                path.unlink()
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())
        (self.root / "before").replace(path)
        self.assertTrue(self.dispatch()[2])
        self.read.assert_called_once()

    def test_manual_reuse_checks_result_without_rereading_or_repairing_it(self):
        answer, proof, _ = self.dispatch()
        path = self.root / "result"
        original = lookup._load(path)
        path.rename(self.root / "before")
        item = answer["body"]["input"][0]
        for changes in (dict(source=None), dict(source=dict(proof, sha256="c"*64)),
                        dict(source=dict(proof, citation="[other:L4-L6]")),
                        dict(source=dict(proof, publication_revision=True)),
                        dict(source=dict(proof, publication_revision=27.0)),
                        dict(answer=dict(answer, key=self.first["key"])),
                        *(dict(answer=dict(answer, body=dict(answer["body"], **change))) for change in (
                            dict(input=[dict(item, call_id="other")]), dict(input=[dict(item, output="{}")]),
                            dict(previous_response_id="resp_other"), dict(store=1), dict(stream=1)))):
            with self.subTest(changes=changes):
                lookup._save(path, dict(original, **changes))
                files = {p: p.read_bytes() for p in self.root.iterdir()}
                for fn in (self.dispatch, lambda: lookup.original(self.root, scope=self.scope)):
                    with self.assertRaises(lookup.ReleaseLookupError) as error:
                        fn()
                    self.assertEqual(error.exception.code, "lookup_invalid")
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, files)
                path.unlink()
        (self.root / "before").replace(path)
        self.assertEqual(self.dispatch(), (answer, proof, False))
        self.read.assert_called_once()

    def test_manual_result_keeps_an_independent_digest_and_does_not_downgrade(self):
        answer, source, _ = self.dispatch()
        path, proof = self.root / "result", self.root / "result-proof"
        saved = lookup._load(path)
        path.rename(self.root / "saved")
        saved["source"]["publication_revision"] = 100
        saved["answer"]["body"]["input"][0]["output"] = json.dumps(dict(publication_revision=100))
        for legacy in (False, True):
            if legacy:
                del saved["proof"]
            lookup._save(path, saved)
            for fn in (self.dispatch, lambda: lookup.original(self.root, scope=self.scope)):
                with self.assertRaises(lookup.ReleaseLookupError):
                    fn()
            path.unlink()
        (self.root / "saved").replace(path)
        proof.rename(self.root / "saved-proof")
        with self.assertRaises(lookup.UnresolvedRead):
            self.dispatch()
        (self.root / "saved-proof").replace(proof)
        self.assertEqual(self.dispatch(), (answer, source, False))
        self.read.assert_called_once()

    def test_interrupted_manual_result_publication_is_never_another_read(self):
        save = lookup._save

        def crash(path, row):
            if path.name == "result":
                raise OSError("after binding the result")
            save(path, row)

        with patch.object(lookup, "_save", crash), self.assertRaises(OSError):
            self.dispatch()
        self.assertTrue((self.root / "result-proof").exists())
        for claim in (True, False):
            if not claim:
                (self.root / "claim").rename(self.root / "old-claim")
            files = {p: p.read_bytes() for p in self.root.iterdir()}
            for fn in (self.dispatch, lambda: lookup.original(self.root, scope=self.scope)):
                with self.assertRaises(lookup.UnresolvedRead):
                    fn()
            self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
        self.read.assert_called_once()

    def test_manual_dispatch_checks_the_pinned_operation_before_read_and_reuse(self):
        pin = self.root / "call-id"
        foreign = dict(id="resp_other", operation=store.digest(self.first))
        lookup._save(pin, foreign)
        with self.assertRaises(lookup.UnresolvedRead):
            self.dispatch()
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())
        pin.rename(self.root / "other")
        self.assertTrue(self.dispatch()[2])
        (self.root / "other").rename(pin)
        with self.assertRaises(lookup.UnresolvedRead):
            lookup.original(self.root, scope=self.scope)
        with self.assertRaises(lookup.UnresolvedRead):
            self.dispatch()
        self.read.assert_called_once()

    def test_manual_lookup_rejects_unrelated_results_and_other_agents(self):
        other = dict(agent_name="worker")
        message = dict(type="message", id="msg_intro", role="assistant", status="completed",
                       content=[dict(type="output_text", text="Checking.", annotations=[], logprobs=[])])
        result = dict(type="function_call_output", id="out_extra", call_id="other",
                      output="{}", status="completed")
        for rows in ([self.call, result], [result, self.call], [dict(self.call, agent=other)],
                     [dict(message, agent=other), self.call]):
            # The reader rejects unpaired results and foreign function
            # owners. Only the sibling message reaches local validation.
            error = (lookup.ReleaseLookupError if rows[0]["type"] == "message"
                     else lookup.responses.ResponseStreamProtocolError)
            with self.assertRaises(error) as failed:
                self.dispatch(dict(self.resource, output=rows))
            self.assertEqual(lookup.release_lookup_error_code(failed.exception), "lookup_invalid")
            self.read.assert_not_called()
            self.assertFalse((self.root / "claim").exists())
        reasoning = dict(type="reasoning", id="r", status="completed", summary=[])
        self.assertTrue(self.dispatch(dict(self.resource, output=[reasoning, message, self.call]))[2])
        saved = (self.root / "result").read_bytes()
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            self.dispatch(dict(self.resource, output=[self.call, result]))
        self.assertFalse(self.dispatch()[2])
        self.assertEqual((self.root / "result").read_bytes(), saved)
        self.read.assert_called_once()

    def test_manual_lookup_stops_before_claim_without_the_declared_tool(self):
        reduced = {key: value for key, value in self.resource.items() if key != "tools"}
        for bad in (reduced, dict(reduced, tools=[]),
                    dict(reduced, tools=[dict(self.resource["tools"][0], strict=False)])):
            with self.assertRaises(ValueError):
                self.dispatch(bad)
            self.assertFalse((self.root / "claim").exists())
            self.read.assert_not_called()
        self.assertTrue(self.dispatch()[2])
        self.read.assert_called_once()

    def test_two_independent_keys_and_one_read(self):
        self.assertEqual(lookup.original(self.root, scope=self.scope), self.first)
        with self.assertRaises(FileExistsError):
            lookup.prepare(self.root, **self.options)
        second, proof, executed = self.dispatch()
        self.assertTrue(executed)
        self.assertNotEqual(self.first["key"], second["key"])
        self.assertEqual(proof["sha256"], self.digest)
        self.assertEqual(self.dispatch(), (second, proof, False))
        self.read.assert_called_once_with(dict(path=self.path, start_line=4, line_count=3))
        body = second["body"]
        self.assertTrue(body["stream"])
        self.assertEqual(body["previous_response_id"], "resp_one")
        self.assertEqual(body["input"][0]["call_id"], "call_1")
        self.assertEqual(json.loads(body["input"][0]["output"]), dict(publication_revision=27))

    def test_reduced_failure_cannot_close_manual_lookup(self):
        for kind in ("failed", "incomplete"):
            with self.assertRaises(ValueError):
                self.dispatch(dict(self.resource, status=kind, output=[]))
            self.assertEqual([p.name for p in self.root.iterdir()], ["intent"])
            self.read.assert_not_called()
        self.assertTrue(self.dispatch()[2])
        self.read.assert_called_once()

    def test_manual_handoff_preserves_first_refusal_in_either_order(self):
        denied = without_tool(self.resource, "refusal")
        for fn in (lambda: self.dispatch(denied), self.dispatch,
                   lambda: lookup.original(self.root, scope=self.scope)):
            with self.assertRaises(lookup.ReleaseLookupError) as stopped:
                fn()
            self.assertEqual(stopped.exception.code, "lookup_refused")
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())
        self.root = self.root.with_name("other")
        data = lookup.prepare(self.root, **self.options)
        self.resource["metadata"] = data["body"]["metadata"]
        self.assertTrue(self.dispatch()[2])
        with self.assertRaises(ValueError):
            self.dispatch(without_tool(self.resource, "refusal"))
        self.assertFalse(self.dispatch()[2])
        self.assertFalse((self.root / "call-end").exists())
        self.read.assert_called_once()

    def test_manual_lookup_needs_a_reader_that_checks_conflicting_answers(self):
        other = self.root.with_name("other")
        with patch.object(lookup.responses, "_dispatch_answer", None):
            with self.assertRaisesRegex(ValueError, "same source checkout"):
                lookup.prepare(other, **self.options)
            with self.assertRaisesRegex(ValueError, "same source checkout"):
                self.dispatch()
        self.assertFalse(other.exists())
        self.assertFalse((self.root / "claim").exists())
        self.read.assert_not_called()

    def test_reject_unapproved_tools_and_mismatched_resources(self):
        with self.assertRaises(ValueError):
            lookup.original(self.root, scope="beta")
        with self.assertRaises(ValueError):
            lookup.answer_request(self.root, scope="beta", resource=self.resource)
        for changes in (dict(id="wrong"), dict(model="other"), dict(metadata={}),
                        dict(store=False), dict(background=False), dict(status="queued"),
                        dict(output=[]), dict(output=[self.call, self.call]),
                        dict(output=[dict(self.call, name="read_other")]),
                        dict(output=[dict(self.call, arguments='{"path":"other"}')])):
            with self.subTest(changes=changes), self.assertRaises((ValueError, RuntimeError)):
                self.dispatch(dict(self.resource, **changes))
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())

    def test_identity_bound_even_after_restart(self):
        self.dispatch()
        for other in (dict(self.resource, id="resp_two"),
                      dict(self.resource, output=[dict(self.call, call_id="call_2")]),
                      dict(self.resource, output=[dict(self.call, arguments="{ }")])):
            with self.assertRaises(ValueError):
                self.dispatch(other)
        self.read.assert_called_once()

    def test_missing_or_changed_settings_never_claim_a_read(self):
        for key, wrong in (("temperature", 1), ("max_output_tokens", 129),
                           ("instructions", "different"), ("reasoning", {"effort": "high"})):
            for missing in (True, False):
                resource = dict(self.resource, **{key: wrong})
                if missing:
                    del resource[key]
                with self.subTest(key=key, missing=missing), self.assertRaises(
                        lookup.responses.ResponseStreamProtocolError):
                    self.dispatch(resource)
        self.read.assert_not_called()
        self.assertFalse((self.root / "claim").exists())

    def test_process_exit_during_read(self):
        pid = os.fork()
        if pid == 0:
            try:
                self.read.side_effect = lambda *_: os._exit(43)
                self.dispatch()
            finally:
                os._exit(1)
        self.assertEqual(os.waitpid(pid, 0), (pid, 43 << 8))
        with self.assertRaises(lookup.UnresolvedRead):
            self.dispatch()
        self.read.assert_not_called()

    def test_concurrent_writer(self):
        with store.lock(self.root / "intent"), self.assertRaises(BlockingIOError):
            self.dispatch()
        self.read.assert_not_called()
        self.assertTrue(self.dispatch()[2])

    def test_changed_publication_preserves_claim(self):
        self.source["source"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.dispatch()
        with self.assertRaises(lookup.UnresolvedRead):
            self.dispatch()
        self.read.assert_called_once()

    def test_no_replay_on_corruption_or_lost_claim(self):
        self.dispatch()
        path = self.root / "result"
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"27", b"28"))
        with self.assertRaises(ValueError):
            self.dispatch()
        path.write_bytes(raw)
        (self.root / "claim").unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.dispatch()
        self.read.assert_called_once()

    def test_reject_foreign_result(self):
        self.dispatch()
        other = self.root.parent / "other"
        second = lookup.prepare(other, **self.options)
        resource = deepcopy(self.resource)
        resource["metadata"] = second["body"]["metadata"]
        lookup.answer_request(other, scope=self.scope, resource=resource)
        (self.root / "result").write_bytes((other / "result").read_bytes())
        with self.assertRaises(ValueError):
            self.dispatch()
        self.assertEqual(self.read.call_count, 2)

    def test_no_follow_on_torn_or_aliased_files(self):
        self.dispatch()
        path = self.root / "result"
        path.write_bytes(b"{")
        with self.assertRaises(ValueError):
            self.dispatch()
        path.unlink()
        path.symlink_to(self.root / "intent")
        with self.assertRaises(store.ContractError):
            self.dispatch()
        self.read.assert_called_once()


class AsyncResponsesTests(unittest.IsolatedAsyncioTestCase):
    async def test_damaged_intent_is_invalid_before_sending(self):
        self.api.interrupt = "call-create"
        with self.assertRaises(ConnectionResetError):
            self.job(sync=True).start(capabilities=self.caps)
        damage_receipt(self.root)
        with self.assertRaises(ValueError) as sync:
            self.job(sync=True).resume(capabilities=self.caps)
        with self.assertRaises(ValueError) as asynchronous:
            await self.job().resume_async(capabilities=self.caps)
        for failure in (sync, asynchronous):
            self.assertEqual(lookup.release_lookup_error_code(failure.exception), "lookup_invalid")
        self.assertEqual(len(self.api.requests), 1)
        self.read.assert_not_called()

    def setUp(self):
        ResponsesRecoveryTests.setUp(self)
        self.api.structured()
        self.reached = asyncio.Event()
        self.wait_at = None
        self.closed = False

    def client(self):
        api = self.api

        @asynccontextmanager
        async def stream(data):
            async def frames():
                for i, item in enumerate(data):
                    if self.wait_at == i:
                        self.reached.set()
                        await asyncio.Future()
                    yield item
            try:
                yield frames()
            finally:
                self.closed = True

        def copy(**kwargs):
            client = api.with_options(**kwargs)
            sync = client.request

            async def request(endpoint, options, *args, **kw):
                result = sync(endpoint, options, *args, **kw)
                if kw.get("stream"):
                    with result as events:
                        return stream(list(events))
                if self.wait_at == "json":
                    self.reached.set()
                    await asyncio.Future()
                return result

            client.request = request
            return client

        async def request():
            raise AssertionError("must use a private SDK client")

        return SimpleNamespace(base_url=api.base_url, api_key=api.api_key,
                               request=request, with_options=copy)

    def job(self, *, sync=False, **options):
        return lookup.ResponsesReleaseLookup(
            self.root, self.api if sync else self.client(),
            **dict(self.api.options, structured=True, **options))

    async def test_wrong_driver_fails_before_creating_an_intent(self):
        with self.assertRaises(TypeError):
            self.job().start(capabilities=self.caps)
        with self.assertRaises(TypeError):
            await self.job(sync=True).start_async(capabilities=self.caps)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.api.requests, [])

    async def test_completed_refusal_and_changed_history_are_distinct(self):
        self.api.cut = 2
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError) as invalid:
            await self.job().start_async(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(invalid.exception), "lookup_invalid")
        rows = self.api.answer["output"]
        rows.insert(0, dict(type="message", id="msg_note", role="assistant", status="completed",
                            phase="commentary", content=[dict(type="refusal", refusal="private note")]))
        with self.assertRaises(lookup.ReleaseLookupError) as refused:
            await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(refused.exception.code, "lookup_refused")
        self.assertNotIn("private note", str(refused.exception))
        del rows[0]
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError) as changed:
            await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(lookup.release_lookup_error_code(changed.exception), "lookup_invalid")
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "answer-create", "answer-get", "answer-get"])
        self.read.assert_called_once()
        self.assertFalse((self.root / "final").exists())

    async def test_pending_handoff_checks_identity_after_worker_finishes(self):
        self.api.pending = "queued"
        job = self.job()
        finish = lookup._finish_local

        async def switch(work):
            try:
                return await finish(work)
            except lookup.responses.ResponsePending:
                job.api.organization = "other"
                raise

        with patch.object(lookup, "_finish_local", switch):
            with self.assertRaisesRegex(ValueError, "scope changed") as failure:
                await job.start_async(capabilities=self.caps)
        self.assertIsNone(failure.exception.__context__)
        self.read.assert_not_called()
        self.api.pending = None
        proof = self.job(sync=True).resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-get", "answer-create"])
        self.read.assert_called_once()

    async def test_proof_only_never_uses_a_saved_call_id(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job(sync=True).start(capabilities=self.caps)
        self.api.pending = None
        with self.assertRaises(lookup.ReleaseLookupError) as failure:
            await self.job().resume_async()
        self.assertEqual(failure.exception.code, "lookup_no_proof")
        self.read.assert_not_called()
        self.assertEqual(len(self.api.requests), 1)
        proof = self.job(sync=True).resume(capabilities=self.caps)
        self.assertEqual(await self.job().resume_async(), proof)
        self.read.assert_called_once()
        self.assertEqual([r[0] for r in self.api.requests],
                         ["call-create", "call-get", "answer-create"])

    async def test_pending_sync_handoff_and_offline_proof(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job(sync=True).start(capabilities=self.caps)
        self.api.pending = None
        with self.assertRaises(ValueError):
            await self.job(tenant="wrong").resume_async(capabilities=self.caps)
        proof = await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(proof, self.job(sync=True).resume(capabilities=self.caps))
        pin = self.root / "call-id"
        original = lookup._load(pin)
        pin.rename(self.root / "original")
        lookup._save(pin, dict(original, id="resp_other"))
        with self.assertRaises(lookup.UnresolvedRead):
            await self.job().resume_async(capabilities=self.caps)
        (self.root / "original").replace(pin)
        self.assertEqual(proof, await self.job().resume_async(capabilities=self.caps))
        self.assertTrue(self.closed)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "call-get", "answer-create"])
        self.read.assert_called_once()

    async def test_persisted_beta_progress_protects_sync_to_async_and_back(self):
        routes = ResponsesRecoveryTests.require_beta_routes(self)
        self.api.pending = "in_progress"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job(sync=True, beta=True).start(capabilities=self.caps)
        self.api.pending = None
        self.api.call["created_at"] += 1
        with self.assertRaises(lookup.responses.ResponseStreamProtocolError):
            await self.job(beta=True).resume_async(capabilities=self.caps)
        self.read.assert_not_called()
        self.api.call["created_at"] -= 1
        proof = await self.job(beta=True).resume_async(capabilities=self.caps)
        self.assertEqual(self.job(sync=True, beta=True).resume(), proof)
        self.assertEqual(routes, ["create", "retrieve", "retrieve", "create"])
        self.read.assert_called_once()

    async def test_polled_refusal_is_final_across_async_sync_handoff(self):
        self.api.pending = "queued"
        with self.assertRaises(lookup.responses.ResponsePending):
            self.job(sync=True).start(capabilities=self.caps)
        self.api.pending = None
        good = self.api.call
        self.api.call = without_tool(good, "refusal")
        with self.assertRaises(lookup.ReleaseLookupError) as stopped:
            await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(stopped.exception.code, "lookup_refused")
        self.api.call = good
        with self.assertRaises(lookup.ReleaseLookupError) as reopened:
            self.job(sync=True).resume(capabilities=self.caps)
        self.assertEqual(reopened.exception.code, "lookup_refused")
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "call-get"])
        self.read.assert_not_called()

    async def cancel(self, at):
        self.wait_at = at
        task = asyncio.create_task(self.job().start_async(capabilities=self.caps))
        await asyncio.wait_for(self.reached.wait(), timeout=5)
        with self.assertRaises(BlockingIOError):
            await self.job().resume_async(capabilities=self.caps)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse((self.root / "final").exists())
        self.wait_at = None

    async def test_cancel_before_body_permits_only_original_key_lookup(self):
        await self.cancel("json")
        self.read.assert_not_called()
        proof = await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        create, replay, answer = self.api.requests
        self.assertEqual(replay, ("call-lookup", create[1], dict(create[2], q4t_replay_only=True)))
        self.assertEqual(answer[0], "answer-create")
        self.read.assert_called_once()

    async def test_cancel_after_terminal_checks_the_same_answer_on_sync_resume(self):
        original = self.api.events

        def interrupted():
            rows = [deepcopy(event) for event in original()]
            rows[-1]["type"] = "response.incomplete"
            rows[-1]["response"].update(status="incomplete", completed_at=None,
                                        incomplete_details=dict(reason="max_output_tokens"))
            return [*rows, {}]

        with patch.object(self.api, "events", interrupted):
            await self.cancel(9)
        self.assertTrue(self.closed)
        self.assertTrue((self.root / "answer-tip").exists())
        with self.assertRaisesRegex(lookup.responses.ResponseStreamProtocolError, "phase or content"):
            self.job(sync=True).resume(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    async def test_cancel_in_stream_then_sync_only_gets_pinned_id(self):
        await self.cancel(5)
        self.assertTrue(self.closed)
        path = self.root / "answer-events"
        prefix = path.read_bytes()
        path.write_bytes(prefix[:32 + 36 + int.from_bytes(prefix[32:36], "big")])
        with self.assertRaises(lookup.UnresolvedRead):
            await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(len(self.api.requests), 2)
        path.write_bytes(prefix)
        proof = self.job(sync=True).resume(capabilities=self.caps)
        self.assertEqual(proof["response_id"], self.api.answer["id"])
        self.assertEqual([r[0] for r in self.api.requests], ["call-create", "answer-create", "answer-get"])
        self.read.assert_called_once()

    async def test_scope_cannot_change_between_requests(self):
        job = self.job()
        original = self.read._mock_wraps

        def rotate(intent):
            job.api.api_key = "other"
            return original(intent)

        self.read.side_effect = rotate
        with self.assertRaisesRegex(ValueError, "scope changed"):
            await job.start_async(capabilities=self.caps)
        self.assertEqual([r[0] for r in self.api.requests], ["call-create"])
        self.assertFalse((self.root / "final").exists())

    async def test_overrides_cannot_start_resume_or_obtain_cached_proof(self):
        for cached in (False, True):
            if cached:
                await self.job().start_async(capabilities=self.caps)
            requests = list(self.api.requests)
            for field, value in (
                    ("_custom_headers", {"oPeNaI-prOJect": "other"}),
                    ("_custom_headers", {b"IDEMPOTENCY-Key": "global"}),
                    ("_client", SimpleNamespace(headers={"x-stainless-RETRY-count": "7"})),
                    ("_client", SimpleNamespace(headers={"openai-beta": "other"})),
                    ("_client", SimpleNamespace(auth=object())),
                    ("_workload_identity_auth", object()),
                    ("_api_key_provider", lambda: "other")):
                job = self.job()
                setattr(job.api, field, value)
                with self.assertRaises(ValueError):
                    await (job.resume_async if cached else job.start_async)(capabilities=self.caps)
                self.assertEqual(self.root.exists(), cached)
            self.assertEqual(self.api.requests, requests)

    async def test_cancel_during_read_drains_before_unlock_without_sending_answer(self):
        release = threading.Event()
        loop = asyncio.get_running_loop()
        original = self.read._mock_wraps

        def blocked(intent):
            loop.call_soon_threadsafe(self.reached.set)
            if not release.wait(timeout=5):
                raise TimeoutError
            return original(intent)

        self.read.side_effect = blocked
        task = asyncio.create_task(self.job().start_async(capabilities=self.caps))
        try:
            await asyncio.wait_for(self.reached.wait(), timeout=5)
            for _ in range(2):
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
            with self.assertRaises(BlockingIOError):
                self.job(sync=True).resume(capabilities=self.caps)
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual([r[0] for r in self.api.requests], ["call-create"])
        self.assertTrue((self.root / "result").is_file())
        self.api.interrupt = "answer-lookup"
        with self.assertRaises(ConnectionResetError):
            await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(self.api.requests[-1][0], "answer-lookup")
        self.read.assert_called_once()
        self.assertFalse((self.root / "final").exists())


class AsyncChatTests(unittest.IsolatedAsyncioTestCase):
    async def test_damaged_intent_is_invalid_before_sending(self):
        self.data.interrupt = "tool-first"
        with self.assertRaises(ConnectionResetError):
            self.job(sync=True).start(capabilities=self.caps)
        damage_receipt(self.root)
        with self.assertRaises(ValueError) as sync:
            self.job(sync=True).resume(capabilities=self.caps)
        with self.assertRaises(ValueError) as asynchronous:
            await self.job().resume_async(capabilities=self.caps)
        for failure in (sync, asynchronous):
            self.assertEqual(lookup.release_lookup_error_code(failure.exception), "lookup_invalid")
        self.assertEqual(len(self.data.calls), 1)
        self.assertFalse((self.root / "claim").exists())

    def test_foreign_codes_and_unknown_peer_errors_are_not_local_decisions(self):
        remote = dict(code="lookup_refused", message="private note")
        for error in (lookup.chat_client.RemoteError(409, remote),
                      lookup.responses.ResponsePending("resp_a", "queued"),
                      asyncio.CancelledError(), ValueError("lookup_refused")):
            self.assertIsNone(lookup.release_lookup_error_code(error))
        for error in (lookup.chat_client.RemoteError(200, remote),
                      lookup.responses.ResponseStreamError(remote, "resp_a")):
            self.assertEqual(lookup.release_lookup_error_code(error), "lookup_remote")
            self.assertEqual(error.code, "lookup_refused")
        for code in ("private note", None, ["lookup_refused"]):
            error = lookup._lookup_failure(code)
            self.assertEqual(lookup.release_lookup_error_code(error), "lookup_failed")
            self.assertNotIn("private note", str(error))

    async def test_in_band_service_error_is_not_a_refusal(self):
        remote = dict(code="lookup_refused", message="private note")
        self.data.wire["tool-first"] = "data: " + json.dumps(dict(error=remote)) + "\n\n"
        with self.assertRaises(lookup.ReleaseLookupError) as failure:
            await self.job().start_async(capabilities=self.caps)
        self.assertEqual(failure.exception.code, "lookup_remote")
        self.assertNotIn("private note", str(failure.exception))
        self.assertFalse((self.root / "claim").exists())
        self.assertEqual(len(self.data.calls), 1)
        proof = await self.job().resume_async(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual([name for name, _ in self.data.calls], ["tool-first", "tool-lookup", "answer-first"])
        self.assertEqual(self.data.calls[0][1], self.data.calls[1][1])

    async def test_chat_failure_codes_keep_the_first_answer(self):
        for fault in ("refused", "mismatch", "invalid"):
            with self.subTest(fault=fault):
                self.root = self.root.with_name(fault)
                self.data.calls.clear()
                wire = json.loads(self.data.wire["answer-lookup"])
                message = wire["choices"][0]["message"]
                if fault == "mismatch":
                    message["content"] = "793"
                else:
                    message["refusal"] = "private note"
                    if fault == "invalid":
                        wire["model"] = "other"
                self.data.wire["answer-first"] = json.dumps(wire)
                with self.assertRaises(lookup.ReleaseLookupError) as failure:
                    await self.job().start_async(capabilities=self.caps)
                self.assertEqual(failure.exception.code, "lookup_" + fault)
                self.assertNotIn("private note", str(failure.exception))
                self.assertNotIn(str(self.root), str(failure.exception))
                self.assertFalse((self.root / "final").exists())
                self.assertEqual([row[0] for row in self.data.calls], ["tool-first", "answer-first"])
                if fault != "invalid":
                    with self.assertRaises(lookup.UnresolvedRead) as conflict:
                        await self.job().resume_async(capabilities=self.caps)
                    self.assertEqual(lookup.release_lookup_error_code(conflict.exception), "lookup_unresolved")
                    self.assertEqual(self.data.calls[-1][0], "answer-lookup")
                    self.assertFalse((self.root / "final").exists())

    async def asyncSetUp(self):
        work = store.ROOT / ".q4t-work"
        work.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(tmp.cleanup)
        self.root = store.local(tmp.name) / "operation"
        self.data = RecordedChat()
        self.caps = self.data.caps
        self.pause = asyncio.Event()
        self.fault = None
        self.api = await self.client()

    def response(self, body, key):
        name = ("tool" if body["stream"] else "answer") + (
            "-lookup" if body.get("q4t_replay_only") else "-first")
        self.assertEqual(body, json.loads(self.data.requests[name]["body"]))
        self.assertTrue(key.endswith("-call" if body["stream"] else "-answer"))
        self.data.calls.append((name, key))
        headers = {"content-type": self.data.requests[name]["headers"]["content-type"]}
        if self.fault == "range":
            headers["content-range"] = "bytes 0-100/999"
        if self.fault == "length":
            headers["content-length"] = "2"
        if self.fault == "conflict":
            return 409, headers, self.data.wire["missing"].encode()
        if self.fault in (307, 308):
            headers["location"] = "https://q4t.invalid/v1/chat/completions"
            return self.fault, headers, b""
        return 200, headers, self.data.wire[name].encode()

    async def chunks(self, raw):
        if self.fault == "cut":
            yield b"".join(raw.splitlines(keepends=True)[:2])
            self.pause.set()
            await asyncio.Future()
        if self.fault == "rotate":
            self.api.api_key = "changed"
        if self.fault == "lost" and not raw.startswith(b"data:"):
            raise ConnectionResetError()
        if self.fault == "partial":
            yield raw[:35]
            return
        yield raw[:30]
        yield raw[30:]

    async def client(self):
        version = os.environ.get("Q4T_CHAT_PY_SDK")
        if version:
            import openai
            if version.startswith("3."):
                import httpx2 as httpx
            else:
                import httpx
            self.assertEqual(openai.__version__, version)
            case = self

            class Stream(httpx.AsyncByteStream):
                async def __aiter__(self):
                    async for part in case.chunks(self.data):
                        yield part

            async def send(request):
                self.assertEqual(str(request.url), "https://q4t.invalid/v1/chat/completions")
                self.assertEqual(request.method, "POST")
                self.assertEqual(request.headers["x-stainless-retry-count"], "0")
                self.assertEqual(request.headers["authorization"], "Bearer fixture")
                code, headers, data = self.response(json.loads(request.content),
                                                     request.headers["idempotency-key"])
                stream = Stream()
                stream.data = data
                return httpx.Response(code, headers=headers, stream=stream)

            http = httpx.AsyncClient(transport=httpx.MockTransport(send), follow_redirects=True)
            api = openai.AsyncOpenAI(base_url=self.data.api.base, api_key="fixture", http_client=http)
            self.addAsyncCleanup(api.close)
            return api

        @asynccontextmanager
        async def create(extra_body, extra_headers, **body):
            code, headers, data = self.response(dict(body, **extra_body), extra_headers["Idempotency-Key"])
            yield SimpleNamespace(http_response=None, status_code=code, headers=headers,
                                  iter_bytes=lambda: self.chunks(data))

        async def request(*args):
            raise AssertionError("private transport only")

        def copy(max_retries):
            self.assertEqual(max_retries, 0)
            raw = SimpleNamespace(create=create)
            sdk = SimpleNamespace(completions=SimpleNamespace(with_streaming_response=raw))
            return SimpleNamespace(**vars(self.api), chat=sdk)

        return SimpleNamespace(base_url=self.data.api.base + "/", api_key="fixture",
                               with_options=copy, request=request)

    def job(self, *, sync=False, **options):
        return lookup.ChatReleaseLookup(self.root, self.data.api if sync else self.api,
                                        **dict(self.data.options, **options))

    async def test_chat_proof_only_resumes_without_publishing_pending_files(self):
        self.data.structured()
        sync = self.job(sync=True, structured=True)
        proof = sync.start(capabilities=self.caps)
        job = self.job(structured=True)
        self.assertEqual(await job.resume_async(), proof)
        (self.root / "answer-tip").rename(self.root / "answer-tip.next")
        (self.root / "final").unlink()
        with self.assertRaises(lookup.ReleaseLookupError) as error:
            await job.resume_async()
        self.assertEqual(error.exception.code, "lookup_no_proof")
        self.assertTrue((self.root / "answer-tip.next").is_file())
        self.assertFalse((self.root / "answer-tip").exists())
        self.assertEqual(sync.resume(capabilities=self.caps), proof)
        self.assertEqual(await job.resume_async(), proof)

    async def test_cancel_conflicting_replay_lost_answer_and_offline_proof(self):
        self.data.structured()
        self.fault = "cut"
        job = self.job(structured=True)
        task = asyncio.create_task(job.start_async(capabilities=self.caps))
        try:
            done, _ = await asyncio.wait([task, wait := asyncio.create_task(self.pause.wait())],
                                         timeout=10, return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                await task
            self.assertIn(wait, done)
            with self.assertRaises(BlockingIOError) as busy:
                self.job(sync=True, structured=True).resume(capabilities=self.caps)
            self.assertEqual(lookup.release_lookup_error_code(busy.exception), "lookup_busy")
        finally:
            wait.cancel()
            task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        received = self.root / "received"
        prefix = received.read_bytes()
        self.assertGreater(len(prefix), 32)
        received.write_bytes(prefix[:32])
        with self.assertRaises(lookup.UnresolvedRead):
            await job.resume_async(capabilities=self.caps)
        self.assertFalse((self.root / "claim").exists())
        received.write_bytes(prefix)
        for opts in ({}, dict(structured=True, tenant="other")):
            with self.assertRaises(ValueError):
                await self.job(**opts).resume_async(capabilities=self.caps)
        self.assertEqual(len(self.data.calls), 1)
        original = self.data.wire["tool-lookup"]
        rid = json.loads(original.splitlines()[0][6:])["id"]
        self.data.wire["tool-lookup"] = original.replace(rid, "chatcmpl-auto-" + "a" * 32)
        self.fault = None
        with self.assertRaises(ValueError):
            await job.resume_async(capabilities=self.caps)
        self.assertEqual(received.read_bytes(), prefix)
        self.assertFalse((self.root / "claim").exists())
        self.data.wire["tool-lookup"] = original
        self.fault = "lost"
        with self.assertRaises(ConnectionResetError):
            await job.resume_async(capabilities=self.caps)
        claim = (self.root / "claim").read_bytes()
        self.assertFalse((self.root / "final").exists())
        proof = self.job(sync=True, structured=True).resume(capabilities=self.caps)
        self.assertEqual(proof["publication_revision"], 792)
        self.assertEqual(await job.resume_async(capabilities=None), proof)
        self.assertEqual((self.root / "claim").read_bytes(), claim)
        calls, keys = zip(*self.data.calls)
        self.assertEqual(calls, ("tool-first", "tool-lookup", "tool-lookup", "answer-first", "answer-lookup"))
        self.assertEqual(len(set(keys)), 2)

    async def test_bad_or_incomplete_first_response_requires_original_key(self):
        for fault in ("range", "partial", "length", "conflict", "rotate"):
            with self.subTest(fault=fault):
                self.root = self.root.with_name(fault)
                self.fault = fault
                self.data.calls.clear()
                with self.assertRaisesRegex(Exception, r"invalid release|409|SDK scope changed"):
                    await self.job().start_async(capabilities=self.caps)
                self.assertFalse((self.root / "claim").exists())
                self.assertEqual(len(self.data.calls), 1)
                self.api.api_key = "fixture"
                self.fault = None
                proof = await self.job().resume_async(capabilities=self.caps)
                self.assertEqual(proof["publication_revision"], 792)
                calls, keys = zip(*self.data.calls)
                self.assertEqual(calls, ("tool-first", "tool-lookup", "answer-first"))
                self.assertEqual(keys[0], keys[1])

    async def test_wrong_client_or_ambiguous_scope_fails_before_intent(self):
        with self.assertRaises(TypeError):
            await self.job(sync=True).start_async(capabilities=self.caps)
        self.api.project = "unbound"
        with self.assertRaises(ValueError):
            await self.job().start_async(capabilities=self.caps)
        self.api.project = None
        for name in ("OPENAI-project", "X-Stainless-Retry-Count", b"idempotency-key"):
            self.api._custom_headers = {name: "unbound"}
            with self.assertRaises(ValueError):
                await self.job().start_async(capabilities=self.caps)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.data.calls, [])

    async def test_redirect_or_unresolved_read_never_resubmits(self):
        for status in (307, 308):
            self.root = self.root.with_name(str(status))
            self.data.calls.clear()
            self.fault = status
            with self.assertRaisesRegex(Exception, "invalid release|307|308"):
                await self.job().start_async(capabilities=self.caps)
            self.assertEqual(len(self.data.calls), 1)
            self.assertFalse((self.root / "claim").exists())
        self.fault = "lost"
        with self.assertRaises(ConnectionResetError):
            await self.job().resume_async(capabilities=self.caps)
        (self.root / "result").unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            await self.job().resume_async(capabilities=self.caps)
        self.assertEqual([name for name, _ in self.data.calls], ["tool-first", "tool-lookup", "answer-first"])
