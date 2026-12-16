"""Validate real CPU HTTP records and public declarations, without a GPU."""
import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock

from jsonschema import Draft202012Validator
from tools.serve_gateway import gateway
from tools.serve_protocol import build_contract as protocol
from tools.serve_responses.test_contract import errors

ROOT = gateway.ROOT


class PageHeaders(dict):
    def get_list(self, name):
        return self.get(name, [])


def page_client():
    client = Mock()
    call = client.chat.completions.messages.with_raw_response.list
    response = call.return_value.http_response
    response.status_code = 200
    response.headers = PageHeaders({'content-type': ['application/json']})
    return client, call, response


class StoredChatContract(unittest.TestCase):
    def test_optional_write_key_is_limited_to_four_stored_operations(self):
        stored = {'/v1/chat/completions/{completion_id}', '/v1/conversations',
                  '/v1/conversations/{conversation_id}',
                  '/v1/conversations/{conversation_id}/items'}
        for filename in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            paths = json.loads((ROOT / 'docs' / filename).read_bytes())['paths']
            self.assertTrue(stored.issubset(paths))
            for path, operations in paths.items():
                if not path.startswith(('/v1/chat/', '/v1/conversations')):
                    continue
                for method, operation in operations.items():
                    if not isinstance(operation, dict):
                        continue
                    fields = [p for p in operation.get('parameters', [])
                              if p.get('name') == 'Idempotency-Key']
                    expected = method == 'post' and path in stored
                    self.assertEqual(len(fields), int(expected), (method, path))
                    if not expected:
                        continue
                    self.assertEqual(fields[0]['in'], 'header')
                    self.assertFalse(fields[0]['required'])
                    self.assertIn('q4t_replay_only=true', fields[0]['description'])
                    validate = Draft202012Validator(fields[0]['schema'])
                    for valid in ('!+-~', 'client-37', 'a'*255):
                        validate.validate(valid)
                    for invalid in ('', 'a'*256, 'a,b', 'a b', 'a\n', '键'):
                        self.assertFalse(validate.is_valid(invalid))

    def test_receipt_lookup_is_explicit_and_preserves_required_fields(self):
        for name, body in [('conversation_create', {}),
                           ('conversation_update', dict(metadata={})),
                           ('conversation_items_create', dict(items=[])),
                           ('stored_chat_update', dict(metadata=None))]:
            self.assertFalse(errors(body, name), name)
            self.assertFalse(errors(dict(body, q4t_replay_only=True), name), name)
            for invalid in (False, 1, 'true', None, [], {}):
                self.assertTrue(errors(dict(body, q4t_replay_only=invalid), name), name)
            if body:
                self.assertTrue(errors(dict(q4t_replay_only=True), name), name)
        chat = Draft202012Validator(protocol.chat_schema())
        self.assertFalse(chat.is_valid(dict(messages=[dict(role='user', content='x')],
                                            q4t_replay_only=True)))

    def test_creation_and_metadata_bounds_match_native_contract(self):
        schema = protocol.chat_schema()
        Draft202012Validator.check_schema(schema)
        validate = Draft202012Validator(schema)
        prompt = dict(messages=[dict(role='user', content='资料')])
        for options in [dict(store=True, metadata={'资料': '✅'*512}),
                        dict(store=None, metadata=None), dict(store=False)]:
            validate.validate(dict(prompt, **options))
        for options in [dict(store='true'), dict(metadata={'a': 1}),
                        dict(metadata={'a': '✅'*513}),
                        dict(metadata={'✅'*65: 'value'})]:
            self.assertFalse(validate.is_valid(dict(prompt, **options)))
        many = dict(messages=[dict(role='user', content='x')]*4097)
        self.assertTrue(validate.is_valid(many))
        self.assertFalse(validate.is_valid(dict(many, store=True)))
        self.assertFalse(errors(dict(metadata=None), 'stored_chat_update'))
        self.assertTrue(errors({}, 'stored_chat_update'))
        self.assertTrue(errors(dict(metadata={}, store=True), 'stored_chat_update'))

    def test_stored_refusal_has_a_lossless_public_projection(self):
        part = dict(type='refusal', refusal='原始')
        msg = dict(id='chatmsg_1', role='assistant', refusal='field',
                   content=None, content_parts=None, original_content_parts=[part])
        self.assertFalse(errors(msg, 'stored_chat_message'))
        self.assertFalse(errors(dict(msg, name=None), 'stored_chat_message'))
        text = dict(type='text', text='说明')
        self.assertFalse(errors(dict(msg, original_content_parts=[part, part]),
                                'stored_chat_message'))
        self.assertFalse(errors(dict(msg, content='说明', content_parts=[text],
                                     original_content_parts=[part, text, part]),
                                'stored_chat_message'))
        for invalid in (dict(msg, content_parts=[part]),
                        dict(msg, role='user', original_content_parts=[part, text]),
                        dict(msg, original_content_parts=[part, dict(
                            type='image_url', image_url={'url': 'https://example.invalid/image'})]),
                        {k: v for k, v in msg.items() if k != 'content_parts'}):
            self.assertTrue(errors(invalid, 'stored_chat_message'))

    def test_native_parts_are_lossless_and_public_parts_are_typed(self):
        text = dict(text='项目')
        url = 'data:image/png;base64,AA=='
        video = dict(video_frames=[url, url], video_timestamps=[0, 2])
        msg = dict(id='chatmsg_1', role='user', content='项目',
                   original_content_parts=[text, video],
                   content_parts=[dict(type='text', **text)] +
                       [dict(type='image_url', image_url=dict(url=url))] * 2)
        self.assertFalse(errors(msg, 'stored_chat_message'))
        for native in (text, video, dict(type='image_url', image_url=url)):
            self.assertTrue(errors(dict(msg, content_parts=[native]),
                                   'stored_chat_message'))
        self.assertTrue(errors(dict(msg, original_content_parts=[
            dict(type='refusal', refusal='x'), text]), 'stored_chat_message'))

    def test_raw_sdk_page_checks_schema_cursors_and_empty_pages(self):
        from jsonschema import ValidationError
        from tools.serve_chat_storage.python_client import (
            list_stored_messages, stored_messages_validator)

        validator = stored_messages_validator()
        client, call, response = page_client()
        empty = dict(object='list', data=[], first_id=None, last_id=None, has_more=False)
        response.content = json.dumps(empty).encode()
        # Descending reads after the original first message end in an empty page.
        after = 'chatmsg_' + hashlib.sha256(b'chatcmpl_a:0').hexdigest()
        self.assertEqual(list_stored_messages(client, 'chatcmpl_a', validator=validator,
                                              after=after, order='desc'), empty)
        call.assert_called_once_with('chatcmpl_a', after=after, order='desc')
        response.raise_for_status.assert_called_once_with()
        with self.assertRaisesRegex(ValueError, 'cursor outside'):
            list_stored_messages(client, 'chatcmpl_a', validator=validator,
                                 after='chatmsg_b', order='desc')
        for page in (dict(empty, first_id='wrong'), dict(empty, has_more=True)):
            response.content = json.dumps(page).encode()
            with self.assertRaisesRegex(ValueError, 'cursors'):
                list_stored_messages(client, 'chatcmpl_a', validator=validator)
        response.content = json.dumps(dict(empty, data=[dict(role='unknown')])).encode()
        with self.assertRaises(ValidationError):
            list_stored_messages(client, 'chatcmpl_a', validator=validator)

    def test_raw_sdk_page_is_bound_to_requested_positions_and_count(self):
        from tools.serve_chat_storage.python_client import (
            list_stored_messages, stored_messages_validator)

        client, call, response = page_client()
        validator = stored_messages_validator()

        def key(index, owner='chatcmpl_a'):
            return 'chatmsg_' + hashlib.sha256(f'{owner}:{index}'.encode()).hexdigest()

        def read(indices, more, **options):
            rows = [dict(id=key(i), role='user', content='ok', content_parts=None)
                    for i in indices]
            page = dict(object='list', data=rows, first_id=rows[0]['id'] if rows else None,
                        last_id=rows[-1]['id'] if rows else None, has_more=more)
            response.content = json.dumps(page).encode()
            return list_stored_messages(client, 'chatcmpl_a', validator=validator, **options)

        self.assertTrue(read([0, 1], True, limit=2, expected_count=3)['has_more'])
        call.assert_called_once_with('chatcmpl_a', limit=2)
        self.assertEqual(read([2], False, after=key(1), expected_count=3)['last_id'], key(2))
        self.assertEqual(read([1, 0], False, order='desc', after=key(2))['last_id'], key(0))
        self.assertEqual(read([4095], False, after=key(4094), limit=1)['first_id'], key(4095))
        self.assertEqual(read([2, 1], True, extra_query={'order': 'desc', 'limit': 2},
                              expected_count=3)['first_id'], key(2))
        for indices, more, options in (
                ([0], False, dict(expected_count=2)),
                ([1, 0], False, dict(order='desc', expected_count=3)),
                ([2, 1], False, dict(order='desc', limit=2)),
                ([2, 0], True, dict(order='desc', limit=2)),
                ([0], True, dict(limit=2)),
                ([0, 1], False, dict(limit=1)),
                ([0, 1, 1, 3], False, {}),
                ([0, 2, 1, 3], False, {}),
                ([1], False, dict(after=key(0, 'chatcmpl_b'))),
                ([0], False, dict(after=key(0))),
                ([4095], True, dict(after=key(4094), limit=1)),
                ([], False, dict(after=key(1), order='desc'))):
            with self.subTest(indices=indices, options=options), self.assertRaises(ValueError):
                read(indices, more, **options)
        call.reset_mock()
        for completion, count in [('bad/id', 1), ('ok', True), ('ok', -1), ('ok', 4097)]:
            with self.assertRaises(ValueError):
                list_stored_messages(client, completion, validator=validator, expected_count=count)
        call.assert_not_called()

    def test_raw_sdk_page_rejects_ambiguous_fields(self):
        from tools.serve_chat_storage.python_client import (
            list_stored_messages, stored_messages_validator)

        client, _, response = page_client()
        for wire in ('{"has_more":true,"has_more":false}', '{"data":[{"id":"a","id":"b"}]}'):
            response.content = wire.encode()
            with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
                list_stored_messages(client, 'chatcmpl_a', validator=stored_messages_validator())

    def test_raw_sdk_page_requires_full_utf8_json_response(self):
        from tools.serve_chat_storage.python_client import (
            list_stored_messages, stored_messages_validator)

        client, _, response = page_client()
        validator = stored_messages_validator()
        body = json.dumps(dict(object='list', data=[], first_id=None, last_id=None, has_more=False))
        media = 'application/json'
        response.content = body.encode()
        for status, types in ((206, [media]), (202, [media]), (200, []),
                              (200, ['text/html']), (200, [media, media]),
                              (200, [media+'; charset=utf-8, text/html'])):
            response.status_code = status
            response.headers['content-type'] = types
            with self.subTest(status=status, types=types), self.assertRaises(ValueError):
                list_stored_messages(client, 'chatcmpl_a', validator=validator)
        response.headers['content-type'] = ['Application/JSON; charset=UTF-8']
        response.headers['content-range'] = 'bytes 0-10/100'
        with self.assertRaises(ValueError):
            list_stored_messages(client, 'chatcmpl_a', validator=validator)
        del response.headers['content-range']
        self.assertEqual(list_stored_messages(client, 'chatcmpl_a', validator=validator),
                         json.loads(body))
        for payload in (body.encode('utf-16'), body.encode('utf-32'), b'['*2000+b']'*2000,
                        b'{"n":NaN}', b'{"n":1e99999999999999999999999}'):
            response.content = payload
            with self.assertRaises(ValueError):
                list_stored_messages(client, 'chatcmpl_a', validator=validator)

    def test_raw_sdk_page_checks_citations_without_rounding_offsets(self):
        from jsonschema import ValidationError
        from tools.serve_chat_storage.python_client import (
            list_stored_messages, stored_messages_validator)

        client, _, response = page_client()
        validator = stored_messages_validator()
        key = 'chatmsg_' + hashlib.sha256(b'chatcmpl_a:0').hexdigest()
        span = dict(start_index=0, end_index=1, title='x', url='https://example.invalid/')
        row = dict(id=key, role='assistant', content='😀', content_parts=None,
                   annotations=[dict(type='url_citation', url_citation=span)])
        page = dict(object='list', data=[row], first_id=key, last_id=key, has_more=False)
        body = json.dumps(page)
        response.content = body.encode()
        result = list_stored_messages(client, 'chatcmpl_a', validator=validator)
        self.assertEqual(json.dumps(result), body)
        for source, target in (('"end_index": 1', '"end_index": 1.00000000000000000001'),
                               ('"start_index": 0', '"start_index": -1e-600')):
            response.content = body.replace(source, target).encode()
            with self.assertRaises(ValidationError):
                list_stored_messages(client, 'chatcmpl_a', validator=validator)
        response.content = body.replace(r'\ud83d\ude00', r'\ud83d').encode()
        with self.assertRaises(UnicodeError):
            list_stored_messages(client, 'chatcmpl_a', validator=validator)

    def test_actual_sdk_http_resources_match_declared_shapes(self):
        checked = {}
        override = os.environ.get('Q4T_CHAT_STORAGE_WIRE')
        if override:
            paths = sorted(path for root in override.split(os.pathsep)
                           for path in Path(root).rglob('requests.jsonl'))
        else:
            archived = ROOT / 'docs/evidence/serve-chat-storage-20261109'
            paths = [archived / case / 'requests.jsonl' for case in (
                'sdk-01/native/durable', 'sdk-01/native/errors',
                'sdk-01/native/stream', 'sdk-03/native/pagination')]
        self.assertEqual(len(paths), 4)
        for path in paths:
            for line in path.read_text().splitlines():
                row = json.loads(line)
                value = json.loads(row['response'])
                tag = value.get('object')
                name = ('stored_chat' if tag == 'chat.completion' else
                        'stored_chat_deleted' if tag == 'chat.completion.deleted' else
                        'stored_chat_messages' if tag == 'list' and '/messages' in row['target'] else
                        'stored_chat_list' if tag == 'list' else None)
                if name:
                    failures = errors(value, name)
                    self.assertFalse(failures, (str(path), row['target'],
                        [(list(e.absolute_path), e.message[:200]) for e in failures]))
                    checked[name] = checked.get(name, 0) + 1
        self.assertGreater(checked['stored_chat'], 10)
        self.assertGreater(checked['stored_chat_messages'], 4)
        self.assertGreater(checked['stored_chat_list'], 4)
        self.assertEqual(checked['stored_chat_deleted'], 1)
        if destination := os.environ.get('Q4T_TEST_OUTPUT_DIR'):
            out = Path(destination)
            out.mkdir(parents=True, exist_ok=True)
            (out/'wire-shape-counts.json').write_text(json.dumps(checked, indent=2)+'\n')

    def test_optional_nginx_and_formal_application_routes_are_complete(self):
        spec = protocol.openapi()
        expected = {(method.upper(), path) for path, operations in spec['paths'].items()
            if path.startswith(('/v1/chat/completions', '/v1/responses', '/v1/conversations'))
            for method in operations} - {('POST', '/v1/chat/completions')}
        self.assertEqual({(method, path) for method, path, _ in gateway.APPLICATION_ROUTES
            if path.startswith(('/v1/chat/completions', '/v1/responses', '/v1/conversations'))},
            expected)
        self.assertTrue(gateway.validate_routes())
        listing = spec['paths']['/v1/chat/completions']['get']
        metadata = next(p for p in listing['parameters'] if p['name'] == 'metadata')
        self.assertEqual(metadata['style'], 'deepObject')
        self.assertTrue(metadata['explode'])
        update = spec['paths']['/v1/chat/completions/{completion_id}']['post']
        self.assertEqual(update['requestBody']['content']['application/json']['schema']['$ref'],
                         'serve-application-v1.schema.json#/$defs/stored_chat_update')


if __name__ == '__main__':
    unittest.main()
