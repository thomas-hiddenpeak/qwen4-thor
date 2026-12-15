"""Public Chat history associations across standalone and OpenAPI schemas."""
import unittest

from jsonschema import Draft202012Validator, ValidationError

from tools.serve_protocol import build_contract, cases
from tools.serve_protocol.check_contract import Validator, load_validators, strict_json


class HistoryAssociation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = build_contract.chat_schema()
        cls.chat = Validator(cls.schema)

    def assert_rejected(self, body, *path):
        with self.assertRaises(ValidationError) as caught:
            self.chat.validate(body)
        self.assertEqual(list(caught.exception.absolute_path), ['messages', *path])

    def test_mixed_ids_are_structural(self):
        body = cases.history()
        calls = body['messages'][1]['tool_calls']
        standard = Draft202012Validator(self.schema)
        for index in (0, 1):
            with self.subTest(index=index):
                call_id = calls[index].pop('id')
                self.assertFalse(standard.is_valid(body))
                calls[index]['id'] = call_id
        self.assertTrue(standard.is_valid(body))

    def test_custom_and_function_can_share_one_batch(self):
        body = cases.history()
        calls = body['messages'][1]['tool_calls']
        calls[0] = dict(type='custom', id='a', custom=dict(name='read', input='a'))
        self.chat.validate(body)
        calls[1]['id'] = 'a'
        self.assert_rejected(body, 1, 'tool_calls', 1, 'id')

    def test_duplicate_missing_foreign_and_extra_results(self):
        for key in ('a', 'unknown', None):
            body = cases.history()
            message = body['messages'][2]
            if key is None:
                del message['tool_call_id']
            else:
                message['tool_call_id'] = key
            with self.subTest(key=key):
                self.assert_rejected(body, 3 if key == 'a' else 2, 'tool_call_id')
        body = cases.history()
        body['messages'].append(dict(role='tool', content='extra'))
        self.assert_rejected(body, 4, 'tool_call_id')
        del body['messages'][3:]
        self.assert_rejected(body, 1, 'tool_calls', 0, 'id')
        body['messages'].append(dict(role='user', content='again'))
        self.assert_rejected(body, 1, 'tool_calls', 0, 'id')

    def test_order_and_ids_are_local_to_one_batch(self):
        body = cases.history()
        body['messages'].extend(cases.history()['messages'][1:])
        self.chat.validate(body)
        del body['messages'][1]
        self.assert_rejected(body, 1, 'tool_call_id')

    def test_native_unlabelled_results_remain_valid(self):
        body = cases.history()
        calls = body['messages'][1]['tool_calls']
        calls.pop()
        del calls[0]['id']
        for message in body['messages'][2:]:
            del message['tool_call_id']
        self.chat.validate(body)
        body['messages'][3]['tool_call_id'] = 'orphan'
        self.assert_rejected(body, 3, 'tool_call_id')

    def test_unlabelled_argument_text_requires_an_object(self):
        for text in ('[]', '{', '{"a":1,"a":2}', '{"a":NaN}', '{"a":"\\ud800"}'):
            with self.subTest(text=text):
                body = cases.history()
                call = body['messages'][1]['tool_calls'][0]
                call['function']['arguments'] = text
                self.chat.validate(body)
                del call['id']
                for form in (call, call['function']):
                    self.assertFalse(self.chat.is_valid(dict(messages=[
                        dict(role='assistant', tool_calls=[form])])))

    def test_native_argument_limits_include_keys_and_keep_exact_numbers(self):
        def valid(text):
            call = dict(name='read', arguments=text)
            return self.chat.is_valid(dict(messages=[dict(role='assistant', tool_calls=[call])]))
        self.assertTrue(valid('{"a":1e100000000000000000000}'))
        for n, expected in ((0, True), (1, False)):
            self.assertEqual(valid('{"a":' + '1' * (16384 + n) + '}'), expected)
            self.assertEqual(valid('{"a":' + '[' * (63 + n) + ']' * (63 + n) + '}'), expected)
            self.assertEqual(valid('{"a":[' + '0,' * (65532 + n) + '0]}'), expected)

    def test_recorded_history_contracts_are_asserted(self):
        prefixes = ('custom-history', 'legacy-history-', 'history-', 'orphan-tool-id')
        rows = [row for row in cases.cases() if row['id'].startswith(prefixes)]
        self.assertTrue(rows)
        for row in rows:
            with self.subTest(case=row['id']):
                self.assertEqual(row['shape_expected'], row['expected'])
                self.assertEqual(self.chat.is_valid(strict_json(row['fixture']['raw'])),
                                 row['expected'])

    def test_legacy_pair_requires_matching_immediate_result(self):
        call = dict(role='assistant', function_call=dict(name='read', arguments='{}'))
        result = dict(role='function', name='read', content=None)
        for empty in ([], None):
            self.chat.validate(dict(messages=[dict(call, tool_calls=empty), result]))
        self.assert_rejected(dict(messages=[call]), 0, 'function_call')
        self.assert_rejected(dict(messages=[result]), 0, 'role')
        self.assert_rejected(dict(messages=[call, dict(result, name='other')]), 1, 'name')
        tool = dict(role='tool', content='extra')
        self.assert_rejected(dict(messages=[call, tool, result]), 1, 'role')
        self.assert_rejected(dict(messages=[call, result, tool]), 2, 'tool_call_id')

    def test_malformed_shapes_are_validation_errors(self):
        for value in (None, [], {}, 1, False):
            with self.subTest(value=value):
                body = cases.history()
                body['messages'][1]['tool_calls'][0]['id'] = value
                self.assertTrue(list(self.chat.iter_errors(body)))
                body = cases.history()
                body['messages'][2]['tool_call_id'] = value
                self.assertTrue(list(self.chat.iter_errors(body)))
                body = cases.history()
                body['messages'][1]['tool_calls'][0] = value
                self.assertTrue(list(self.chat.iter_errors(body)))
                self.assertTrue(list(self.chat.iter_errors(dict(messages=[value]))))

    def test_request_refs_and_standalone_profiles(self):
        routes = load_validators()
        profiles = {'vision': Validator(build_contract.vision_schema()),
                    'profile': Validator(build_contract.message_schema()),
                    'chat': routes['chat'], 'preflight': routes['preflight']}
        for name, validator in profiles.items():
            with self.subTest(profile=name):
                body = cases.history()
                request = dict(request=body) if name == 'preflight' else body
                validator.validate(request)
                body['messages'].pop()
                self.assertFalse(validator.is_valid(request))
