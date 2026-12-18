"""Keep public conversation projections and both standalone readers together."""
import json
import unittest

from tools.serve_responses import receipt_shapes as shapes
from tools.serve_responses.stream_client import _CONVERSATION_SHAPES, _conversation_shape


class ReceiptShapeTest(unittest.TestCase):
    def test_sdk_conversation_members(self):
        fixture = shapes.SCHEMA.parents[1]/'tests/fixtures/responses_items/sdk_vectors.json'
        seen = set()
        for vector in json.loads(fixture.read_bytes())['vectors']:
            if vector['shape'] != 'conversation_item':
                continue
            item = vector['input']
            kind = item.get('type') if isinstance(item, dict) else None
            if vector['accepted']:
                seen.add(kind)
                # The stored public view adds these aliases to SDK input.
                if kind == 'local_shell_call_output':
                    item.setdefault('call_id', item['id'])
                if kind == 'mcp_approval_response':
                    item.setdefault('request_id', item['approval_request_id'])
            valid = kind in _CONVERSATION_SHAPES and _conversation_shape(item, _CONVERSATION_SHAPES[kind])
            self.assertIs(valid, vector['accepted'], vector['name'])
        self.assertEqual(seen, _CONVERSATION_SHAPES.keys())

    def test_unknown_or_recursive_rules_block_generation(self):
        for rule in ({'oneOf': []}, {'$ref': '#/$defs/variant'},
                     {'pattern': 'unreviewed'}, {'$ref': 'external.json'}):
            defs = {
                'conversation_item': {'allOf': [{'$ref': '#/$defs/root'},
                                                {'$ref': '#/$defs/public_history_item'}]},
                'root': {'anyOf': [{'$ref': '#/$defs/variant'}]},
                'variant': {'type': 'object', 'properties': {'type': {'$ref': '#/$defs/tag'}, 'value': rule}},
                'tag': {'const': 'sample'},
            }
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                shapes.graph(defs)

    def test_numeric_siblings_and_annotation_locations(self):
        annotation = dict(type='file_citation', index=0, filename='notes.md', file_id='f')
        token = dict(token='A', logprob=-0.5, bytes=[0, 255], top_logprobs=[])
        def valid(mark, score):
            part = dict(type='output_text', text='A', annotations=[mark], logprobs=[score])
            item = dict(id='m', type='message', role='assistant', status='completed', content=[part])
            return _conversation_shape(item, _CONVERSATION_SHAPES['message'])
        self.assertTrue(valid(annotation, token))
        for change in (dict(index=-1), dict(index=True), dict(index=0.5), dict(file_id='')):
            self.assertFalse(valid(dict(annotation, **change), token))
        for change in (dict(logprob=1), dict(logprob='0'), dict(bytes=[256]), dict(bytes=[True])):
            self.assertFalse(valid(annotation, dict(token, **change)))

    def test_declared_tools_and_user_defined_parameters_are_distinct(self):
        def valid(tool):
            row = dict(id='d', type='additional_tools', role='developer', tools=[tool])
            return _conversation_shape(row, _CONVERSATION_SHAPES['additional_tools'])
        public = dict(type='function', name='find', strict=False,
                      parameters={'properties': {'constructor': {'type': 'integer'}}})
        self.assertTrue(valid(public))
        self.assertFalse(valid(dict(public, constructor=1)))
        tool = dict(type='web_search', search_content_types=['image'],
                    image_settings=dict(max_results=128))
        self.assertTrue(valid(tool))
        for diff in (dict(search_content_types=['text']), dict(search_content_types=['image','image']),
                     dict(image_settings=dict(max_results=129)), dict(image_settings=dict(max_results=True)),
                     dict(filters=dict(allowed_domains=['bad/domain']))):
            self.assertFalse(valid(dict(tool, **diff)))


if __name__ == '__main__':
    unittest.main()
