"""Chat history projected through stored pages in the public wire definitions."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator

from tools.serve_chat_storage.build_contract import definitions
from tools.serve_protocol.build_contract import ROOT, sync_stored_chat

DOCS = ROOT / 'docs'
PAGES = DOCS / 'evidence/serve-chat-mixed-history-20261212'
ENDPOINT = '/v1/chat/completions/{completion_id}/messages'


class StoredMessageProjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trace = PAGES / 'http.json.gz'
        proof = json.loads((PAGES / 'change-validation.json').read_bytes())
        digest = proof['artifacts'][str(trace.relative_to(ROOT))]
        if hashlib.sha256(trace.read_bytes()).hexdigest() != digest:
            raise ValueError('unexpected stored history fixture')
        wire = json.loads(gzip.decompress(trace.read_bytes()))
        cls.first, cls.last = [json.loads(row['body']) for row in wire[3:5]]
        cls.document = json.loads((DOCS / 'serve-application-v1.schema.json').read_bytes())
        bundle = json.loads((DOCS / 'serve-openapi-bundle-v1.json').read_bytes())
        response = bundle['paths'][ENDPOINT]['get']['responses']['200']
        cls.validators = {
            'application': Draft202012Validator(dict(cls.document, **{
                '$ref': '#/$defs/stored_chat_messages'})),
            'OpenAPI': Draft202012Validator(dict(components=bundle['components'],
                allOf=[response['content']['application/json']['schema']]))}

    def test_stored_definitions_follow_current_inputs(self):
        for name, shape in definitions().items():
            with self.subTest(definition=name):
                self.assertEqual(self.document['$defs'][name], shape)

    def test_shared_legacy_rule(self):
        source = dict(role='assistant', function_call=dict(name='read', arguments='{}'))
        for name in ('chat_input_message', 'stored_chat_message'):
            validator = Draft202012Validator(dict(self.document, **{'$ref': '#/$defs/' + name}))
            row = source if name == 'chat_input_message' else dict(
                source, id='message_7', content=None, content_parts=None)
            with self.subTest(shape=name):
                validator.validate(row)
                validator.validate(dict(row, tool_calls=None))
                validator.validate(dict(row, tool_calls=[]))
                self.assertFalse(validator.is_valid(dict(
                    row, tool_calls=self.last['data'][1]['tool_calls'])))

    def test_refresh_is_scoped_and_checks_are_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'application.json'
            stale = deepcopy(self.document)
            del stale['$defs']['stored_chat_message']
            path.write_text(json.dumps(stale))
            with self.assertRaisesRegex(ValueError, 'stored_chat_message'):
                sync_stored_chat(path, True)
            self.assertEqual(json.loads(path.read_bytes()), stale)
            sync_stored_chat(path, False)
            self.assertEqual(json.loads(path.read_bytes()), self.document)
            stale['title'] = 'unreviewed local application edit'
            path.write_text(json.dumps(stale))
            with self.assertRaisesRegex(ValueError, 'review application schema'):
                sync_stored_chat(path, False)
            self.assertEqual(json.loads(path.read_bytes()), stale)

    def test_real_pages_and_separated_calls(self):
        first, last = self.first, self.last
        self.assertTrue(first['has_more'])
        self.assertFalse(last['has_more'])
        self.assertEqual([p['type'] for p in first['data'][1]['original_content_parts']],
                         ['text', 'refusal', 'text', 'refusal'])
        calls = last['data'][1]['tool_calls']
        self.assertEqual(calls[0]['id'], last['data'][2]['tool_call_id'])
        # A page may end at a call, or begin at an earlier page's result.
        for name, validate in self.validators.items():
            with self.subTest(document=name):
                validate.validate(first)
                validate.validate(last)
                for row in last['data'][1:3]:
                    validate.validate(dict(last, data=[row], first_id=row['id'],
                                           last_id=row['id'], has_more=True))

    def test_batch_id_rule_is_local_to_the_stored_assistant(self):
        page = deepcopy(self.last)
        calls = page['data'][1]['tool_calls']
        anonymous = dict(type='function', function=dict(name='read_more', arguments='{}'))
        calls.append(anonymous)
        for name, validate in self.validators.items():
            with self.subTest(document=name):
                self.assertFalse(validate.is_valid(page))
                anonymous['id'] = 'another_id'
                validate.validate(page)
                del anonymous['id']
                saved = calls.pop(0)
                validate.validate(page)
                calls.insert(0, saved)
