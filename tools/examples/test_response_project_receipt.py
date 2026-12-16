"""Local interruption and binding contracts for a two-turn project lookup."""
from copy import deepcopy
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from tools.examples import response_project_receipt as lookup
from tools.project_tasks import store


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
