"""Validate real CPU HTTP records and public declarations, without a GPU."""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, Mock, patch

from jsonschema import Draft202012Validator
from tools.serve_gateway import gateway
from tools.serve_protocol import build_contract as protocol
from tools.serve_responses.test_contract import errors

ROOT = gateway.ROOT


class PageHeaders(dict):
    def get_list(self, name):
        return self.get(name, [])


def sdk_client():
    client = Mock(max_retries=2, _custom_headers={}, organization=None, project=None)
    del client._q4t_operation_headers
    client.with_options.return_value.chat = client.chat
    client.with_options.return_value._client.headers.raw = []
    return client


def page_client():
    client = sdk_client()
    call = client.chat.completions.messages.with_streaming_response.list
    call.return_value = MagicMock()
    stream = call.return_value.__enter__.return_value
    response = stream.http_response
    stream.iter_bytes.side_effect = lambda **_: iter([response.content])
    response.status_code = 200
    response.headers = PageHeaders({'content-type': ['application/json']})
    return client, call, response


class StoredPageFixture:
    assistant = dict(role='assistant', content=None, tool_calls=[
        dict(type='function', id='a', function=dict(name='find', arguments='{}')),
        dict(type='custom', id='b', custom=dict(name='note', input='项目'))])
    result = dict(role='tool', tool_call_id='a', content='ok')
    other = dict(result, tool_call_id='b')

    turn_tag = 'c' * 32
    stored = dict(model='qwen3.8-flash-next', store=True, request_id='chatcmpl_a',
                  messages=[dict(role='user', content='which record?')])
    detail = json.dumps(dict(id='chatcmpl_a', model=stored['model'], object='chat.completion',
                             created=42, choices=[dict(index=0, finish_reason='stop', logprobs=None,
                             message=dict(role='assistant', content='record 42'))],
                             usage=dict(prompt_tokens=12, completion_tokens=3, total_tokens=15))).encode()

    @staticmethod
    def key(index):
        return 'chatmsg_' + hashlib.sha256(f'chatcmpl_a:{index}'.encode()).hexdigest()

    def page(self, offset, *messages, more=False, desc=False):
        data = [dict(row, content_parts=None, id=self.key(i)) for i, row in enumerate(messages, offset)]
        if desc:
            data.reverse()
        return json.dumps(dict(object='list', data=data, first_id=data[0]['id'],
                               last_id=data[-1]['id'], has_more=more)).encode()


class StoredToolPages(StoredPageFixture, unittest.TestCase):
    def setUp(self):
        from tools.serve_chat_storage.python_client import stored_messages_validator

        self.validator = stored_messages_validator()
        self.client, self.call, self.response = page_client()

    def setup_detail(self):
        self.client.with_options.return_value.timeout = self.client.timeout = 7
        detail = self.client.chat.completions.with_streaming_response.retrieve
        detail.return_value = MagicMock()
        stream = detail.return_value.__enter__.return_value
        stream.http_response.status_code = 200
        stream.http_response.headers = PageHeaders({'content-type': ['application/json'],
                                                    'x-q4t-chat-history': [self.turn_tag]})
        stream.iter_bytes.side_effect = lambda **_: iter([self.detail[:4], self.detail[4:]])
        self.response.headers['x-q4t-chat-history'] = [self.turn_tag]
        self.response.content = self.page(0, *self.stored['messages'])
        return detail, stream

    def turn(self, request=None, **options):
        from tools.serve_chat_storage.python_client import restore_stored_turn
        return restore_stored_turn(self.client, 'chatcmpl_a', self.stored if request is None else request,
                                   validator=self.validator, **options)

    def test_implicit_selectors_never_reach_a_detail_or_message_read(self):
        from tools.serve_chat_storage.python_client import list_stored_messages, restore_stored_history
        detail, _ = self.setup_detail()
        reader = self.client.with_options.return_value
        for source in (dict(base_url='https://example.invalid/v1?x=1'),
                       dict(default_query={'after': 'msg_wrong'}),
                       dict(_client=Mock(params={'limit': '1'}))):
            with self.subTest(source=source), patch.multiple(reader, **source):
                for read in (list_stored_messages, restore_stored_history):
                    with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                        read(self.client, 'chatcmpl_a', validator=self.validator)
                with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                    self.turn()
        detail.assert_not_called()
        self.call.assert_not_called()

    def test_single_page_pins_history_before_copy_and_before_response(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        for stage in ('copy', 'clear', 'response', 'sdk'):
            with self.subTest(stage=stage):
                client, call, response = page_client()
                old = {'q4t_history_id': self.turn_tag}
                changed = 'b' * 32
                response.headers['x-q4t-chat-history'] = [changed]
                response.content = self.page(0, *self.stored['messages'])

                def clone(**kwargs):
                    if stage == 'copy':
                        old['q4t_history_id'] = changed
                    return client.with_options.return_value

                def dispatch(key, **options):
                    sent = options['extra_query']
                    self.assertEqual(sent, {'q4t_history_id': self.turn_tag})
                    if stage == 'clear':
                        old.clear()
                    if stage == 'response':
                        old['q4t_history_id'] = changed
                    if stage == 'sdk':
                        sent['q4t_history_id'] = changed
                    return call.return_value

                client.with_options.side_effect = clone
                call.side_effect = dispatch
                with self.assertRaisesRegex(ValueError, 'stored Chat history changed'):
                    list_stored_messages(client, 'chatcmpl_a', validator=self.validator, extra_query=old)
                call.assert_called_once()
                call.return_value.__enter__.return_value.iter_bytes.assert_not_called()
                call.return_value.__exit__.assert_called_once()

    def test_single_page_rejects_malformed_history_before_sdk_setup(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        for tag in (None, False, [], [self.turn_tag], '', self.turn_tag.upper(), self.turn_tag+'\n'):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'history ID'):
                list_stored_messages(self.client, 'chatcmpl_a', validator=self.validator,
                                     extra_query={'q4t_history_id': tag})
        self.client.with_options.assert_not_called()

    def test_history_reader_keeps_original_project_and_checks_transport_on_build(self):
        from tools.serve_chat_storage.python_client import _page_client

        clone = self.client.with_options.return_value
        clone.organization = clone.project = 'later'
        self.client._custom_headers['x-scope'] = 'first'
        reader = _page_client(self.client)
        self.client._custom_headers['x-scope'] = 'later'
        self.assertEqual(reader._custom_headers, {'x-scope': 'first'})
        self.assertIsNone(reader.project)
        self.assertIsNone(reader.organization)
        self.assertEqual(reader.max_retries, 2)
        reader._client.headers.raw.append((b'x-scope', b'later'))
        with self.assertRaisesRegex(ValueError, 'Shared HTTP headers changed'):
            reader._build_request(Mock())

    def test_turn_checks_and_pins_detail_then_input_under_one_budget(self):
        detail, stream = self.setup_detail()
        result = self.turn(expected_history_id=self.turn_tag, timeout=10)
        self.assertEqual(result['completion'].message['content'], 'record 42')
        self.assertEqual(result['history_id'], self.turn_tag)
        self.assertEqual(result['messages'], self.stored['messages'])
        self.client.with_options.assert_called_once_with(max_retries=0)
        detail.assert_called_once_with('chatcmpl_a', timeout=7, extra_query={'q4t_history_id': self.turn_tag})
        self.call.assert_called_once_with('chatcmpl_a', order='asc', limit=100, timeout=7,
                                          extra_query={'q4t_history_id': self.turn_tag})
        detail.return_value.__exit__.assert_called_once()
        self.call.return_value.__exit__.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'input mismatch'):
            self.turn(dict(self.stored, messages=[dict(role='user', content='different record')]))

    def test_turn_compares_wire_fields_before_projecting_messages(self):
        detail, _ = self.setup_detail()
        partial = dict(self.stored)
        del partial['messages']
        with self.assertRaisesRegex(ValueError, 'original input or history ID'):
            self.turn(partial, expected_count=1)
        detail.assert_not_called()
        self.assertEqual(self.turn(partial, expected_history_id=self.turn_tag)['messages'], self.stored['messages'])
        fn = dict(name='lookup', arguments='{}')
        messages = [dict(role='assistant', function_call=fn, tool_calls=[], content=None),
                    dict(role='function', name='lookup', content='done')]
        self.response.content = self.page(0, *messages)
        request = dict(self.stored, messages=messages)
        self.assertNotIn('tool_calls', self.turn(request)['messages'][0])
        self.assertEqual(messages[0]['tool_calls'], [])
        messages[0]['tool_calls'] = None
        with self.assertRaisesRegex(ValueError, 'input mismatch'):
            self.turn(request)
        del messages[0]['tool_calls']
        with self.assertRaisesRegex(ValueError, 'input mismatch'):
            self.turn(request)

    def test_turn_rejects_invalid_options_and_bad_stream_prefix_before_get(self):
        detail, _ = self.setup_detail()
        for opts in [dict(timeout=t) for t in (False, 0, -1, float('nan'), float('inf'))] + [
                dict(expected_history_id='bad'), dict(shrink_on_pressure=2), dict(received_sse=b'wrong'),
                dict(expected_count=2), dict(preserve_tool_arguments='false'), dict(page_size=0)]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.turn(**opts)
        for fields in (dict(request_id='other'), dict(store=False), dict(parse_response=None),
                       dict(parse_response=False, tool_choice='auto')):
            with self.assertRaises(ValueError):
                self.turn(dict(self.stored, **fields))
        detail.assert_not_called()
        self.call.assert_not_called()

    def test_unparsed_turn_restores_raw_prompt_and_message_inputs(self):
        self.setup_detail()
        raw = dict(self.stored, parse_response=False)
        prompt = raw.pop('messages')[0]['content']
        for request in (dict(raw, prompt=prompt), dict(self.stored, parse_response=False)):
            result = self.turn(request)
            self.assertEqual(result['messages'], self.stored['messages'])
            self.assertEqual(result['completion'].message['content'], 'record 42')

    def test_turn_never_reads_pages_after_invalid_or_over_budget_detail(self):
        detail, stream = self.setup_detail()
        headers = stream.http_response.headers
        for field, value in [('x-q4t-chat-history', []), ('content-range', ['bytes 0-3/8']),
                             ('content-type', ['text/plain']), ('content-length', ['30'])]:
            with self.subTest(field=field), patch.dict(headers, {field:value}), self.assertRaises(ValueError):
                self.turn()
        with self.assertRaisesRegex(ValueError, 'history changed'):
            self.turn(expected_history_id='d'*32)
        with patch('tools.examples.chat_client.MAX_RESPONSE_BYTES', len(self.detail)-1):
            with self.assertRaisesRegex(ValueError, 'detail exceeds'):
                self.turn()
        with patch('tools.serve_chat_storage.python_client.time.monotonic', side_effect=[10, 11, 13]):
            with self.assertRaises(TimeoutError):
                self.turn(timeout=2)
        self.assertEqual(detail.return_value.__exit__.call_count, 7)
        self.call.assert_not_called()

    def test_descending_slice_checks_visible_results_and_future_space(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        def read(count):
            return list_stored_messages(self.client, 'chatcmpl_a', validator=self.validator,
                                        expected_count=count, extra_query=dict(order='desc', after=self.key(2)))

        self.response.content = self.page(0, self.assistant, self.other, desc=True)
        self.assertEqual(read(3)['data'][0]['tool_call_id'], 'b')
        self.response.content = self.page(0, self.assistant, dict(role='tool', tool_call_id='c',
                                                               content='wrong'), desc=True)
        with self.assertRaisesRegex(ValueError, 'outstanding call'):
            read(3)
        self.response.content = self.page(0, dict(role='user', content='read'), self.assistant, desc=True)
        with self.assertRaisesRegex(ValueError, 'missing tool result'):
            read(3)
        self.assertEqual(read(4)['data'][0]['role'], 'assistant')

    def test_partial_page_can_only_claim_visible_associations(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        def read(*messages):
            self.response.content = self.page(1, *messages)
            return list_stored_messages(self.client, 'chatcmpl_a', validator=self.validator, after=self.key(0))

        self.assertEqual(len(read(self.result, self.other)['data']), 2)
        for messages in [(self.result, self.result), (self.result, dict(role='tool', content='plain')),
                         (dict(role='user', content='oops', tool_call_id='a'),),
                         (dict(self.result, content=None),), (dict(self.assistant, role='user', content='x'),),
                         (dict(role='function', name=None, content=None),)]:
            with self.subTest(messages=messages), self.assertRaises(ValueError):
                read(*messages)
        self.assertEqual(read(dict(role='function', name='find', content=None))['data'][0]['name'], 'find')

    def test_tool_field_errors_keep_the_sdk_contract_with_either_validator(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        for validator in (self.validator, Draft202012Validator(self.validator.schema)):
            for row, reason in (
                    (dict(role='user', content='x', function_call=None), 'stored calls require'),
                    (dict(role='assistant', content='', tool_call_id='a'), 'stored result ID'),
                    (dict(self.result, content=None), 'missing stored tool result'),
                    (dict(role='function', name='find', content=None, audio=None), 'invalid stored function'),
                    (dict(self.assistant, tool_calls=[self.assistant['tool_calls'][0]] * 2),
                     'invalid stored Chat history: expected a unique ID')):
                self.response.content = self.page(1, row)
                with self.subTest(validator=type(validator).__name__, reason=reason):
                    with self.assertRaisesRegex(ValueError, reason):
                        list_stored_messages(self.client, 'chatcmpl_a', validator=validator,
                                             after=self.key(0))

    def test_cursor_errors_keep_the_reader_contract_with_either_validator(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        row = dict(role='user', content='ok')
        first = json.loads(self.page(0, row, row))
        duplicate = dict(first, last_id=first['first_id'], data=[first['data'][0]]*2)
        for validator in (self.validator, Draft202012Validator(self.validator.schema)):
            for page, message in (
                    (dict(first, first_id=None), 'page cursors'),
                    (dict(first, last_id=first['first_id']), 'page cursors'),
                    (dict(first, data=[], first_id=None, last_id=None, has_more=True), 'page cursors'),
                    (duplicate, 'wrong stored Chat completion or message position')):
                self.response.content = json.dumps(page).encode()
                with self.subTest(reason=message), self.assertRaisesRegex(ValueError, message):
                    list_stored_messages(self.client, 'chatcmpl_a', validator=validator)

    def test_restore_waits_for_complete_batch_across_pages(self):
        from tools.serve_chat_storage.python_client import restore_stored_history

        def read(last):
            pages = iter([self.page(0, self.assistant, self.other, more=True), self.page(2, last)])

            def dispatch(key, **query):
                self.response.content = next(pages)
                return self.call.return_value

            self.call.side_effect = dispatch
            return restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator,
                                          page_size=2, expected_count=3)

        self.assertEqual(read(self.result), [self.assistant, self.other, self.result])
        self.assertEqual(self.call.call_args_list[0].kwargs, dict(order='asc', limit=2))
        self.assertEqual(self.call.call_args_list[1].kwargs, dict(order='asc', limit=2, after=self.key(1)))
        with self.assertRaisesRegex(ValueError, 'unexpected stored tool result'):
            read(self.other)
        self.assertEqual(self.call.call_count, 4)

    def test_expected_history_binds_the_first_page(self):
        from tools.serve_chat_storage.python_client import restore_stored_history
        tag = 'a' * 32
        self.response.headers['x-q4t-chat-history'] = ['b' * 32]
        with self.assertRaisesRegex(ValueError, 'stored Chat history changed'):
            restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator,
                                   expected_history_id=tag)
        self.assertEqual(self.call.call_args.kwargs['extra_query'], {'q4t_history_id': tag})
        self.call.return_value.__enter__.return_value.iter_bytes.assert_not_called()

    def test_recreated_history_rejected_before_second_body(self):
        from tools.serve_chat_storage.python_client import restore_stored_history

        def dispatch(key, **query):
            self.response.headers['x-q4t-chat-history'] = [('b' if 'after' in query else 'a') * 32]
            self.response.content = self.page(0, self.assistant, self.other, more=True)
            return self.call.return_value

        self.call.side_effect = dispatch
        with self.assertRaisesRegex(ValueError, 'stored Chat history changed'):
            restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator,
                                   page_size=2, require_history_id=True)
        self.assertEqual(self.call.return_value.__exit__.call_count, 2)
        self.call.return_value.__enter__.return_value.iter_bytes.assert_called_once()

    def test_restore_stops_before_unsafe_request_or_next_page(self):
        from tools.serve_chat_storage.python_client import restore_stored_history

        for size in (False, 0, 101, 1.5):
            with self.assertRaises(ValueError):
                restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator, page_size=size)
        self.call.assert_not_called()
        self.response.content = self.page(0, self.assistant, dict(role='user', content='break'), more=True)
        with self.assertRaisesRegex(ValueError, 'missing tool result'):
            restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator, page_size=2)
        self.call.assert_called_once()

    def test_partial_response_closes_before_body(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        self.response.status_code = 206
        with self.assertRaisesRegex(ValueError, 'complete stored message JSON page'):
            list_stored_messages(self.client, 'chatcmpl_a', validator=self.validator)
        self.call.return_value.__enter__.return_value.iter_bytes.assert_not_called()
        self.call.return_value.__exit__.assert_called_once()

    def test_oversize_page_closes_without_consuming_tail(self):
        from tools.serve_chat_storage.python_client import list_stored_messages

        blocks = iter([b' ', b'123', b'tail'])
        stream = self.call.return_value.__enter__.return_value
        stream.iter_bytes.side_effect = lambda **_: blocks
        with patch('tools.examples.chat_client.MAX_RESPONSE_BYTES', 3):
            with self.assertRaisesRegex(ValueError, 'history exceeds byte limit'):
                list_stored_messages(self.client, 'chatcmpl_a', validator=self.validator)
        self.assertEqual(next(blocks), b'tail')
        self.call.return_value.__exit__.assert_called_once()

    def test_cumulative_wire_limit_includes_whitespace(self):
        from tools.serve_chat_storage.python_client import restore_stored_history

        first = self.page(0, self.assistant, self.other, more=True)
        last = self.page(2, self.result)
        extra = b' ' * 1024
        stream = self.call.return_value.__enter__.return_value
        stream.iter_bytes.side_effect = [iter([first, extra]), iter([last])]
        limit = len(first) + len(extra) + len(last) - 1
        with patch('tools.examples.chat_client.MAX_RESPONSE_BYTES', limit):
            with self.assertRaisesRegex(ValueError, 'history exceeds byte limit'):
                restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator, page_size=2)
        self.assertEqual(self.call.return_value.__exit__.call_count, 2)

    def test_budget_consumed_by_first_page_stops_before_next_get(self):
        from tools.serve_chat_storage.python_client import restore_stored_history

        self.response.content = self.page(0, self.assistant, self.other, more=True)
        with patch('tools.examples.chat_client.MAX_RESPONSE_BYTES', len(self.response.content)):
            with self.assertRaisesRegex(ValueError, 'history exceeds byte limit'):
                restore_stored_history(self.client, 'chatcmpl_a', validator=self.validator, page_size=2)
        self.call.assert_called_once()
        self.call.return_value.__exit__.assert_called_once()


class AsyncStoredPages(StoredPageFixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from tools.serve_chat_storage.python_client import stored_messages_validator

        self.validator = stored_messages_validator()
        self.client = sdk_client()
        self.calls, self.closed, self.reads = [], [], []
        self.status = 200
        self.histories = []
        self.pages = []
        self.client.chat.completions.messages.with_streaming_response.list = self.send

    @asynccontextmanager
    async def send(self, completion, **options):
        self.assertEqual(completion, 'chatcmpl_a')
        self.calls.append(options)
        index = len(self.calls)
        response = Mock()
        response.http_response.status_code = self.status
        response.http_response.headers = PageHeaders({'content-type': ['application/json']})
        if self.histories:
            response.http_response.headers['x-q4t-chat-history'] = self.histories[index-1]

        async def chunks(*, chunk_size):
            self.assertLessEqual(chunk_size, 64 * 1024)
            for block in self.pages[index-1]:
                self.reads.append(index)
                if isinstance(block, BaseException):
                    raise block
                yield block

        response.iter_bytes = chunks
        try:
            yield response
        finally:
            self.closed.append(index)

    async def read(self, **options):
        from tools.serve_chat_storage.python_client import restore_stored_history_async

        return await restore_stored_history_async(self.client, 'chatcmpl_a',
                                                  validator=self.validator, **options)

    def turns(self, result):
        first = self.page(0, self.assistant, self.other, more=True)
        last = self.page(2, result)
        return [(first[:7], first[7:]), (last,)]

    async def turn(self, **options):
        from tools.serve_chat_storage.python_client import restore_stored_turn_async

        self.client.with_options.return_value.timeout = self.client.timeout = 8
        self.client.chat.completions.with_streaming_response.retrieve = self.send
        self.histories = [[self.turn_tag]] * 2
        return await restore_stored_turn_async(self.client, 'chatcmpl_a', self.stored,
                                               validator=self.validator, **options)

    async def test_single_page_keeps_original_tag_and_position_during_read(self):
        from tools.serve_chat_storage.python_client import list_stored_messages_async

        self.histories = [[self.turn_tag]] * 3
        self.pages = [(self.page(1, *self.stored['messages']),)] * 3
        original = dict(q4t_history_id=self.turn_tag, limit=1, order='asc', after=self.key(0))
        query = dict(original)

        def dispatch(*args, **kwargs):
            query.clear()
            return self.send(*args, **kwargs)

        self.client.chat.completions.messages.with_streaming_response.list = dispatch
        options = dict(validator=self.validator, extra_query=query, expected_count=2)
        page = await list_stored_messages_async(self.client, 'chatcmpl_a', **options)
        self.assertEqual(page['first_id'], self.key(1))
        self.assertEqual(self.calls, [{'extra_query': original}])
        query.update(original, q4t_history_id='a' * 32)
        with self.assertRaisesRegex(ValueError, 'stored Chat history changed'):
            await list_stored_messages_async(self.client, 'chatcmpl_a', **options)
        query.update(original)
        del query['after']
        with self.assertRaisesRegex(ValueError, 'remaining count'):
            await list_stored_messages_async(self.client, 'chatcmpl_a', **options)
        self.assertEqual(self.closed, [1, 2, 3])
        self.assertEqual(self.reads, [1, 3])
        query['q4t_history_id'] = 'bad'
        with self.assertRaisesRegex(ValueError, 'history ID'):
            await list_stored_messages_async(self.client, 'chatcmpl_a', **options)
        self.assertEqual(len(self.calls), 3)

    async def test_turn_closes_both_streams_and_checks_the_page_tag(self):
        self.pages = [(self.detail,), (self.page(0, *self.stored['messages']),)]
        result = await self.turn(timeout=10)
        self.assertEqual(result['messages'], self.stored['messages'])
        self.assertEqual(result['completion'].message['content'], 'record 42')
        self.assertEqual(self.closed, [1, 2])
        self.assertEqual(self.calls, [dict(timeout=8), dict(timeout=8, limit=100, order='asc',
                                                          extra_query={'q4t_history_id':self.turn_tag})])

    async def test_cancel_during_detail_does_not_start_pagination(self):
        self.pages = [(self.detail[:9], asyncio.CancelledError())]
        with self.assertRaises(asyncio.CancelledError):
            await self.turn()
        self.assertEqual(self.closed, [1])
        self.assertEqual(len(self.calls), 1)

    async def test_cancel_during_turn_page_does_not_return_answer(self):
        self.pages = [(self.detail,), (b'{', asyncio.CancelledError())]
        with self.assertRaises(asyncio.CancelledError):
            await self.turn()
        self.assertEqual(self.closed, [1, 2])
        self.assertEqual(len(self.calls), 2)

    async def test_deadline_cancels_blocked_turn_page_and_closes_context(self):
        @asynccontextmanager
        async def blocked(*args, **kwargs):
            async with self.send(*args, **kwargs) as response:
                async def chunks(**_):
                    await asyncio.Event().wait()
                    yield b''
                response.iter_bytes = chunks
                yield response

        self.client.chat.completions.messages.with_streaming_response.list = blocked
        self.pages = [(self.detail,)]
        with self.assertRaises(TimeoutError):
            await self.turn(timeout=0.1)
        self.assertEqual(self.closed, [1, 2])

    async def test_awaits_a_complete_tool_batch_and_advances_one_page_at_a_time(self):
        self.pages = self.turns(self.result)
        self.assertEqual(await self.read(expected_count=3, page_size=2),
                         [self.assistant, self.other, self.result])
        self.assertEqual(self.calls, [dict(order='asc', limit=2),
                                      dict(order='asc', limit=2, after=self.key(1))])
        self.assertEqual(self.closed, [1, 2])

    async def test_expected_history_binds_every_request(self):
        tag = 'a' * 32
        self.pages = self.turns(self.result)
        self.histories = [[tag], [tag]]
        self.assertEqual(await self.read(page_size=2, expected_history_id=tag),
                         [self.assistant, self.other, self.result])
        self.assertEqual([row['extra_query'] for row in self.calls],
                         [{'q4t_history_id': tag}] * 2)

    async def test_history_change_stops_before_consuming_new_tool_result(self):
        self.pages = self.turns(self.result)
        self.histories = [['a' * 32], ['b' * 32]]
        with self.assertRaisesRegex(ValueError, 'stored Chat history changed'):
            await self.read(page_size=2)
        self.assertEqual(self.reads, [1, 1])
        self.assertEqual(self.closed, [1, 2])

    async def test_rejects_wrong_cross_page_tool_id(self):
        self.pages = self.turns(self.other)
        with self.assertRaisesRegex(ValueError, 'unexpected stored tool result'):
            await self.read(page_size=2)
        self.assertEqual(self.closed, [1, 2])

    async def test_invalid_target_count_and_size_fail_before_first_get(self):
        from tools.serve_chat_storage.python_client import list_stored_messages_async

        for bad in (False, 0, 101):
            with self.assertRaises(ValueError):
                await self.read(page_size=bad)
        with self.assertRaises(ValueError):
            await self.read(expected_count=4097)
        with self.assertRaises(ValueError):
            await list_stored_messages_async(self.client, 'bad/id', validator=self.validator)
        self.assertEqual(self.calls, [])

    async def test_partial_headers_stop_before_consuming_bytes(self):
        self.status = 206
        with self.assertRaisesRegex(ValueError, 'complete stored message JSON page'):
            await self.read()
        self.assertEqual(self.reads, [])
        self.assertEqual(self.closed, [1])

    async def test_cancelled_second_page_does_not_return_partial_history_or_prefetch(self):
        self.pages = self.turns(self.result)
        self.pages[1] = (b'{', asyncio.CancelledError(), b'}')
        with self.assertRaises(asyncio.CancelledError):
            await self.read(page_size=2)
        self.assertEqual(self.closed, [1, 2])
        self.assertEqual(self.reads, [1, 1, 2, 2])

    async def test_oversize_wire_chunk_stops_with_unconsumed_body(self):
        self.pages = [(b' ', b'123', b'4')]
        with patch('tools.examples.chat_client.MAX_RESPONSE_BYTES', 3):
            with self.assertRaisesRegex(ValueError, 'history exceeds byte limit'):
                await self.read()
        self.assertEqual(self.closed, [1])
        self.assertEqual(self.reads, [1, 1])

    async def test_wire_budget_is_not_reset_at_page_boundaries(self):
        self.pages = self.turns(self.result)
        with patch('tools.examples.chat_client.MAX_RESPONSE_BYTES', len(b''.join(self.pages[0]))):
            with self.assertRaisesRegex(ValueError, 'history exceeds byte limit'):
                await self.read(page_size=2)
        self.assertEqual(self.closed, [1])


class StoredChatContract(unittest.TestCase):
    def test_optional_write_key_is_limited_to_stored_operations(self):
        stored = {'/v1/chat/completions', '/v1/chat/completions/{completion_id}',
                  '/v1/conversations', '/v1/responses',
                  '/v1/conversations/{conversation_id}',
                  '/v1/conversations/{conversation_id}/items'}
        for filename in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            paths = json.loads((ROOT / 'docs' / filename).read_bytes())['paths']
            self.assertTrue(stored.issubset(paths))
            for path, operations in paths.items():
                if not path.startswith(('/v1/chat/', '/v1/conversations', '/v1/responses')):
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
                    if path == '/v1/responses':
                        self.assertIn('requires storage', fields[0]['description'])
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

    def test_chat_receipt_lookup_only_at_creation(self):
        spec = json.loads((ROOT / 'docs/serve-openapi-bundle-v1.json').read_bytes())
        def validator(route):
            body = spec['paths']['/v1/chat/'+route]['post']['requestBody']
            schema = body['content']['application/json']['schema']
            return Draft202012Validator(dict(schema, components=spec['components']))
        create, preflight = validator('completions'), validator('preflight')
        original = dict(messages=[dict(role='user', content='资料')], store=True)
        create.validate(original)
        preflight.validate(dict(request=original))
        lookup = dict(original, q4t_replay_only=True)
        create.validate(lookup)
        create.validate(dict(lookup, stream=True, stream_options={'include_usage': True}))
        self.assertFalse(preflight.is_valid(dict(request=lookup)))
        for changes in (dict(store=False), dict(store=None), dict(stream_options={}),
                        dict(messages=[]), dict(messages=[{'role':'other'}]),
                        dict(request_id='abc'), dict(unknown=True),
                        *(dict(q4t_replay_only=v) for v in (False, 'true', 1, None))):
            self.assertFalse(create.is_valid(dict(lookup, **changes)), changes)
        self.assertFalse(create.is_valid(dict(messages=original['messages'], q4t_replay_only=True)))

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
