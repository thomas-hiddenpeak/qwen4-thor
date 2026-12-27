"""Focused tests for publishing approved project titles."""
from collections import UserDict
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from tools.examples.response_project_title import ProjectTitleMismatch, verified_project_title
from tools.serve_responses.stream_client import ResponseStreamProtocolError

DATA = (Path(__file__).resolve().parents[2] / "docs/evidence" /
        "serve-followup-structured-20261222/unit.json")


class ProjectTitleTests(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(DATA.read_bytes())
        self.expected = self.sample.pop("expected")

    def test_checked_title_leaves_all_inputs_intact(self):
        before = deepcopy(self.sample)
        for selector in (None, []):
            self.assertEqual(verified_project_title(**self.sample, retrieval_include=selector),
                             self.expected)
        self.assertEqual(self.sample, before)

    def test_title_and_citation_require_the_original_attribution(self):
        request, reply = self.sample['submitted'], self.sample['reply']
        request.update(user='x', safety_identifier='y', personality='friendly')
        for key in ('user', 'safety_identifier', 'personality'):
            reply[key] = request[key]
        self.assertEqual(verified_project_title(**self.sample), self.expected)
        for key in ('user', 'safety_identifier', 'personality'):
            changed = dict(reply, **{key: 'pragmatic'})
            with self.assertRaisesRegex(ResponseStreamProtocolError, key):
                verified_project_title(**dict(self.sample, reply=changed))

    def test_original_approval_and_reason_must_agree(self):
        for value in (dict(approve=False), dict(approve=1), dict(reason=None), dict(reason="")):
            with self.subTest(value=value), self.assertRaises(ProjectTitleMismatch):
                verified_project_title(**dict(self.sample, review=dict(self.sample["review"], **value)))
        self.sample["review"]["proposal"]["arguments"] = '{"path":"docs/OTHER.md","start_line":1,"line_count":3}'
        with self.assertRaises(ProjectTitleMismatch):
            verified_project_title(**self.sample)

    def test_approval_uses_supplied_sdk_fields(self):
        review = UserDict(self.sample["review"])
        data = review["proposal"]
        obj = SimpleNamespace(**data, model_fields_set=set(data), optional=None)
        review["proposal"] = obj
        self.sample["review"] = review
        self.assertEqual(verified_project_title(**self.sample), self.expected)
        obj.model_fields_set.add("optional")
        with self.assertRaises(ProjectTitleMismatch):
            verified_project_title(**self.sample)
        obj.model_fields_set.remove("optional")
        obj.id = "mcpr_other"
        with self.assertRaises(ProjectTitleMismatch):
            verified_project_title(**self.sample)

    def test_record_version_and_nested_boundaries(self):
        record = self.sample["record"]
        for field, value in (("sha256", "0" * 64), ("start_line", True), ("truncated", True)):
            copy = dict(record, source=dict(record["source"], **{field: value}))
            with self.subTest(field=field), self.assertRaises(ProjectTitleMismatch):
                verified_project_title(**dict(self.sample, record=copy))
        call = self.sample["reply"]["output"][0]
        call["output"] = '{"isError":true,' + call["output"][1:]
        with self.assertRaises(ProjectTitleMismatch):
            verified_project_title(**self.sample)

    def test_wrong_title_is_valid_json_but_cannot_be_published(self):
        content = self.sample["reply"]["output"][-1]["content"]
        content[0]["text"] = json.dumps(dict(self.expected, title="unrelated"))
        with self.assertRaises(ProjectTitleMismatch):
            verified_project_title(**self.sample)
        content[:] = [dict(type="refusal", refusal="No data")]
        self.assertIsNone(verified_project_title(**self.sample))
