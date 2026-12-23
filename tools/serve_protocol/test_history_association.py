"""Public Chat history associations across standalone and OpenAPI schemas."""
from decimal import Decimal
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

    def test_sdk_json_numbers_keep_exact_constraints_and_ordinary_types(self):
        text = '[1,0.125,1.00000000000000001,-1e-600,1e600]'
        values = strict_json(text, native_numbers=True)
        self.assertIs(type(values[0]), int)
        self.assertIs(type(values[1]), float)
        self.assertEqual(values[2:], [Decimal('1.00000000000000001'),
                                      Decimal('-1e-600'), Decimal('1e600')])
        self.assertTrue(all(type(v) is Decimal for v in strict_json(text)))
        self.assertEqual(strict_json(text, argument_text=True),
                         ['1', '0.125', '1.00000000000000001', '-1e-600', '1e600'])

    def test_visual_sources_are_checked_before_fetch_or_decode(self):
        check = Validator(build_contract.vision_schema())
        routes = load_validators()
        def request(part):
            return dict(messages=[dict(role='user', content=[part])])

        url = 'https://example.invalid/' + '图'*2722 + 'xx'
        self.assertEqual(len(url.encode()), 8192)
        for source in (url, 'data:image/webp;base64,UklGRg==', 'UklGRg==', 'YQ=='):
            check.validate(request(dict(type='image_url', image_url=dict(url=source))))
        for source in ('a', 'YQ', 'AB==', 'data:image/jpeg;base64,', url+'1',
                       'https:///', 'https://user@example.invalid/path', 'https://x/a b'):
            body = request(dict(type='image_url', image_url=dict(url=source)))
            with self.subTest(source=source[:30]):
                error = next(check.iter_errors(body))
                self.assertEqual(list(error.absolute_path), ['messages', 0, 'content', 0, 'image_url'])
                self.assertFalse(routes['chat'].is_valid(body))
                self.assertFalse(routes['preflight'].is_valid(dict(request=body)))
        for source in ('https://example.invalid/1.png', 'data:image/webp;base64,UklGRg==', 'UklGRg==', 'b'):
            body = request(dict(video_frames=['YQ==', dict(url=source)]))
            error = next(check.iter_errors(body))
            self.assertEqual(list(error.absolute_path),
                             ['messages', 0, 'content', 0, 'video_frames', 1])

    def test_only_text_can_infer_type_with_cache_breakpoint(self):
        check = Draft202012Validator(build_contract.vision_schema())
        def valid(**part):
            return check.is_valid(dict(messages=[dict(role='user', content=[part])]))

        marker = dict(prompt_cache_breakpoint=dict(mode='explicit', ttl='30m'))
        self.assertTrue(valid(text='hello', **marker))
        for kind, value in [('image_url', 'YQ=='), ('video_frames', ['YQ==', 'Yg=='])]:
            source = {kind: value}
            self.assertTrue(valid(**source))
            self.assertFalse(valid(**source, **marker))
            self.assertTrue(valid(type=kind, **source, **marker))

    def test_frame_timeline_matches_native_double_and_count(self):
        schema = build_contract.vision_schema()
        vision = Validator(schema)
        video = dict(video_frames=['YQ==', 'Yg=='])
        body = dict(messages=[dict(role='user', content=[video])])
        vision.validate(body)
        for times in ([0, 86400], [-0.0, 0.1], [1, 1.0000000000000002],
                      strict_json('[5e-324,86399.999999999999]')):
            video['video_timestamps'] = times
            vision.validate(body)
        for times in ([0, 1, 2], [1, 0], [0, -0.0], [1, 1], [False, 1], [1, float('nan')],
                      strict_json('[1,1.00000000000000001]'), strict_json('[1e-600,1]'),
                      strict_json('[0,86400.000000000001]'), None):
            video['video_timestamps'] = times
            with self.subTest(times=times):
                self.assertFalse(vision.is_valid(body))
        video['video_timestamps'] = [0, 0]
        self.assertFalse(Draft202012Validator(schema).is_valid(body))

    def test_visual_limit_is_per_request_before_frame_expansion(self):
        routes = load_validators()
        image = dict(image_url='YQ==')
        video = dict(type='video_frames', video_frames=['YQ=='] * 32, video_timestamps=list(range(32)))
        body = dict(messages=[dict(role='user', content=[image] * 7),
                              dict(role='user', content=[video])])
        for name, wrap in [('chat', lambda x: x), ('preflight', lambda x: dict(request=x))]:
            with self.subTest(route=name):
                routes[name].validate(wrap(body))
                overflow = dict(body, messages=body['messages'] + [dict(role='user', content=[image])])
                self.assertFalse(routes[name].is_valid(wrap(overflow)))
                backwards = dict(video, video_timestamps=list(reversed(range(32))))
                self.assertFalse(routes[name].is_valid(wrap(dict(messages=[dict(role='user', content=[backwards])]))))

    def test_credentials_match_cancel_and_both_generation_paths(self):
        routes = load_validators()
        credentials = dict(request_id='user_12-A', cancel_token='f' * 64)
        for route in ('chat', 'completion', 'cancel', 'preflight'):
            def wrap(pair):
                if route == 'cancel':
                    return pair
                if route == 'completion':
                    return dict(pair, prompt='q', model='registered')
                body = dict(pair, messages=[dict(role='user', content='q')])
                return dict(request=body) if route == 'preflight' else body
            validator = routes[route]
            validator.validate(wrap(credentials))
            for key, value in [('request_id', 'id\n'), ('request_id', 'cmpl-auto-a'),
                               ('request_id', 'chatcmpl-auto-a'), ('cancel_token', 'a' * 64 + '\n')]:
                with self.subTest(route=route, field=key, value=value):
                    self.assertFalse(validator.is_valid(wrap({**credentials, key: value})))

    def test_final_lf_in_control_fields_is_not_a_string_boundary(self):
        body = dict(messages=[dict(role='user', content='ordinary\n')])
        self.chat.validate(dict(body, model='测' * 85, logit_bias={'12': 0}))
        self.assertFalse(self.chat.is_valid(dict(body, model='测' * 86)))
        for change in [dict(model='alias\n'), dict(session_id='f' * 64 + '\n'),
                       dict(prefix_cache_scope='e' * 64 + '\n'), dict(logit_bias={'12\n': 0}),
                       dict(tools=[cases.tool('read\n')]), dict(functions=[dict(name='read\n')])]:
            with self.subTest(change=change):
                request = dict(body, **change)
                self.assertFalse(self.chat.is_valid(request))
                self.assertFalse(Draft202012Validator(self.schema).is_valid(request))
        msg = dict(role='assistant', content='answer\n', tool_calls=[
            dict(function=dict(name='read', arguments='{}\n'))])
        history = dict(messages=body['messages'] + [msg])
        self.chat.validate(history)
        msg['tool_calls'][0]['function']['name'] += '\n'
        self.assertFalse(self.chat.is_valid(history))

    def test_companion_compares_both_reasoning_strings_exactly(self):
        msg = dict(role='assistant', content='answer', reasoning='é')
        body = dict(messages=[dict(role='user', content='question'), msg])
        for other in (None, 'é'):
            msg['reasoning_content'] = other
            self.chat.validate(body)
        for other in ('', 'e\u0301', 'é '):
            msg['reasoning_content'] = other
            self.assertTrue(Draft202012Validator(self.schema).is_valid(body))
            self.assert_rejected(body, 1, 'reasoning')
        msg['reasoning'] = None
        self.chat.validate(body)

    def test_companion_checks_the_original_code_points_and_citation_index(self):
        span = dict(start_index=0, end_index=4, title='文档', url='https://example.invalid/')
        msg = dict(role='assistant', refusal='ignored', content=[
            dict(text=' e\u0301'), dict(type='refusal', refusal='😀')],
            annotations=[dict(type='url_citation', url_citation=dict(span)),
                         dict(type='url_citation', url_citation=span)])
        body = dict(messages=[msg])
        for start, end in ((0, 4), (4, 4), (1, strict_json('4.0'))):
            span.update(start_index=start, end_index=end)
            self.chat.validate(body)
        for start, end, field in ((0, 5, 'end_index'), (5, 5, 'start_index'), (4, 3, 'end_index')):
            span.update(start_index=start, end_index=end)
            self.assert_rejected(body, 0, 'annotations', 1, 'url_citation', field)
        for invalid in (True, -1, strict_json('3.00000000000000001'), None, [], {}):
            span.update(start_index=0, end_index=invalid)
            self.assertTrue(list(self.chat.iter_errors(body)))

    def test_history_checks_through_both_referenced_routes(self):
        routes = load_validators()
        message = dict(role='assistant', content='😀', annotations=[
            dict(type='url_citation', url_citation=dict(start_index=0, end_index=1,
                 url='https://example.invalid/', title='doc'))])
        request = dict(messages=[message])
        for name, value in [('chat', request), ('preflight', dict(request=request))]:
            with self.subTest(route=name):
                message['annotations'][0]['url_citation']['end_index'] = 1
                routes[name].validate(value)
                message['annotations'][0]['url_citation']['end_index'] = 2
                self.assertFalse(routes[name].is_valid(value))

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

    def test_reused_template_requests_follow_current_message_rules(self):
        prior = {row['id'].removeprefix('reused-shape-'): row for row in cases.cases()
                 if row['id'].startswith('reused-shape-')}
        for name in ('mixed-system-first', 'mixed-developer-first', 'repeated-system',
                     'repeated-developer', 'late-system', 'late-developer',
                     'user-name', 'empty-name', 'tool-name', 'developer-media',
                     'unknown-role', 'unknown-instruction-part'):
            expected = name not in ('developer-media', 'unknown-role', 'unknown-instruction-part')
            with self.subTest(request=name):
                self.assertEqual(prior[name]['expected'], expected)
                self.assertEqual(prior[name]['shape_expected'], expected)
                self.assertEqual(self.chat.is_valid(strict_json(prior[name]['fixture']['raw'])), expected)

    def test_recorded_history_contracts_are_asserted(self):
        prefixes = ('custom-history', 'legacy-history-', 'history-', 'orphan-tool-id', 'reason-alias-')
        rows = [row for row in cases.cases() if row['id'].startswith(prefixes)]
        self.assertTrue(rows)
        for row in rows:
            with self.subTest(case=row['id']):
                self.assertEqual(row['shape_expected'], row['expected'])
                self.assertEqual(self.chat.is_valid(strict_json(row['fixture']['raw'])),
                                 row['expected'])

    def test_missing_and_null_history_through_both_routes(self):
        routes = load_validators()
        rows = {r['id']: r for r in cases.cases()}
        for role in ('system', 'developer', 'user', 'assistant', 'tool'):
            for state in ('missing', 'null', 'empty-parts', 'number'):
                name = f'message-content-{role}-{state}'
                expected = role == 'assistant' and state == 'null'
                with self.subTest(case=name):
                    row = rows[name]
                    body = strict_json(row['fixture']['raw'])
                    self.assertEqual(row['expected'], expected)
                    self.assertEqual(row['shape_expected'], expected)
                    self.assertEqual(routes['chat'].is_valid(body), expected)
                    self.assertEqual(routes['preflight'].is_valid(dict(request=body)), expected)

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

    def test_partial_history_only_opens_the_two_outer_batches(self):
        from tools.serve_protocol.check_contract import tool_history_errors

        call = dict(role='assistant', tool_calls=[dict(id='a'), dict(id='b')])
        a, b = (dict(role='tool', tool_call_id=k) for k in 'ab')
        user = dict(role='user')
        rows = [user, call, b, a, user, call, a, b]
        for start in range(len(rows)):
            for end in range(start + 1, len(rows) + 1):
                errors = tool_history_errors(rows[start:end], earlier=start > 0, later=len(rows) - end)
                self.assertEqual(list(errors), [], (start, end))
        for broken in ([call, b, b], [call, a, user], [a, user, a], [a, a]):
            self.assertTrue(list(tool_history_errors(broken, earlier=True, later=2)))
        self.assertTrue(list(tool_history_errors([call], later=1)))
        self.assertTrue(list(tool_history_errors([a], later=1)))

    def test_legacy_page_edges_do_not_waive_visible_names_or_order(self):
        from tools.serve_protocol.check_contract import tool_history_errors

        call = dict(role='assistant', function_call=dict(name='find'))
        result = dict(role='function', name='find')
        self.assertFalse(list(tool_history_errors([call], later=1)))
        self.assertFalse(list(tool_history_errors([result], earlier=True)))
        for broken in ([call, dict(result, name='note')], [call, dict(role='user')], [result, result]):
            self.assertTrue(list(tool_history_errors(broken, earlier=True, later=1)))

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
