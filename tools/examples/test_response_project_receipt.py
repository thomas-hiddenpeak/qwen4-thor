"""Local interruption and binding contracts for a two-turn project lookup."""
from copy import deepcopy
from email.message import Message
import gzip
import hashlib
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from tools.examples import response_project_receipt as lookup
from tools.project_tasks import store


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

    def test_reject_wrong_revision_and_missing_or_corrupted_receipts(self):
        self.client.wire["answer-first"] = self.client.wire["answer-first"].replace('"792"', '"793"')
        with self.assertRaises(ValueError):
            self.job().start(capabilities=self.caps)
        self.assertFalse((self.root / "final").exists())
        self.assertEqual(self.job().resume(capabilities=self.caps)["publication_revision"], 792)
        (self.root / "final").write_bytes(b"{")
        with self.assertRaises(ValueError):
            self.job().resume(capabilities=self.caps)
        (self.root / "claim").unlink()
        with self.assertRaises(lookup.UnresolvedRead):
            self.job().resume(capabilities=self.caps)
        self.read.assert_called_once()
        self.assertEqual(len(self.client.calls), 3)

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
        self.assertIsNone(capture.read())
        self.read.assert_not_called()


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
        self.resource = dict(object="response", id="resp_one", model="fixture",
                             output=[self.call], status="completed", background=True,
                             store=True, metadata=self.first["body"]["metadata"])

    def dispatch(self, resource=None):
        return lookup.answer_request(self.root, scope=self.scope,
                                     resource=self.resource if resource is None else resource)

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
