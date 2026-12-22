"""Local contract for direct OpenAI and AsyncOpenAI writes."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import hashlib
import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock

from tools.serve_responses.write_client import (
    _single_request_client,
    read_verified_file, read_verified_file_async, verify_file_content, verify_file_content_async,
    create_upload_once, create_upload_once_async,
    add_upload_part_once, add_upload_part_once_async, create_file_once, create_file_once_async,
    recover_file_write, recover_file_write_async, recover_upload_part, recover_upload_part_async,
    cancel_chatkit_session_once, cancel_chatkit_session_once_async,
    cancel_job_once, cancel_job_once_async,
    cancel_upload_once, cancel_upload_once_async, complete_upload_once, complete_upload_once_async,
    count_response_input_tokens, count_response_input_tokens_async,
    create_decision, create_decision_async, create_embeddings, create_embeddings_async,
    create_moderation, create_moderation_async,
    delete_response_once, delete_response_once_async,
    read_batch_snapshot, read_batch_snapshot_async,
    read_cancellation_status, read_cancellation_status_async,
    read_chatkit_session_status, read_chatkit_session_status_async,
    read_container_visibility, read_container_visibility_async,
    read_conversation_item, read_conversation_item_async,
    read_conversation_item_page, read_conversation_item_page_async,
    read_response_input_page, read_response_input_page_async,
    read_vector_activity, read_vector_activity_async,
    recover_batch_write, recover_batch_write_async,
    recover_upload_write, recover_upload_write_async, single_write_client,
    verify_completed_upload, verify_completed_upload_async,
)


def options(method='post', path='/containers'):
    return SimpleNamespace(method=method, url=path, max_retries=5, follow_redirects=True)


def client(**extra):
    copy = SimpleNamespace(request=Mock(return_value='answer'), **extra)
    copy.with_options = lambda **opts: SimpleNamespace(request=Mock(return_value='answer'), **extra)
    return SimpleNamespace(with_options=Mock(return_value=copy), max_retries=3), copy.request


def response(value):
    return SimpleNamespace(http_response=SimpleNamespace(
        status_code=200, headers={'content-type': 'application/json'}, content=json.dumps(value).encode()))


class InferenceResults(unittest.IsolatedAsyncioTestCase):
    def test_single_write_keeps_defaults_and_rejects_extra_controls_on_copy(self):
        base, send = client(project='other', organization='other', _custom_headers={'X-Extra':'other'})
        base.project = base.organization = None
        base._custom_headers = {'X-Scope':'initial'}
        view = single_write_client(base)
        base._custom_headers.clear()
        self.assertEqual(view._custom_headers, {'X-Scope':'initial'})
        self.assertIsNone(view.project)
        self.assertIsNone(view.organization)
        send.assert_not_called()
        for name in ('Idempotency-Key', 'X-Stainless-Retry-Count', 'OpenAI-Beta'):
            base, send = client(_custom_headers={name:'later'})
            base._custom_headers = {}
            with self.assertRaisesRegex(ValueError, 'operation headers|OpenAI-Beta'):
                single_write_client(base)
            send.assert_not_called()

    def test_file_copy_cannot_add_project_defaults_from_environment(self):
        base, _ = client(project=None, organization=None, _custom_headers={})
        reader = _single_request_client(base, operation='file verification')
        injected = dict(project='new', organization='new', _custom_headers={'x-scope':'new'})
        reader.with_options = lambda **_: SimpleNamespace(request=Mock(), **injected)
        child = _single_request_client(reader)
        self.assertIsNone(child.project)
        self.assertIsNone(child.organization)
        self.assertEqual(child._custom_headers, {})
        self.assertEqual(injected['_custom_headers'], {'x-scope':'new'})

    def test_shared_http_headers_checked_on_later_file_build(self):
        transport = SimpleNamespace(headers=SimpleNamespace(raw=[]))
        build = Mock()
        base, _ = client(_client=transport, _build_request=build)
        reader = _single_request_client(base, operation='file verification')
        child = _single_request_client(reader)
        transport.headers.raw.append((b'x-project', b'new'))
        with self.assertRaisesRegex(ValueError, 'Shared HTTP headers'):
            child._build_request(options())
        build.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'Shared HTTP headers'):
            _single_request_client(reader, operation='file verification')

    def test_shapes_before_submission(self):
        post = Mock()
        base = client(post=post)[0]
        for inputs in ([], [True], ['a', [1]], [[-1]], [None], [''], [[1], []]):
            with self.assertRaises(ValueError):
                create_embeddings(base, dict(model='m', input=inputs))
        for inputs in ([], [1], ['ok', {'type': 'text'}], ['x'] * 33, [{}],
                       [dict(type='text')], [dict(type='image_url', image_url='invalid')]):
            with self.assertRaises(ValueError):
                create_moderation(base, dict(input=inputs))
        post.assert_not_called()

    def test_embedding_float_boundary(self):
        row = dict(object='embedding', index=0, embedding=[1, -0.0])
        reply = response(dict(object='list', model='m', data=[row],
                              usage=dict(prompt_tokens=1, total_tokens=1)))
        base = client(post=Mock(return_value=reply))[0]
        request = dict(model='m', input='x', dimensions=2, encoding_format='float')
        original = reply.http_response.content
        for zero in (b'-0.0', b'-0', b'-0e1'):
            reply.http_response.content = original.replace(b'-0.0', zero)
            values = create_embeddings(base, request)['data'][0]['embedding']
            self.assertEqual(struct.pack('<2f', *values), struct.pack('<2f', 1, -0.0))
        for number in (b'1.0000000000000001', b'-1.0000000000000001', b'0.99999999999999999'):
            reply.http_response.content = original.replace(b'[1,', b'[' + number + b',')
            with self.assertRaises(ValueError):
                create_embeddings(base, request)

    def test_embedding_text_budget(self):
        post = Mock()
        base = client(post=post)[0]
        for n, maximum in ((1, 8192), (2, 16384), (37, 300000)):
            request = dict(model='m', input='x' if n == 1 else ['x'] * n, dimensions=1)
            rows = [dict(object='embedding', index=i, embedding='AACAPw==') for i in range(n)]
            for total in (maximum, maximum + 1):
                post.return_value = response(dict(object='list', model='m', data=rows,
                                                  usage=dict(prompt_tokens=total, total_tokens=total)))
                if total == maximum:
                    self.assertEqual(len(create_embeddings(base, request)['data']), n)
                else:
                    with self.assertRaises(ValueError):
                        create_embeddings(base, request)

    async def test_embedding_ids_and_alias(self):
        data = dict(object='list', model='m', usage=dict(prompt_tokens=2, total_tokens=2),
                    data=[dict(object='embedding', index=0, embedding='AACAPw==')])
        post = AsyncMock(return_value=response(data))
        base = client(post=post)[0]
        body = dict(model='alias', input=[1, 2], dimensions=1)
        reply = await create_embeddings_async(base, body, expected_model='m')
        self.assertEqual(reply['data'][0]['embedding'], [1.0])
        self.assertEqual(post.call_args.kwargs['body'], dict(body, encoding_format='base64'))
        self.assertNotIn('encoding_format', body)
        for inputs in ([[1], [2]], [1]):
            with self.assertRaises(ValueError):
                await create_embeddings_async(base, dict(body, input=inputs), expected_model='m')

    async def test_moderation_group_and_flags(self):
        from tools.serve_responses.moderations_contract import CATEGORIES
        row = dict(flagged=False, categories=dict.fromkeys(CATEGORIES, False),
                   category_scores=dict.fromkeys(CATEGORIES, 0),
                   category_applied_input_types=dict.fromkeys(CATEGORIES, ['text']))
        obj = dict(id='modr_one', model='m', results=[row])
        post = AsyncMock(return_value=response(obj))
        base = client(post=post)[0]
        group = [dict(type='text', text=t) for t in ('one', 'two')]
        self.assertEqual(await create_moderation_async(base, dict(input=group)), obj)
        with self.assertRaises(ValueError):
            await create_moderation_async(base, dict(input=['one', 'two']))
        row['category_scores']['hate'] = 0.5
        post.return_value = response(obj)
        with self.assertRaises(ValueError):
            await create_moderation_async(base, dict(input=group))


class Decisions(unittest.IsolatedAsyncioTestCase):
    question = dict(type='choice', instructions='Select one', choices=[dict(value=True), dict(value='true')])
    choice = dict(name=None, type='choice', choice=True, confidence=0.3,
                  probabilities=[dict(value=True, probability=0.8), dict(value='true', probability=0.2)])
    usage = dict(input_tokens=12, output_tokens=2, total_tokens=14,
                 input_tokens_details=dict(cached_tokens=3, cache_write_tokens=2),
                 output_tokens_details=dict(reasoning_tokens=0))

    async def test_refusal_keeps_its_position_and_choice_type(self):
        request = dict(model='m', input='record',
                       questions=[dict(name='ok', type='predicate', instructions='Agree?'), self.question])
        obj = dict(model='m', answers=[dict(name='ok', type='refusal'), self.choice], usage=self.usage)
        post = AsyncMock(return_value=response(obj))
        self.assertEqual(await create_decision_async(client(post=post)[0], request), obj)
        post.assert_awaited_once()
        self.assertEqual(post.call_args.args, ('/decisions',))
        for chosen in (1, 'true', False):
            bad = dict(obj, answers=[obj['answers'][0], dict(self.choice, choice=chosen)])
            with self.assertRaises(ValueError):
                create_decision(client(post=Mock(return_value=response(bad)))[0], request)

    def test_invalid_options_do_not_submit(self):
        post = Mock()
        for options in ([], [False], [1, 'one'], [False, False], ['a'] * 256):
            q = dict(self.question, choices=[dict(value=v) for v in options])
            with self.assertRaises(ValueError):
                create_decision(client(post=post)[0], dict(model='m', input='a', questions=[q]))
        post.assert_not_called()

    def test_tied_choices_use_the_first_typed_option(self):
        for x, y in [(True, 'true'), ('true', True)]:
            items = [dict(value=x), dict(value=y)]
            request = dict(model='m', input='a', questions=[dict(self.question, choices=items)])
            weights = [dict(v, probability=0.5) for v in items]
            usage = dict(self.usage, output_tokens=1, total_tokens=13)
            for i, selected in enumerate((x, y)):
                answer = dict(self.choice, choice=selected, probabilities=weights)
                reply = dict(model='m', answers=[answer], usage=usage)
                base = client(post=Mock(return_value=response(reply)))[0]
                if i:
                    with self.assertRaises(ValueError):
                        create_decision(base, request)
                else:
                    self.assertEqual(create_decision(base, request), reply)


class InputTokens(unittest.IsolatedAsyncioTestCase):
    result = dict(object='response.input_tokens', input_tokens=0)

    async def test_agent_selector_does_not_change_the_query_or_request(self):
        body = {'input': []}
        for beta in (False, True):
            post = Mock(return_value=response(self.result))
            base = client(post=post)[0]
            self.assertEqual(count_response_input_tokens(base, body, beta=beta, multi_agent=True), 0)
            post.assert_called_once_with('/responses/input_tokens' + ('?beta=true' if beta else ''),
                body=body, cast_to=object, options={'headers': {'X-Stainless-Raw-Response': 'true',
                                                              'OpenAI-Beta': 'responses_multi_agent=v1'}})
        self.assertEqual(body, {'input': []})
        base = client()[0]
        for bad in (0, 1, None, 'false', []):
            with self.assertRaises(ValueError):
                await count_response_input_tokens_async(base, body, multi_agent=bad)
        base.with_options.assert_not_called()

    async def test_request_and_selector(self):
        post = AsyncMock(return_value=response(self.result))
        base = client(post=post)[0]
        self.assertEqual(await count_response_input_tokens_async(base, {}, beta=True), 0)
        post.assert_awaited_once_with('/responses/input_tokens?beta=true', body={}, cast_to=object,
                                     options={'headers': {'X-Stainless-Raw-Response': 'true'}})
        for request, beta in [(None, False), ([], False), ({}, 1), ({}, 'false')]:
            with self.assertRaises(ValueError):
                count_response_input_tokens(base, request, beta=beta)
        post.assert_called_once()

    def test_exact_count(self):
        post = Mock(return_value=response(self.result))
        base = client(post=post)[0]
        for token in ('true', 'null', '"68"', '-1', '9007199254740992', '68.0000000000000001',
                      '1e-400', r'67,"input\u005ftokens":68'):
            post.return_value.http_response.content = (
                '{"object":"response.input_tokens","input_tokens":' + token + '}').encode()
            with self.assertRaises(ValueError):
                count_response_input_tokens(base, {})
        for data in [{}, [], dict(self.result, object='response'), dict(self.result, extra=None)]:
            post.return_value = response(data)
            with self.assertRaises(ValueError):
                count_response_input_tokens(base, {})
        post.return_value = response(dict(self.result, input_tokens=(1 << 53) - 1))
        self.assertEqual(count_response_input_tokens(base, {}), (1 << 53) - 1)
        self.assertEqual(post.call_args.args, ('/responses/input_tokens',))


class ChatKitStatus(unittest.IsolatedAsyncioTestCase):
    def test_cancel_returns_only_identity_expiry_and_state(self):
        original = dict(object='chatkit.session', id='cksess_x', expires_at=31, status='cancelled')
        post = Mock(return_value=response(dict(original, client_secret='redacted', user='private')))
        self.assertEqual(cancel_chatkit_session_once(client(post=post)[0], 'cksess_x', expires_at=31), original)
        post.assert_called_once_with('/chatkit/sessions/cksess_x/cancel', cast_to=object, options={
            'headers': {'X-Stainless-Raw-Response':'true','OpenAI-Beta':'chatkit_beta=v1'}})
        post.return_value.http_response.content = b'{"client_secret":"redacted"'
        with self.assertRaises(ValueError) as exc:
            cancel_chatkit_session_once(client(post=post)[0], 'cksess_x', expires_at=31)
        self.assertFalse(hasattr(exc.exception, 'doc'))
        self.assertNotIn('redacted', str(exc.exception))

    async def test_cancel_cannot_confirm_a_different_or_active_session(self):
        row = dict(object='chatkit.session', id='cksess_x', expires_at=31, status='expired')
        for change in (dict(id='cksess_y'), dict(expires_at=32), dict(status='active'), dict(status='canceled')):
            post = AsyncMock(return_value=response(dict(row, **change)))
            with self.assertRaises(ValueError):
                await cancel_chatkit_session_once_async(client(post=post)[0], row['id'], expires_at=31)
            post.assert_awaited_once()
        post = AsyncMock(return_value=response(row))
        self.assertEqual(await cancel_chatkit_session_once_async(client(post=post)[0], row['id'], expires_at=31), row)

    route = dict(method='GET', path='/v1/chatkit/sessions/{session_id}/status',
                 retention_after_expiry_seconds=86400, client_secret=False)
    caps = dict(chatkit=dict(selector='chatkit_beta=v1', session_status=route))
    current = dict(id='cksess_x', object='q4t.chatkit.session_status', status='active', expires_at=17)

    async def test_single_read(self):
        get = AsyncMock(return_value=response(self.current))
        actual = await read_chatkit_session_status_async(
            client(get=get)[0], 'cksess_x', expires_at=17, capabilities=self.caps)
        self.assertEqual(actual, self.current)
        get.assert_awaited_once()
        self.assertEqual(get.call_args.args, ('/chatkit/sessions/cksess_x/status',))
        opts = get.call_args.kwargs['options']
        self.assertEqual(opts['headers']['OpenAI-Beta'], 'chatkit_beta=v1')
        self.assertEqual(opts['max_retries'], 0)
        self.assertFalse(opts['follow_redirects'])

    def test_require_original_identity_and_explicit_support(self):
        get = Mock()
        base = client(get=get)[0]
        for session, expiry, caps in [('cksess_x/cancel', 17, self.caps), ('cksess_x', True, self.caps),
                                      ('cksess_x', 17, {}), ('cksess_x', 17, dict(chatkit=dict(
                                          selector='chatkit_beta=v1', session_status=dict(self.route, client_secret=0))))]:
            with self.assertRaises(ValueError):
                read_chatkit_session_status(base, session, expires_at=expiry, capabilities=caps)
        get.assert_not_called()
        for delta in [dict(id='cksess_y'), dict(status='canceled'), dict(object='chatkit.session'),
                      dict(client_secret='hidden'), dict(expires_at=18), dict(expires_at=True)]:
            get.return_value = response(dict(self.current, **delta))
            with self.assertRaises(ValueError):
                read_chatkit_session_status(base, 'cksess_x', expires_at=17, capabilities=self.caps)


class InputPages(unittest.IsolatedAsyncioTestCase):
    page = dict(object='list', data=[dict(type='message', id='item_B', role='user',
                    content=[dict(type='input_text', text='hello')])], first_id='item_B',
                last_id='item_B', has_more=False)

    async def test_input_progress_is_captured_before_await_and_never_sent(self):
        ids = ['item_B', 'item_A']
        async def get(path, **kwargs):
            self.assertEqual(path, '/responses/resp_x/input_items')
            self.assertEqual(kwargs['options']['params'], dict(order='asc', limit=20, after='item_A'))
            ids.clear()
            return response(self.page)
        call = AsyncMock(side_effect=get)
        with self.assertRaisesRegex(ValueError, 'history'):
            await read_response_input_page_async(client(get=call)[0], 'resp_x', order='asc', processed_ids=ids)
        call.assert_awaited_once()

    def test_input_progress_must_describe_one_bounded_prefix(self):
        get = Mock(return_value=response(self.page))
        api = client(get=get)[0]
        prior = tuple(f'p{i}' for i in range(4096))
        for progress in (None, 'a', {}, [1], ['a', 'a'], ['a', ''], ['a', 'b\n'], prior + ('x',)):
            with self.assertRaises(ValueError):
                read_response_input_page(api, 'resp_x', processed_ids=progress)
        for progress in ((), ('a', 'b')):
            with self.assertRaises(ValueError):
                read_response_input_page(api, 'resp_x', processed_ids=progress, after='a')
        get.assert_not_called()
        self.assertEqual(read_response_input_page(api, 'resp_x', processed_ids=(), after=None), self.page)
        self.assertNotIn('after', get.call_args.kwargs['options']['params'])
        self.assertEqual(read_response_input_page(api, 'resp_x', processed_ids=prior[:-1],
                                                  after=prior[-2]), self.page)
        with self.assertRaisesRegex(ValueError, 'limit'):
            read_response_input_page(api, 'resp_x', processed_ids=prior)
        get.return_value = response(dict(self.page, has_more=True))
        with self.assertRaisesRegex(ValueError, 'limit'):
            read_response_input_page(api, 'resp_x', processed_ids=prior[:-1])
        get.return_value = response(dict(self.page, data=[], first_id='', last_id=''))
        self.assertFalse(read_response_input_page(api, 'resp_x', processed_ids=prior)['data'])
        self.assertEqual(get.call_count, 5)

    async def test_single_explicit_page(self):
        get = AsyncMock(return_value=response(self.page))
        base = client(get=get)[0]
        options = dict(limit=1, order='asc', include=['file_search_call.results'], after='item_A')
        page = await read_response_input_page_async(base, 'resp_a', beta=True, multi_agent=True, **options)
        self.assertEqual(page, self.page)
        get.assert_awaited_once()
        self.assertEqual(get.call_args.args, ('/responses/resp_a/input_items',))
        params = get.call_args.kwargs['options']
        self.assertEqual(params['params'], dict(options, beta='true'))
        self.assertEqual(params['headers']['OpenAI-Beta'], 'responses_multi_agent=v1')
        self.assertFalse(params['follow_redirects'])
        self.assertEqual(params['max_retries'], 0)

    def test_empty_page_or_conflicting_identity(self):
        empty = dict(self.page, data=[], first_id='', last_id='')
        get = Mock(return_value=response(empty))
        base = client(get=get)[0]
        self.assertEqual(read_response_input_page(base, 'resp_a'), empty)
        self.assertEqual(get.call_args.kwargs['options']['params'], dict(limit=20, order='desc'))
        for bad in [dict(empty, has_more=True), dict(self.page, object='response'),
                    dict(self.page, first_id='item_X'), dict(self.page, last_id='item_X'),
                    dict(self.page, has_more=1), dict(self.page, data=self.page['data'] * 2),
                    dict(self.page, data=[dict(id='item_B', type='')])]:
            get.return_value = response(bad)
            with self.assertRaises(ValueError):
                read_response_input_page(base, 'resp_a')
        get.return_value = response(self.page)
        with self.assertRaises(ValueError):
            read_response_input_page(base, 'resp_a', after='item_B')

    def test_invalid_options_send_nothing(self):
        get = Mock()
        base = client(get=get)[0]
        for opts in [dict(limit=0), dict(limit=True), dict(limit=101), dict(order='up'),
                     dict(after='item_?'), dict(include='x'), dict(include=[None]), dict(beta=1),
                     dict(multi_agent='false'), dict(params={})]:
            with self.assertRaises((ValueError, TypeError)):
                read_response_input_page(base, 'resp_a', **opts)
        with self.assertRaises(ValueError):
            read_response_input_page(base, 'resp_a?beta=true')
        get.assert_not_called()


class PageFields(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_second_row_never_advances(self):
        prior = ['start']
        first = dict(id='one', type='compaction', encrypted_content='stored')
        good = dict(id='two', type='function_call_output', status='completed', output='ok')
        page = dict(object='list', data=[first, good], has_more=True, first_id='one', last_id='two')
        get = AsyncMock(return_value=response(page))
        client_ = client(get=get)[0]
        self.assertEqual(await read_conversation_item_page_async(client_, 'conv_a', processed_ids=prior), page)
        for bad in [dict(page, extra=True), *(dict(page, data=[first, row]) for row in (
                dict(id='two', type='unknown'), dict(id='two', type='function_call_output', output='ok'),
                dict(good, type=[]), dict(good, output=None), dict(good, status='pending'),
                dict(good, extra=False), dict(id='two', type='message', content='old')))]:
            get.return_value = response(bad)
            with self.assertRaises(ValueError):
                await read_conversation_item_page_async(client_, 'conv_a', processed_ids=prior)
            with self.assertRaises(ValueError):
                await read_response_input_page_async(client_, 'resp_a', after='start', beta=True)
            self.assertEqual(prior, ['start'])
        self.assertEqual(get.await_count, 17)

    async def test_check_agent_arguments_before_accepting_page_progress(self):
        prior = ['start']
        prefix = dict(id='one', type='compaction', encrypted_content='stored')
        call = dict(type='multi_agent_call', id='two', call_id='🌱'*64, action='wait_agent',
                    arguments=' {"target":"root/worker","created_at":1.00000000000000001} ')
        result = dict(type='multi_agent_call_output', id='two', call_id='c',
                      action='list_agents', output=[])
        ordinary = dict(type='function_call', id='two', call_id='c', status='completed',
                        name='read', arguments='invalid model text')
        page = dict(object='list', first_id='one', last_id='two', has_more=True)
        get = AsyncMock()
        source = client(get=get)[0]

        async def read(item):
            wire = dict(page, data=[prefix, item])
            get.return_value = response(wire)
            value = await read_response_input_page_async(
                source, 'resp_a', multi_agent=True, beta=True, processed_ids=prior)
            self.assertEqual(value, wire)

        # A call or its result can live on another page.
        for item in [call, result, ordinary, dict(call, arguments='{"n":1e9999}')]:
            await read(item)
        for item in [dict(call, call_id=call['call_id']+'a'), dict(result, call_id=''),
                     *(dict(call, arguments=value) for value in (
                         '[]', 'null', 'invalid', '{"v":NaN}', '{"v":"\\ud800"}',
                         '{"v":[{"k":0,"\\u006b":1}]}', '{"x":'+'['*64+'0'+']'*64+'}'))]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                await read(item)
            self.assertEqual(prior, ['start'])
        await read(call)
        self.assertEqual(get.await_count, 14)

    def test_beta_and_agent_enable_different_fields(self):
        item = dict(id='call', type='multi_agent_call', action='list_agents', call_id='c', arguments='{}')
        page = dict(object='list', first_id='call', last_id='call', has_more=False, data=[item])
        get = Mock(return_value=response(page))
        base = client(get=get)[0]
        for beta in (False, True):
            with self.assertRaises(ValueError):
                read_response_input_page(base, 'resp_a', beta=beta)
            self.assertEqual(read_response_input_page(base, 'resp_a', beta=beta, multi_agent=True), page)
        with self.assertRaises(ValueError):
            read_conversation_item_page(base, 'conv_a')


class HistoryMedia(unittest.IsolatedAsyncioTestCase):
    async def test_projection_is_bound_before_await(self):
        selection = 'message.input_image.image_url'
        requested = [selection]
        image = dict(type='input_image', detail='auto', image_url='https://example.org/p')
        page = dict(object='list', first_id='B', last_id='B', has_more=True,
                    data=[dict(type='message', id='B', role='user', status='completed', content=[image])])

        async def send(*args, **kwargs):
            requested.clear()
            self.assertEqual(kwargs['options']['params']['include'], [selection])
            return response(page)

        get = AsyncMock(side_effect=send)
        base = client(get=get)[0]
        self.assertEqual(await read_response_input_page_async(base, 'resp_x', beta=True,
                                                              include=requested), page)
        get.assert_awaited_once()
        progress = ['A']
        get.side_effect = lambda *a, **kw: requested.append(selection) or response(page)
        with self.assertRaisesRegex(ValueError, 'history media'):
            await read_conversation_item_page_async(base, 'conv_x', processed_ids=progress, include=requested)
        self.assertEqual(progress, ['A'])
        self.assertEqual(get.await_count, 2)
        image['image_url'] = None
        self.assertEqual(read_response_input_page(client(get=Mock(return_value=response(page)))[0],
                                                 'resp_x'), page)

    def test_screenshot_source_depends_on_requested_view(self):
        include = ['computer_call_output.output.image_url']
        row = dict(id='B', type='computer_call_output', call_id='c', status='completed')
        page = dict(object='list', data=[row], first_id='B', last_id='B', has_more=True)
        ids = ['A']
        file = dict(file_id='a' * 128)
        url = dict(image_url='data:image/png;base64,AQ==')
        for selected, source in (([], {}), ([], file), (include, file), (include, url)):
            row['output'] = dict(type='computer_screenshot', **source)
            base, _ = client(get=Mock(return_value=response(page)))
            self.assertEqual(read_response_input_page(base, 'resp_x', include=selected), page)
        for selected, source in (([], url), ([], dict(file_id='a/b')), (include, {}),
                                 (include, dict(file_id='a' * 129)), (include, dict(file, **url)),
                                 (include, dict(image_url='AB==')), (include, dict(image_url=None))):
            with self.subTest(selected=selected, source=source):
                row['output'] = dict(type='computer_screenshot', **source)
                get = Mock(return_value=response(page))
                with self.assertRaisesRegex(ValueError, 'history'):
                    read_conversation_item_page(client(get=get)[0], 'conv_x', processed_ids=ids,
                                                include=selected)
                get.assert_called_once()
                self.assertEqual(ids, ['A'])

    def test_tool_media_is_visible_and_must_be_unambiguous(self):
        for kind in ('function_call_output', 'custom_tool_call_output'):
            image = dict(type='input_image', detail='original', image_url='data:image/png;base64,AQ==')
            file = dict(type='input_file', file_data='', file_id=None, filename='a.txt')
            meta = dict(status='completed') if kind == 'function_call_output' else {}
            row = dict(type=kind, id='B', call_id='b', output=[image, file], **meta)
            page = dict(object='list', first_id='A', last_id='B', has_more=False,
                        data=[dict(type=kind, id='A', call_id='a', **meta, output='[{"type":"input_file"}]'), row])
            get = Mock(return_value=response(page))
            base = client(get=get)[0]
            self.assertEqual(read_conversation_item_page(base, 'conv_x'), page)
            for item in page['data']:
                item['status'] = 'completed'
            get.return_value = response(page)
            self.assertEqual(read_response_input_page(base, 'resp_x'), page)
            for bad in (dict(image, file_id='file_x'), dict(image, image_url=None),
                        dict(image, image_url='AB=='), dict(file, file_id='file_x'),
                        dict(file, prompt_cache_breakpoint=False), dict(file, filename='文' * 342),
                        dict(type='input_file', file_url='http://a@host'), dict(type='input_file')):
                row['output'] = [image, bad]
                get.reset_mock()
                get.return_value = response(page)
                with self.assertRaisesRegex(ValueError, 'history media'):
                    read_response_input_page(base, 'resp_x', after='earlier')
                get.assert_called_once()

    def test_function_result_keeps_optional_input_fields_in_both_views(self):
        source = [dict(type='input_image', image_url='https://example.org/a'),
                  dict(type='input_file', file_url=None, filename=None, file_data='YQ==',
                       prompt_cache_breakpoint=None)]
        row = dict(id='A', type='function_call_output', call_id='a', status='completed', output=source)
        page = dict(object='list', first_id='A', last_id='A', has_more=False, data=[row])
        get = Mock(return_value=response(page))
        base = client(get=get)[0]
        self.assertEqual(read_conversation_item_page(base, 'conv_x'), page)
        self.assertEqual(read_response_input_page(base, 'resp_x', beta=True), page)
        for kind, part in [('function_call_output', dict(source[0], detail=None)),
                           ('function_call_output', dict(source[1], file_data=None)),
                           ('function_call_output', dict(source[1], file_url='https://example.org')),
                           ('custom_tool_call_output', source[0]), ('custom_tool_call_output', source[1]),
                           ('message', source[1])]:
            row.clear()
            row.update(id='A', type=kind)
            if kind == 'message':
                row.update(role='user', status='completed', content=[part])
            else:
                row.update(call_id='a', output=[part])
                if kind == 'function_call_output':
                    row['status'] = 'completed'
            get.return_value = response(page)
            with self.assertRaisesRegex(ValueError, 'history media'):
                read_conversation_item_page(base, 'conv_x')


class HistoryProjection(unittest.IsolatedAsyncioTestCase):
    def test_structured_history_distinguishes_numeric_and_opaque_members(self):
        search = dict(type='web_search', search_content_types=['image'],
                      image_settings=dict(max_results='bound', caption=False))
        function = dict(type='function', name='q', strict=False, defer_loading=False,
                        parameters={'max_results':'opaque', 'type':[None], 'action':False})
        item = dict(id='a', type='additional_tools', role='assistant', tools=[function, search])
        page = dict(object='list', data=[item], first_id='a', last_id='a', has_more=False)
        get = Mock()
        api = client(get=get)[0]
        for bound, ok in [('1e0', True), ('128.0', True), ('128.0000000000000001', False),
                          ('1.2', False), ('0', False), ('true', False), ('null', False)]:
            wire = response(page)
            wire.http_response.content = (json.dumps(page).replace('"bound"', bound)
                                          .replace('"opaque"', '1.0000000000000001').encode())
            get.return_value = wire
            ids = ['saved']
            def read():
                return read_response_input_page(api, 'resp_x', beta=True, after=ids[-1])
            for fetch in (read, lambda: read_conversation_item_page(api, 'conv_x', processed_ids=ids)):
                if ok:
                    self.assertEqual(fetch()['last_id'], 'a')
                else:
                    with self.assertRaisesRegex(ValueError, 'history'):
                        fetch()
            self.assertEqual(ids, ['saved'])
        self.assertEqual(get.call_count, 14)

    def test_history_member_types_are_route_specific(self):
        item = dict(type='mcp_call', id='a', name='q', arguments='{}', server_label='s', error='text')
        page = dict(object='list', data=[item], first_id='a', last_id='a', has_more=False)
        api = client(get=Mock(return_value=response(page)))[0]
        self.assertEqual(read_response_input_page(api, 'resp_x')['data'], [item])
        with self.assertRaisesRegex(ValueError, 'history'):
            read_conversation_item_page(api, 'conv_x')

    def test_nested_history_search_numbers_follow_their_own_field(self):
        image = dict(type='image_result', image_url='x', source_website_url='s',
                     image_width='size', thumbnail_height=None)
        web = dict(type='web_search_call', id='w', status='completed', results=[image],
                   action=dict(type='search', sources=[dict(type='url', url='x')]))
        file = dict(type='file_search_call', id='f', status='completed', queries=['q'],
                    results=[dict(attributes={'image_width':'attr', 'type':True}, score='score')])
        page = dict(object='list', data=[file, web], first_id='f', last_id='w', has_more=False)
        get = Mock()
        api = client(get=get)[0]
        include = ['file_search_call.results', 'web_search_call.results', 'web_search_call.action.sources']
        for size, score, attr, ok in [
                ('-2.0', '0.25', '1.00000000000000000001', True),
                ('2e0', '-5e-324', '2.5', True),
                ('3.00000000000000000001', '1', '0', False),
                ('3.1', '1', '0', False), ('9007199254740992', '1', '0', False),
                ('-9007199254740992', '1', '0', False),
                ('0', '1e309', '0', False), ('0', '1e-400', '0', False),
                ('0', '1', '1e-400', False), ('0', '1', r'"\ud800"', False)]:
            wire = response(page)
            wire.http_response.content = (json.dumps(page).replace('"size"', size)
                                          .replace('"score": "score"', '"score": '+score)
                                          .replace('"attr"', attr).encode())
            get.return_value = wire
            ids = ['saved']
            def read():
                return read_conversation_item_page(api, 'conv_x', processed_ids=ids, include=include)
            if ok:
                self.assertEqual(read()['last_id'], 'w')
            else:
                with self.assertRaisesRegex(ValueError, 'history'):
                    read()
            self.assertEqual(ids, ['saved'])
        self.assertEqual(get.call_count, 10)

    def test_search_and_interpreter_result_members(self):
        inputs = [
            dict(type='file_search_call', queries=[1]),
            dict(type='file_search_call', queries=[], results=[{}, {'attributes':{'type':[]}}]),
            dict(type='web_search_call', action=dict(type='search', sources=[{}])),
            dict(type='web_search_call', action=dict(type='find_in_page', url='x')),
            dict(type='web_search_call', results=[dict(type='image_result', image_url='x')]),
            dict(type='code_interpreter_call', code=None, container_id='c', outputs=[{'type':'logs'}]),
        ]
        include = ['file_search_call.results', 'web_search_call.results', 'web_search_call.action.sources',
                   'code_interpreter_call.outputs']
        for item in inputs:
            row = dict(item, id='a', status='completed')
            source = client(get=Mock(return_value=response(row)))[0]
            with self.assertRaisesRegex(ValueError, 'history'):
                read_conversation_item(source, 'conv_x', 'a', include=include)

    def test_typed_parts_preserve_exact_positions_bytes_and_logprob_sign(self):
        score = dict(token='x', bytes=['octet'], logprob='prob', top_logprobs=[])
        ref = dict(type='file_path', file_id='f', index='pos')
        part = dict(type='output_text', annotations=[ref], text='中🌱', logprobs=[score])
        item = dict(id='m', type='message', role='assistant', status='completed', content=[part])
        get = Mock()
        base = client(get=get)[0]
        for pos, octet, prob, ok in (
                ('2.0', '9.7e1', '-0.1', True), ('3', '97', '0', False),
                ('1.00000000000000000001', '97', '0', False),
                ('0', '97.00000000000000000001', '0', False),
                ('1', '97', '1e-400', False), ('1', '97', '-1e-400', False),
                ('1', '97', '-5e-324', True), ('1', '97', '-0.0', True),
                ('1', '97', '-1e309', False), ('1', '97', '-' + '9'*400, False)):
            raw = response(item)
            raw.http_response.content = (json.dumps(item).replace('"pos"', pos)
                                         .replace('"octet"', octet).replace('"prob"', prob).encode())
            get.return_value = raw
            with self.subTest(pos=pos, octet=octet, prob=prob):
                def read():
                    return read_conversation_item(base, 'conv_x', 'm', include=['message.output_text.logprobs'])
                if ok:
                    self.assertEqual(read()['content'][0]['logprobs'][0]['bytes'], [97])
                else:
                    with self.assertRaisesRegex(ValueError, 'history'):
                        read()
        self.assertEqual(get.call_count, 10)

    def test_history_rejects_unpaired_surrogates_before_reuse(self):
        for part in (dict(type='input_text', text='\ud800'),
                     dict(type='output_text', text='a\udfff', annotations=[]),
                     dict(type='refusal', refusal='\ud801a')):
            item = dict(id='m', type='message', role='assistant', status='completed', content=[part])
            base = client(get=Mock(return_value=response(item)))[0]
            with self.assertRaisesRegex(ValueError, 'history'):
                read_conversation_item(base, 'conv_x', 'm')

    def test_tool_arguments_are_not_typed_history_parts(self):
        opaque = dict(index=1.5, logprob=1, bytes=[-10], type='unknown')
        item = dict(id='t', type='tool_search_call', status='completed', arguments=opaque,
                    call_id='call_x', execution='client')
        base = client(get=Mock(return_value=response(item)))[0]
        self.assertEqual(read_conversation_item(base, 'conv_x', 't'), item)

    def test_malformed_content_fails_the_whole_page(self):
        item = dict(id='a', type='message', role='assistant', status='completed',
                    content=[dict(type='input_text', text='ok')])
        for appended in (dict(type='input_text'), dict(type='refusal', refusal='no'),
                         dict(type='input_text', text='bad', extra='field'), dict(type='future')):
            last = dict(item, id='b', content=item['content']+[appended])
            page = dict(object='list', first_id='a', last_id='b', has_more=True, data=[item,last])
            get = Mock(return_value=response(page))
            seen = ['previous']
            with self.assertRaisesRegex(ValueError, 'history'):
                read_conversation_item_page(client(get=get)[0], 'conv_parts', processed_ids=seen)
            self.assertEqual(seen, ['previous'])
            get.assert_called_once()

    def test_web_search_without_reported_action(self):
        row = dict(id='ws_missing', type='web_search_call', status='failed')
        page = dict(object='list', first_id=row['id'], last_id=row['id'], has_more=False, data=[row])
        selected = ['web_search_call.action.sources']
        get = Mock(return_value=response(page))
        base = client(get=get)[0]
        self.assertEqual(read_conversation_item_page(base, 'conv_x', include=selected), page)
        self.assertEqual(read_response_input_page(base, 'resp_x', beta=True), page)
        for change in [dict(action=a) for a in (None, [], 'search', {}, dict(type='unknown'))] + [dict(results=[])]:
            get.return_value = response(dict(page, data=[dict(row, **change)]))
            with self.assertRaisesRegex(ValueError, 'history'):
                read_response_input_page(base, 'resp_x', include=selected)

    def test_selectors_are_independent(self):
        fields = [
            ('file_search_call.results', dict(type='file_search_call', queries=['q'], results=[])),
            ('web_search_call.results', dict(type='web_search_call', action=dict(type='search'), results=[])),
            ('web_search_call.action.sources', dict(type='web_search_call',
                                                    action=dict(type='search', sources=[]))),
            ('code_interpreter_call.outputs', dict(type='code_interpreter_call', code=None, container_id='c', outputs=[])),
            ('computer_call_output.output.image_url', dict(type='computer_call_output', call_id='c',
                 output=dict(type='computer_screenshot', image_url='https://example.org/p'))),
            ('reasoning.encrypted_content', dict(type='reasoning', summary=[], encrypted_content='value')),
            ('message.output_text.logprobs', dict(type='message', role='assistant',
                 content=[dict(type='output_text', text='a', annotations=[], logprobs=[
                     dict(token='a', bytes=[97], logprob=0, top_logprobs=[])])]))]
        for key, part in fields:
            page = dict(object='list', first_id='B', last_id='B', has_more=False, data=[dict(id='B', status='completed', **part)])
            get = Mock(return_value=response(page))
            base = client(get=get)[0]
            self.assertEqual(read_response_input_page(base, 'resp_x', include=[key], beta=True), page)
            with self.assertRaisesRegex(ValueError, 'history'):
                read_conversation_item_page(base, 'conv_x', include=[k for k, _ in fields if k != key])
            self.assertEqual(get.call_count, 2)

    async def test_selection_cannot_expand_during_request(self):
        include, ids = ['web_search_call.results'], ['A']
        page = dict(object='list', first_id='B', last_id='C', has_more=False, data=[
            dict(id='B', type='compaction', encrypted_content='value'),
            dict(id='C', type='reasoning', summary=[], encrypted_content='hidden')])

        async def send(*args, **kwargs):
            include.append('reasoning.encrypted_content')
            self.assertEqual(kwargs['options']['params']['include'], ['web_search_call.results'])
            return response(page)

        get = AsyncMock(side_effect=send)
        with self.assertRaisesRegex(ValueError, 'history reasoning'):
            await read_conversation_item_page_async(client(get=get)[0], 'conv_x', processed_ids=ids, include=include)
        self.assertEqual(ids, ['A'])
        get.assert_awaited_once()


class ConversationItem(unittest.IsolatedAsyncioTestCase):
    item = dict(id='item_X', type='function_call_output', status='completed',
                call_id='c', output=[dict(type='input_image', file_id='f')])

    def test_read_exact_item_once(self):
        get = Mock(return_value=response(self.item))
        base, _ = client(get=get)
        self.assertEqual(read_conversation_item(base, 'conv_A', 'item_X'), self.item)
        get.assert_called_once()
        self.assertEqual(get.call_args.args, ('/conversations/conv_A/items/item_X',))
        options = get.call_args.kwargs['options']
        self.assertEqual(options['params'], {})
        self.assertEqual(options['max_retries'], 0)
        self.assertFalse(options['follow_redirects'])
        for bad in ('', '..', 'p/q', 'a?b', 'a#b', 'a%2F', 'a\n', 'x'*129, None):
            with self.assertRaises(ValueError):
                read_conversation_item(base, 'conv_A', bad)
        with self.assertRaises(ValueError):
            read_conversation_item(base, 'conv_A/x', 'item_X')
        with self.assertRaises(ValueError):
            read_conversation_item(base, 'conv_A', 'item_X', include=[''])
        get.assert_called_once()

    def test_shell_result_requires_nonempty_call_id(self):
        row = dict(id='i', type='local_shell_call_output', output='', call_id='c')
        get = Mock(return_value=response(row))
        base, _ = client(get=get)
        self.assertEqual(read_conversation_item(base, 'conv_A', 'i'), row)
        get.return_value = response(dict(row, call_id=''))
        with self.assertRaises(ValueError):
            read_conversation_item(base, 'conv_A', 'i')
        self.assertEqual(get.call_count, 2)

    def test_mismatch_missing_status_and_wrong_projection_fail(self):
        missing = dict(self.item)
        del missing['status']
        mismatch = dict(id='item_X', type='mcp_approval_response', approve=True,
                        request_id='req_A', approval_request_id='req_B')
        for item in (missing, mismatch, dict(self.item, id='item_Y'), dict(self.item, type='other'),
                     dict(self.item, type=[]), dict(self.item, output=[dict(type='input_image')]),
                     dict(id='item_X', type='reasoning', summary=[], encrypted_content='x')):
            with self.subTest(item=item), self.assertRaises(ValueError):
                read_conversation_item(client(get=Mock(return_value=response(item)))[0], 'conv_A', 'item_X')

    async def test_selector_snapshot_and_transport_loss(self):
        selected = 'reasoning.encrypted_content'
        include = [selected]
        item = dict(id='i', type='reasoning', summary=[], encrypted_content='x')
        async def receive(*args, **kwargs):
            include.clear()
            self.assertEqual(kwargs['options']['params'], dict(include=[selected]))
            return response(item)
        get = AsyncMock(side_effect=receive)
        base, _ = client(get=get)
        self.assertEqual(await read_conversation_item_async(base, 'conv_A', 'i', include=include), item)
        get.assert_awaited_once()
        get.reset_mock()
        get.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await read_conversation_item_async(base, 'conv_A', 'i')
        get.assert_awaited_once()


class ConversationHistory(unittest.IsolatedAsyncioTestCase):
    page = dict(object='list', first_id='tc_B', last_id='tc_B', has_more=False,
                data=[dict(id='tc_B', type='custom_tool_call', call_id='c', name='read', input='original')])

    async def test_one_call_from_last_committed_item(self):
        get = AsyncMock(return_value=response(self.page))
        base, _ = client(get=get)
        ids = ['item_Z', 'item_A']
        page = await read_conversation_item_page_async(
            base, 'conv_a', processed_ids=ids, order='asc', limit=1, include=['file_search_call.results'])
        self.assertEqual(page, self.page)
        self.assertEqual(ids, ['item_Z', 'item_A'])
        get.assert_awaited_once()
        self.assertEqual(get.call_args.args, ('/conversations/conv_a/items',))
        options = get.call_args.kwargs['options']
        self.assertEqual(options['params'], dict(after='item_A', order='asc', limit=1,
                                                 include=['file_search_call.results']))
        self.assertFalse(options['follow_redirects'])
        self.assertEqual(options['max_retries'], 0)

    def test_reattachment_limit_and_empty_page(self):
        get = Mock(return_value=response(self.page))
        base, _ = client(get=get)
        full = [str(i) for i in range(4096)]
        for prior in [['tc_B','item_A'], ['item_A','tc_B'], full]:
            with self.assertRaises(ValueError):
                read_conversation_item_page(base, 'conv_a', processed_ids=prior)
        get.return_value = response(dict(self.page, has_more=True))
        with self.assertRaises(ValueError):
            read_conversation_item_page(base, 'conv_a', processed_ids=full[:-1])
        empty = dict(self.page, data=[], first_id='', last_id='')
        get.return_value = response(empty)
        self.assertEqual(read_conversation_item_page(base, 'conv_a'), empty)
        self.assertNotIn('after', get.call_args.kwargs['options']['params'])
        self.assertEqual(read_conversation_item_page(base, 'conv_a', processed_ids=full), empty)

    def test_inconsistent_progress_sends_nothing(self):
        get = Mock()
        base, _ = client(get=get)
        for ids in ['item_Z', ['a', 'a'], [None], ['a?'], [str(i) for i in range(4097)]]:
            with self.assertRaises(ValueError):
                read_conversation_item_page(base, 'conv_a', processed_ids=ids)
        for bad in ('conv_', 'resp_a', 'conv_a/items', 'conv_a?beta=true'):
            with self.assertRaises(ValueError):
                read_conversation_item_page(base, bad)
        for extra in (dict(after='a'), dict(beta=True), dict(multi_agent=True)):
            with self.assertRaises(TypeError):
                read_conversation_item_page(base, 'conv_a', **extra)
        get.assert_not_called()


class ContainerVisibility(unittest.IsolatedAsyncioTestCase):
    newer, older = ('cntr_' + char * 32 for char in 'ba')

    @staticmethod
    def page(key, more=False, created=10):
        row = dict(object='container', name='duplicate', id=key, created_at=created,
                   last_active_at=created, status='running')
        return dict(object='list', data=[row], first_id=key, last_id=key, has_more=more)

    async def test_only_collection_pages_and_exact_id(self):
        first = self.page(self.newer, True)
        last = self.page(self.older)
        last['data'][0]['status'] = 'expired'
        get = AsyncMock(side_effect=[response(first), response(last)])
        application = client(get=get)[0]
        result = await read_container_visibility_async(application, self.older)
        application.with_options.assert_called_once_with(max_retries=0)
        self.assertEqual(result, dict(id=self.older, state='expired', created_at=10, last_active_at=10))
        self.assertEqual(get.await_count, 2)
        for i, call in enumerate(get.await_args_list):
            self.assertEqual(call.args, ('/containers',))
            options = call.kwargs['options']
            self.assertEqual(options['params'], dict(limit=100, order='desc',
                                                     **({'after': self.newer} if i else {})))
            self.assertFalse(options['follow_redirects'])
            self.assertEqual(options['max_retries'], 0)
        value = read_container_visibility(client(get=Mock(return_value=response(last)))[0], self.newer)
        self.assertEqual(value, {'state': 'not_seen', 'id': self.newer})

    def test_invalid_or_unfinished_scan_cannot_report_visibility(self):
        for key in ('', None, self.newer + '/files', self.newer + '\n'):
            with self.assertRaisesRegex(ValueError, 'original'):
                read_container_visibility(None, key)
        first = self.page(self.newer, True)
        get = Mock(return_value=response(first))
        with self.assertRaisesRegex(ValueError, 'budget'):
            read_container_visibility(client(get=get)[0], self.older, max_pages=1)
        self.assertEqual(get.call_count, 1)
        for second in (self.page(self.newer, False, 9), self.page(self.older, False, 11),
                       dict(self.page(self.older), last_id='')):
            get = Mock(side_effect=[response(first), response(second)])
            with self.assertRaises(ValueError):
                read_container_visibility(client(get=get)[0], self.older)


class VectorActivityRead(unittest.IsolatedAsyncioTestCase):
    target = '/v1/vector_stores/vs_fixture/search'

    async def test_exact_target_and_rows(self):
        for target in (None, '/v1/vector_stores/vs_a', self.target + '?key=value', self.target + '\n',
                       self.target.replace('vs_fixture', 'vs_'), self.target.replace('vs_', 'vs_a%2f'),
                       self.target.replace('vs_fixture', 'vs_' + 'a'*126), 'https://invalid' + self.target):
            with self.assertRaisesRegex(ValueError, 'original'):
                await read_vector_activity_async(None, target)
        row = dict(id='vs_fixture', object='vector_store', created_at=10, last_active_at=12,
                   expires_at=None, status='completed', name='unrelated')
        for days in (None, 1, 365):
            if days:
                row.update(expires_after=dict(anchor='last_active_at', days=days),
                           expires_at=12 + days*86400, status='expired')
            expected = {k: row[k] for k in ('id', 'status', 'last_active_at', 'expires_at')}
            get = AsyncMock(return_value=response(row))
            self.assertEqual(await read_vector_activity_async(client(get=get)[0], self.target), expected)
            get.assert_awaited_once_with('/vector_stores/vs_fixture', cast_to=object, options=dict(
                headers={'OpenAI-Beta': 'assistants=v2', 'X-Stainless-Raw-Response': 'true'},
                max_retries=0, follow_redirects=False))
        for change in (dict(id='vs_other'), dict(object='other'), dict(status='queued'),
                       dict(expires_after=None), dict(expires_at=3), dict(last_active_at=9),
                       dict(last_active_at=True), dict(expires_after={'days': 365})):
            get = Mock(return_value=response(dict(row, **change)))
            with self.assertRaises(ValueError):
                read_vector_activity(client(get=get)[0], self.target)
            get.assert_called_once()

    async def test_one_failed_read(self):
        get = AsyncMock(side_effect=TimeoutError('lost'))
        with self.assertRaises(TimeoutError):
            await read_vector_activity_async(client(get=get)[0], self.target)
        get.assert_awaited_once()


class ResponseDelete(unittest.IsolatedAsyncioTestCase):
    def test_retains_selector_and_requires_true_not_an_integer(self):
        receipt = dict(id='resp_one', object='response.deleted', deleted=True)
        for suffix in ('', '?beta=true'):
            for multi in (False, True):
                target = '/v1/responses/resp_one'+suffix
                delete = Mock(return_value=response(receipt))
                source, _ = client(delete=delete)
                self.assertEqual(delete_response_once(source, target, multi_agent=multi), receipt)
                headers = {'X-Stainless-Raw-Response': 'true'}
                if multi:
                    headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
                delete.assert_called_once_with(target[3:], cast_to=object, options=dict(headers=headers))
        for bad in [dict(deleted=1), dict(deleted='true'), dict(id='resp_other'), dict(object='response'),
                    dict(error={})]:
            delete = Mock(return_value=response(dict(receipt, **bad)))
            with self.assertRaises(ValueError):
                delete_response_once(client(delete=delete)[0], target)
            delete.assert_called_once()

    async def test_invalid_target_or_options_do_not_send(self):
        delete = AsyncMock()
        source, _ = client(delete=delete)
        target = '/v1/responses/resp_x'
        for invalid in [None, target+'/cancel', target+'?beta=false', target+'?beta=true&beta=true',
                        target+'#frag', target+'\n', target+'a'*123, target+'%2F', '/v1/responses/msg_x']:
            with self.assertRaises(ValueError):
                await delete_response_once_async(source, invalid)
        with self.assertRaises(ValueError):
            await delete_response_once_async(source, target, multi_agent='false')
        source.with_options.assert_not_called()
        with self.assertRaises(ValueError):
            await delete_response_once_async(client(delete=delete, default_query={'beta':True})[0], target)
        delete.assert_not_called()

    async def test_lost_reply_leaves_visibility_to_the_caller(self):
        failure = TimeoutError('unknown')
        get, delete = AsyncMock(), AsyncMock(side_effect=failure)
        with self.assertRaises(TimeoutError) as exc:
            await delete_response_once_async(client(get=get, delete=delete)[0], '/v1/responses/resp_x')
        self.assertIs(exc.exception, failure)
        delete.assert_awaited_once()
        get.assert_not_called()

    def test_preconfigured_beta_never_selects_a_different_delete(self):
        from email.message import Message
        beta = {'oPeNaI-bEtA': 'responses_multi_agent=v1'}
        message = Message()
        message['OpenAI-Beta'] = 'responses_multi_agent=v1'
        delete = Mock()
        for extra in (dict(_custom_headers=beta), dict(_client=SimpleNamespace(headers=beta)),
                      dict(_custom_headers=message)):
            with self.assertRaisesRegex(ValueError, 'OpenAI-Beta'):
                delete_response_once(client(delete=delete, **extra)[0], '/v1/responses/resp_x')
        delete.assert_not_called()


class CancellationPost(unittest.IsolatedAsyncioTestCase):
    def test_initial_post_has_exact_parent_path_headers_and_no_payload(self):
        for path, row, group in (
            ('batches/batch_x', dict(object='batch', id='batch_x', status='finalizing'), 'pending'),
            ('evals/eval_e/runs/evalrun_x', dict(object='eval.run', eval_id='eval_e', id='evalrun_x',
                                                status='canceled'), 'cancelled'),
            ('threads/thread_t/runs/run_x', dict(object='thread.run', thread_id='thread_t', id='run_x',
                                                status='completed'), 'other_terminal'),
            ('vector_stores/vs_s/file_batches/vsfb_x', dict(object='vector_store.files_batch',
                vector_store_id='vs_s', id='vsfb_x', status='in_progress'), 'pending')):
            post = Mock(return_value=response(row))
            source, _ = client(post=post)
            result = cancel_job_once(source, '/v1/'+path+'/cancel')
            self.assertEqual(result, dict(object=row['object'], id=row['id'], status=row['status'], state=group))
            headers = {'X-Stainless-Raw-Response': 'true'}
            if 'thread_id' in row or 'vector_store_id' in row:
                headers['OpenAI-Beta'] = 'assistants=v2'
            post.assert_called_once_with('/'+path+'/cancel', cast_to=object, options={'headers':headers})
            source.with_options.assert_called_once_with(max_retries=0)

    async def test_no_implicit_query_or_retry_after_loss_or_invalid_receipt(self):
        failure = TimeoutError('unknown')
        row = dict(object='thread.run', thread_id='thread_t', id='run_x', status='cancelled')
        get = AsyncMock()
        post = AsyncMock(side_effect=[failure, response(dict(row, thread_id='thread_wrong')),
                                      response(dict(row, status='requires_action')), response(row)])
        source, _ = client(post=post, get=get)
        target = '/v1/threads/thread_t/runs/run_x/cancel'
        for index, error in enumerate((TimeoutError, ValueError, ValueError), 1):
            with self.assertRaises(error):
                await cancel_job_once_async(source, target)
            self.assertEqual(post.await_count, index)
        self.assertEqual((await cancel_job_once_async(source, target))['state'], 'cancelled')
        self.assertEqual(post.await_count, 4)
        get.assert_not_called()


class CancellationRead(unittest.IsolatedAsyncioTestCase):
    def test_exact_target_and_status_spelling(self):
        for path, kind, fields, identifier, state in (
            ('batches/batch_x', 'batch', {}, 'batch_x', 'cancelling'),
            ('threads/thread_a/runs/run_a', 'thread.run', {'thread_id': 'thread_a'}, 'run_a', 'requires_action'),
            ('evals/eval_a/runs/evalrun_x', 'eval.run', {'eval_id': 'eval_a'}, 'evalrun_x', 'queued'),
            *(('vector_stores/vs_a/file_batches/vsfb_x', name, {'vector_store_id': 'vs_a'}, 'vsfb_x', 'in_progress')
              for name in ('vector_store.file_batch', 'vector_store.files_batch'))):
            target = '/v1/' + path + '/cancel'
            cancelled = 'canceled' if kind == 'eval.run' else 'cancelled'
            row = dict(id=identifier, object=kind, **fields)
            headers = {'OpenAI-Beta': 'assistants=v2'} if kind.startswith(('thread.', 'vector_store.')) else {}
            headers['X-Stainless-Raw-Response'] = 'true'
            for status, group in ((state, 'pending'), (cancelled, 'cancelled'), ('completed', 'other_terminal')):
                get = Mock(return_value=response(dict(row, status=status)))
                source, _ = client(get=get)
                self.assertEqual(read_cancellation_status(source, target),
                                 dict(id=identifier, object=kind, status=status, state=group))
                get.assert_called_once_with('/' + path, cast_to=object,
                                            options=dict(headers=headers, max_retries=0, follow_redirects=False))
                source.with_options.assert_called_once_with(max_retries=0)
            wrong = 'cancelled' if cancelled == 'canceled' else 'canceled'
            for resource in [None, [], dict(row, status=wrong), dict(row, status=True),
                             dict(row, status='completed', id='other'), dict(row, status=state, object='other'),
                             *(dict(row, status=state, **{k: 'other'}) for k in fields)]:
                get = Mock(return_value=response(resource))
                with self.assertRaises(ValueError):
                    read_cancellation_status(client(get=get)[0], target)
                get.assert_called_once()

    async def test_invalid_target_and_extra_query_prevent_read(self):
        get = AsyncMock()
        source, _ = client(get=get)
        for target in (None, '/v1/batches/batch_x', '/v1/batches/batch_x/cancel?beta=true',
                       '/v1/batches/batch_x/cancel\n', '/v1/threads/thread_a/runs/run_%2F/cancel',
                       '/v1/evals/eval_x/runs/run_x/cancel', '/v1/uploads/upload_x/cancel',
                       '/v1/batches/batch_' + 'a' * 123 + '/cancel', 'https://example.invalid/v1/batches/batch_x/cancel'):
            with self.assertRaises(ValueError):
                await read_cancellation_status_async(source, target)
            with self.assertRaises(ValueError):
                await cancel_job_once_async(source, target)
        source.with_options.assert_not_called()
        with self.assertRaises(ValueError):
            await read_cancellation_status_async(client(get=get, default_query={'x': 1})[0],
                                                 '/v1/batches/batch_x/cancel')
        get.assert_not_called()

    async def test_does_not_poll_or_retry(self):
        failure = TimeoutError('unknown')
        get = AsyncMock(side_effect=[response(dict(id='batch_x', object='batch', status='finalizing')), failure])
        source, _ = client(get=get)
        target = '/v1/batches/batch_x/cancel'
        self.assertEqual((await read_cancellation_status_async(source, target))['state'], 'pending')
        get.assert_awaited_once()
        with self.assertRaises(TimeoutError) as exc:
            await read_cancellation_status_async(source, target)
        self.assertIs(exc.exception, failure)
        self.assertEqual(get.await_count, 2)


class SingleWrite(unittest.TestCase):
    def test_assembled_query_must_match_even_when_defaults_have_reverted(self):
        for original, built in [('', '?beta=true'), ('?beta=true', ''),
                                ('?beta=true', '?beta=true&beta=true')]:
            class URL(str):
                path = '/v1/responses/resp_a'

            wire = SimpleNamespace(url=URL('https://fixture.invalid' + URL.path + built))
            source, send = client(_client=SimpleNamespace(params={}),
                                  _build_request=Mock(return_value=wire))
            view = single_write_client(source)
            with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                view._build_request(options('delete', '/responses/resp_a' + original))
            send.assert_not_called()

    def test_operation_headers_belong_to_one_write(self):
        for key in ('iDemPotency-Key', b'X-Stainless-Retry-count'):
            headers = {key: '7'}
            for extra in (dict(_custom_headers=headers), dict(_client=SimpleNamespace(headers=headers))):
                source, send = client(**extra)
                with self.assertRaisesRegex(ValueError, 'operation headers'):
                    single_write_client(source)
                self.assertEqual(headers, {key: '7'})
                send.assert_not_called()

    def test_final_headers_after_credentials(self):
        for count, keys, late in [(['0'], ['local'], False), (['7'], ['local'], False),
                                  (['0'], ['local', 'global'], False), (['0'], ['local'], True)]:
            shared = {}
            def build(opts):
                if late:
                    shared['idempotency-key'] = 'changed'
                wire = {'idempotency-key':keys, 'x-stainless-retry-count':count}
                return SimpleNamespace(url=SimpleNamespace(path='/v1/threads'),
                                       headers=SimpleNamespace(get_list=wire.get))
            source, _ = client(base_url=SimpleNamespace(path='/v1/'), _build_request=build,
                               _custom_headers=shared)
            scoped = single_write_client(source)
            opts = SimpleNamespace(headers={b'Idempotency-Key': b'local'})
            if not late and count == ['0'] and keys == ['local']:
                scoped._build_request(opts)
            else:
                with self.assertRaisesRegex(ValueError, 'operation headers'):
                    scoped._build_request(opts)

    def test_gateway_named_responses_keeps_other_resources(self):
        headers = {'OpenAI-Beta':'assistants=v2'}
        for prefix in ('/responses/v1/', '/partner/responses/v1/'):
            base = SimpleNamespace(path=prefix)
            wire = {'idempotency-key':[], 'x-stainless-retry-count':['0']}
            build = Mock(return_value=SimpleNamespace(url=SimpleNamespace(path=prefix+'threads'),
                                                      headers=SimpleNamespace(get_list=wire.get)))
            source, _ = client(base_url=base, _build_request=build, _custom_headers=headers)
            scoped = single_write_client(source)
            scoped._build_request(options(path='/threads'))
            build.assert_called_once()

    def test_only_response_writes_and_input_pages_reject_inherited_beta(self):
        for key in ('OpenAI-Beta', b'openai-beta'):
            for path in ('/responses', '/./responses', '/v1/responses', '/responses?beta=true', '/responses/compact',
                         '/responses/input_tokens?beta=true', '/responses/resp_x/cancel'):
                get = Mock()
                source, send = client(_custom_headers={key:'responses_multi_agent=v1'}, get=get)
                with self.assertRaisesRegex(ValueError, 'OpenAI-Beta'):
                    single_write_client(source).request(str, options(path=path))
                with self.assertRaisesRegex(ValueError, 'OpenAI-Beta'):
                    read_response_input_page(source, 'resp_x', beta=True)
                get.assert_not_called()
                send.assert_not_called()
            other, _ = client(_custom_headers={key:'assistants=v2'})
            self.assertEqual(single_write_client(other).request(str, options(path='/threads')), 'answer')

    def test_overrides_do_not_reenable_redirects_or_retries(self):
        for method in ('POST', 'delete', 'PUT', 'patch'):
            with self.subTest(method=method):
                source, send = client()
                call = single_write_client(source)
                req = options(method)
                self.assertEqual(call.request(str, req, stream=True), 'answer')
                send.assert_called_once_with(str, req, stream=True)
                self.assertEqual(req.max_retries, 0)
                self.assertIs(req.follow_redirects, False)
                source.with_options.assert_called_once_with(max_retries=0)
                self.assertEqual(source.max_retries, 3)

    def test_concurrent_calls_reserve_only_one_attempt(self):
        source, send = client()
        call = single_write_client(source)

        def submit(_):
            try:
                return call.request(str, options())
            except ValueError as exc:
                self.assertIn('already used', str(exc))
                return None

        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(list(workers.map(submit, range(12))).count('answer'), 1)
        send.assert_called_once()

    def test_a_lost_reply_consumes_the_view(self):
        source, send = client()
        send.side_effect = TimeoutError('lost')
        call = single_write_client(source)
        with self.assertRaises(TimeoutError):
            call.request(str, options())
        with self.assertRaisesRegex(ValueError, 'already used'):
            call.request(str, options())
        send.assert_called_once()

    def test_changed_http_defaults_prevent_a_single_write(self):
        http = SimpleNamespace(params={})
        build = Mock()
        source, send = client(_client=http, _build_request=build)
        view = single_write_client(source)
        http.params['beta'] = 'true'
        with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
            view._build_request(options('delete', '/responses/resp_a'))
        build.assert_not_called()
        send.assert_not_called()
        self.assertEqual(http.params, {'beta': 'true'})

    def test_query_from_base_sdk_or_transport_is_rejected(self):
        for kwargs in [dict(base_url='https://q4t.invalid/v1#frag'),
                       dict(base_url='https://q4t.invalid/v1?extra=1'),
                       dict(default_query={'extra':'1'}),
                       dict(_client=SimpleNamespace(params={'extra':'1'}))]:
            source, send = client(**kwargs)
            with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                single_write_client(source)
            send.assert_not_called()

    def test_ordinary_generated_methods_validate_before_url_interpolation(self):
        for method in ('delete', 'cancel'):
            for rid in ('', None, 'resp_x?beta=true', 'resp_x/../resp_y', 'resp_' + 'a'*124):
                source, send = client()
                scoped = source.with_options.return_value
                scoped.responses = SimpleNamespace(_client=scoped, delete=Mock(), cancel=Mock())
                view = single_write_client(source)
                with self.assertRaisesRegex(ValueError, 'Invalid response ID'):
                    getattr(view.responses, method)(response_id=rid)
                with self.assertRaisesRegex(ValueError, 'already used'):
                    view.request(str, options('DELETE', '/responses/resp_x?beta=true'))
                send.assert_not_called()
        foreign = SimpleNamespace(_client=object(), delete=Mock(), cancel=Mock())
        with self.assertRaisesRegex(ValueError, 'private Responses'):
            single_write_client(client(responses=foreign)[0])

    def test_cancel_and_delete_validate_original_response_id_before_sending(self):
        for method, path in [('POST', '/responses/cancel'), ('DELETE', '/responses'),
                             ('DELETE', '/./responses/msg_other'),
                             ('POST', '/other/../responses/resp_x/cancel'),
                             ('POST', '/responses/resp_x/cancel/')]:
            source, send = client()
            with self.assertRaisesRegex(ValueError, 'Invalid response ID'):
                single_write_client(source).request(str, options(method, path))
            send.assert_not_called()
        for method, action in [('DELETE', ''), ('POST', '/cancel')]:
            for prefix in ('/responses/', '/v1/responses/'):
                for rid in ('', 'resp_', 'msg_other', 'resp_x%2F', 'resp_x/y', 'resp_' + 'a'*124):
                    source, send = client()
                    view = single_write_client(source)
                    with self.assertRaisesRegex(ValueError, 'Invalid response ID'):
                        view.request(str, options(method, prefix + rid + action))
                    with self.assertRaisesRegex(ValueError, 'already used'):
                        view.request(str, options(method, prefix + 'resp_ok' + action))
                    send.assert_not_called()
                for rid in ('resp_x', 'resp_' + 'a'*123):
                    source, send = client()
                    single_write_client(source).request(str, options(method, prefix + rid + action))
                    send.assert_called_once()
        source, send = client()
        single_write_client(source).request(str, options('POST', '/batches/batch_test/cancel'))
        send.assert_called_once()

    def test_only_fixed_beta_write_targets_can_embed_queries(self):
        for method, path in [('POST', '/responses'), ('DELETE', '/responses/resp_x'),
                             ('POST', '/responses/compact'), ('POST', '/responses/input_tokens'),
                             ('POST', '/responses/resp_x/cancel')]:
            source, send = client()
            req = options(method, path+'?beta=true')
            single_write_client(source).request(str, req)
            self.assertFalse(req.follow_redirects)
            self.assertEqual(req.max_retries, 0)
            send.assert_called_once()
        for method, path, params in [
                ('DELETE', '/responses', {}), ('PATCH', '/responses', {}),
                ('POST', '/responses/resp_x', {}), ('POST', '/responses/a/cancel', {}),
                ('POST', '/responses/resp_a%2Fb/cancel', {}), ('POST', '/batches', {}),
                ('POST', '/responses?beta=true', {}), ('POST', '/responses', {'beta': 'false'}),
                ('POST', '/responses?beta=false&', {}), ('POST', '/responses#frag', {})]:
            source, send = client()
            req = options(method, path+'?beta=true')
            req.params = params
            with self.assertRaisesRegex(ValueError, 'relative SDK'):
                single_write_client(source).request(str, req)
            send.assert_not_called()

    def test_no_read_retarget_or_unsupported_transport(self):
        for req in [options('GET'), options(path='https://other.invalid/'),
                    options(path='//other.invalid'), options(path='/x?arg=1'),
                    options(path='/x#id'), options(path='/x\\y'),
                    SimpleNamespace(method='post', url='/x', max_retries=2),
                    SimpleNamespace(method='post', url='/x', follow_redirects=True)]:
            source, send = client()
            with self.assertRaises(ValueError):
                single_write_client(source).request(str, req)
            send.assert_not_called()

    def test_copy_would_drop_the_guard(self):
        source, send = client()
        view = single_write_client(source)
        for clone in (view.copy, view.with_options):
            with self.assertRaisesRegex(ValueError, 'Configure options'):
                clone(max_retries=2)
        with self.assertRaisesRegex(ValueError, 'Configure options'):
            single_write_client(view)
        send.assert_not_called()

    def test_refuse_a_shared_client(self):
        source, send = client()
        source.with_options.return_value = source
        source.request = send
        with self.assertRaisesRegex(ValueError, 'private SDK'):
            single_write_client(source)
        self.assertIs(source.request, send)


class BatchSnapshot(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        request = dict(input_file_id='file_'+'b'*32, endpoint='/v1/responses', completion_window='24h',
                       metadata={'run':'1'}, output_expires_after=dict(anchor='created_at',seconds=3600))
        self.request = request
        self.job = dict(id='batch_'+'f'*32, object='batch', created_at=10, expires_at=86410,
                        metadata={'run':'1'}, input_file_id=request['input_file_id'],
                        endpoint=request['endpoint'], completion_window='24h', errors=None,
                        status='completed', in_progress_at=11, finalizing_at=12, completed_at=14,
                        model='fixture', request_counts=dict(total=2, completed=1, failed=1))
        self.files = []
        for lane, suffix, key in [('output','_output.jsonl','a'),('error','_errors.jsonl','c')]:
            ident = self.job[lane+'_file_id'] = 'file_'+key*32
            self.files.append(dict(id=ident,object='file',purpose='batch_output',status='processed',
                                   filename=self.job['id']+suffix,bytes=17,created_at=13,expires_at=3613))

    async def test_snapshot_uses_one_client_and_keeps_the_original_request(self):
        data = iter([self.job,*self.files])
        async def read(*args, **kwargs):
            self.request['metadata']['run']='2'
            self.request['output_expires_after']['seconds']=9000
            return response(next(data))
        get = AsyncMock(side_effect=read)
        source, _ = client(get=get)
        result = await read_batch_snapshot_async(source,self.request,batch_id=self.job['id'])
        self.assertEqual(result,dict(batch=self.job,files=self.files))
        source.with_options.assert_called_once_with(max_retries=0)
        self.assertEqual([c.args[0] for c in get.call_args_list],
                         ['/batches/'+self.job['id']]+['/files/'+f['id'] for f in self.files])
        for call in get.call_args_list:
            self.assertEqual(call.kwargs['options'],dict(headers={'X-Stainless-Raw-Response':'true'},
                                                         follow_redirects=False,max_retries=0))

    def test_snapshot_rejects_retargeted_inputs_before_read(self):
        source, _ = client()
        for ident,body in [(self.job['id']+'?x',self.request),
                           (self.job['id'],dict(self.request,q4t_replay_only=True))]:
            with self.assertRaises(ValueError):
                read_batch_snapshot(source,body,batch_id=ident)
        source.with_options.assert_not_called()

    def test_snapshot_preserves_capacity_failure_without_fetching_prefixes(self):
        job = dict(self.job,status='failed',failed_at=14,errors=dict(object='list',data=[
            dict(code='batch_output_capacity_exceeded',message='partial',line=2)]))
        del job['completed_at']
        get = Mock(return_value=response(job))
        source, _ = client(get=get)
        self.assertEqual(read_batch_snapshot(source,self.request,batch_id=job['id']),dict(batch=job,files=[]))
        self.assertEqual(get.call_count,1)

    def test_snapshot_rejects_the_first_bad_file_and_never_returns_a_prefix(self):
        for i in range(2):
            for update in (dict(id=self.files[1-i]['id']),dict(expires_at=3614),dict(status='deleted')):
                replies = [self.job,*self.files[:i],dict(self.files[i],**update)]
                get = Mock(side_effect=[response(v) for v in replies])
                source, _ = client(get=get)
                with self.assertRaises(ValueError):
                    read_batch_snapshot(source,self.request,batch_id=self.job['id'])
                self.assertEqual(get.call_count,i+2)

    def test_snapshot_propagates_read_errors(self):
        get = Mock(side_effect=[response(self.job),response(self.files[0]),OSError('lost')])
        source, _ = client(get=get)
        with self.assertRaisesRegex(OSError,'lost'):
            read_batch_snapshot(source,self.request,batch_id=self.job['id'])
        self.assertEqual(get.call_count,3)


class BatchLookup(unittest.IsolatedAsyncioTestCase):
    async def test_original_ttl_accepts_integer_numbers_without_rewriting(self):
        for raw in ('3600.0','3.6e3','2592000.0'):
            expires = dict(anchor='created_at',seconds=json.loads(raw))
            body = dict(self.request,output_expires_after=expires)
            for sync in (True,False):
                post = (Mock if sync else AsyncMock)(return_value=response(self.initial))
                source, _ = client(post=post)
                fn = recover_batch_write if sync else recover_batch_write_async
                task = fn(source,body,key='job',capabilities=self.caps)
                self.assertEqual(task if sync else await task,self.initial)
                sent = post.call_args.kwargs['body']['output_expires_after']['seconds']
                self.assertIs(type(sent),float)
                self.assertEqual(sent,expires['seconds'])

    def setUp(self):
        self.info = dict(header='Idempotency-Key', lookup_field='q4t_replay_only',
                         lookup_value=True, retention_seconds=86400, replay='current_resource',
                         match='same_client_key_target_and_body',
                         missing_receipt='stored_write_outcome_unknown')
        self.caps = dict(batches=dict(endpoint='/v1/batches', creation_receipt=self.info))
        self.request = dict(input_file_id='file_'+'a'*32, endpoint='/v1/responses', completion_window='24h')
        self.initial = dict(self.request, id='batch_'+'b'*32, object='batch', created_at=1, expires_at=86401,
                            status='validating', request_counts=dict(total=0, completed=0, failed=0),
                            errors=None, output_file_id=None, error_file_id=None, metadata=None)

    def lookup(self, reply, request=None):
        post = Mock(return_value=response(reply))
        source, _ = client(post=post)
        return recover_batch_write(source, request or self.request, key='job', capabilities=self.caps)

    def test_batch_inspects_raw_receipt_before_accepting_an_id(self):
        raw = json.dumps(self.initial)
        for code, headers, text in (
                (206, {}, raw), (200, {'content-length': '1'}, raw),
                (200, {'content-encoding': 'unknown'}, raw),
                (200, {}, r'{"\u0069d":null,' + raw[1:]),
                (200, {}, raw.replace('"total": 0', '"total": 1e-400'))):
            result = response(self.initial)
            wire = result.http_response
            wire.status_code = code
            wire.headers.update(headers)
            wire.content = text.encode()
            post = Mock(return_value=result)
            source, _ = client(post=post)
            with self.subTest(code=code, headers=headers), self.assertRaises(ValueError):
                recover_batch_write(source, self.request, key='job', capabilities=self.caps)
            post.assert_called_once()

    def test_invalid_lookup_never_opens_a_write_view(self):
        source, _ = client()
        for field in self.info:
            caps = dict(batches=dict(self.caps['batches'], creation_receipt=dict(self.info, **{field:None})))
            with self.subTest(field=field), self.assertRaises(ValueError):
                recover_batch_write(source, self.request, key='job', capabilities=caps)
        for key in (None, '', 'a,b', 'a\n', ' ', 'x'*256, '例'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                recover_batch_write(source, self.request, key=key, capabilities=self.caps)
        for delta in (dict(q4t_replay_only=False), dict(extra_body={}), dict(input_file_id='../x'),
                      dict(endpoint='/batches'), dict(completion_window='1h'), dict(metadata={'x':1}),
                      dict(metadata={'a':'x'*513}), dict(metadata={str(i):'' for i in range(17)}),
                      dict(metadata={'\udfff':'x'}), dict(output_expires_after=None),
                      *(dict(output_expires_after=dict(anchor='created_at', seconds=n))
                        for n in (True, 3599, 3600.1, 2592001))):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                recover_batch_write(source, dict(self.request, **delta), key='job', capabilities=self.caps)
        source.with_options.assert_not_called()

    async def test_snapshot_and_caller_owned_options(self):
        metadata = {'📋'*64:'📝'*512}
        expiry = dict(anchor='created_at', seconds=2592000)
        request = dict(self.request, metadata=metadata, output_expires_after=expiry)
        expected = dict(self.initial, metadata=metadata.copy())

        async def send(path, **opts):
            self.assertIsNot(opts['body']['metadata'], metadata)
            self.assertIsNot(opts['body']['output_expires_after'], expiry)
            return response(expected)

        post = AsyncMock(side_effect=send)
        source, _ = client(post=post)
        reply = await recover_batch_write_async(source, request, key='!'*255, capabilities=self.caps)
        self.assertEqual(reply, expected)
        headers = {'Idempotency-Key':'!'*255, 'X-Stainless-Raw-Response':'true'}
        post.assert_awaited_once_with('/batches', cast_to=object, body=dict(request, q4t_replay_only=True),
                                     options=dict(headers=headers, follow_redirects=False))
        self.assertNotIn('q4t_replay_only', request)

    def test_cancel_during_finalization_and_capacity_failure(self):
        running = dict(self.initial, model='q4t', in_progress_at=2, request_counts=dict(total=1, completed=1, failed=0))
        cancelling = dict(running, status='cancelling', finalizing_at=3, cancelling_at=4)
        self.assertEqual(self.lookup(cancelling), cancelling)
        self.assertEqual(self.lookup(dict(cancelling, status='finalizing'))['cancelling_at'], 4)
        err = dict(code='batch_output_capacity_exceeded', line=1, message='full')
        failed = dict(cancelling, status='failed', failed_at=5, errors=dict(object='list', data=[err]))
        self.assertEqual(self.lookup(failed), failed)
        for invalid in (dict(self.initial, model=False), dict(self.initial, cancelling_at=2),
                        dict(cancelling, status='completed', completed_at=5, output_file_id='file_'+'c'*32),
                        dict(failed, errors=dict(object='list', data=[dict(err, line=2)])),
                        dict(failed, errors=dict(object='list', data=[dict(err, code='conflict')]))):
            with self.assertRaisesRegex(ValueError, 'Inconsistent'):
                self.lookup(invalid)

    def test_transport_error_preserved_without_a_second_attempt(self):
        failure = TimeoutError('outcome unknown')
        post = Mock(side_effect=failure)
        source, _ = client(post=post)
        with self.assertRaises(TimeoutError) as exc:
            recover_batch_write(source, self.request, key='job', capabilities=self.caps)
        self.assertIs(exc.exception, failure)
        post.assert_called_once()
        source.with_options.assert_called_once()


class VerifiedFiles(unittest.IsolatedAsyncioTestCase):
    file_id = 'file_'+'a'*32
    data = b'abc\x00\xff'
    params = dict(expected_bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    headers = {'content-type':'application/octet-stream'}

    def api(self, stream):
        content = Mock(return_value=stream)
        files = SimpleNamespace(with_streaming_response=SimpleNamespace(content=content))
        return client(files=files)[0], content

    def test_invalid_or_over_budget_download_stops_before_sdk(self):
        api, _ = self.api(None)
        for changes in [dict(expected_bytes=True), dict(expected_bytes=-1), dict(expected_bytes=8*2**30+1),
                        dict(sha256='a'*63), dict(sha256='0'*64+'\n'), dict(expected_bytes=1.0),
                        dict(sha256=None), dict(sha256='from_origin')]:
            with self.assertRaises(ValueError):
                verify_file_content(api, self.file_id, **dict(self.params, **changes))
            with self.assertRaises(ValueError):
                read_verified_file(api, self.file_id, max_bytes=5, **dict(self.params, **changes))
        for budget in [None, False, -1, 4]:
            with self.assertRaises(ValueError):
                read_verified_file(api, self.file_id, max_bytes=budget, **self.params)
        for file_id in [None, 'wrong', self.file_id+'?x', self.file_id+'/other']:
            with self.assertRaises(ValueError):
                read_verified_file(api, file_id, max_bytes=5, **self.params)
        api.with_options.assert_not_called()

    def test_payload_requires_eof_and_closes_on_header_or_byte_error(self):
        for bad in [None,'coding','range','length','wrong','long','short','error','chunk']:
            output = SimpleNamespace(status_code=200, headers=dict(self.headers))
            if bad=='coding':
                output.headers['content-encoding'] = 'gzip'
            if bad=='range':
                output.headers['content-range'] = 'bytes 0-4/5'
            if bad=='length':
                output.headers['content-length'] = '5, 5'

            def pieces():
                self.assertNotIn(bad, ('coding','range','length'))
                if bad=='chunk':
                    yield 'text'
                yield self.data[:2]
                if bad!='short':
                    yield b'c01' if bad=='wrong' else self.data[2:]
                if bad=='long':
                    yield b'!'
                    self.fail('read past the limit')
                if bad=='error':
                    raise OSError('interrupted after exact length')
            output.iter_bytes = pieces
            stream = MagicMock()
            stream.__enter__.return_value = output
            api, content = self.api(stream)
            if bad:
                with self.assertRaises(OSError if bad=='error' else ValueError):
                    read_verified_file(api, self.file_id, max_bytes=5, **self.params)
            else:
                self.assertEqual(read_verified_file(api, self.file_id, max_bytes=5, **self.params),self.data)
            content.assert_called_once_with(self.file_id, extra_headers={'Accept-Encoding':'identity'})
            stream.__exit__.assert_called_once()

    async def test_cancel_after_last_expected_byte_cannot_deliver(self):
        for read in (False, True):
            ready = asyncio.Event()
            async def blocks():
                yield self.data
                ready.set()
                await asyncio.Event().wait()
            stream = MagicMock()
            stream.__aenter__.return_value = SimpleNamespace(status_code=200,headers=self.headers,iter_bytes=blocks)
            api, content = self.api(stream)
            call = (read_verified_file_async(api,self.file_id,max_bytes=5,**self.params) if read else
                    verify_file_content_async(api,self.file_id,**self.params))
            task = asyncio.create_task(call)
            await asyncio.wait_for(ready.wait(),1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            content.assert_called_once()
            stream.__aexit__.assert_awaited_once()


class UploadLookup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.spec = dict(bytes=3, filename='资料.txt', mime_type='text/plain', purpose='user_data')
        self.info = dict(header='Idempotency-Key', lookup_query='q4t_replay_only=true',
                         retention_seconds=86400, operations=['create', 'parts'],
                         replay='current_upload_or_pending_part', missing_receipt='stored_write_outcome_unknown')
        self.service = dict(profile='q4t-uploads-v1', endpoint='/v1/uploads', create=True, creation_receipt=self.info)
        self.row = dict(id='upload_'+'a'*32, object='upload', bytes=3, filename='资料.txt',
                        purpose='user_data', created_at=3, expires_at=3603, status='pending')
        self.opts = dict(key='create', capabilities=dict(uploads=self.service), upload_id=self.row['id'])

    async def test_create_upload_requires_a_key_and_applicable_caps(self):
        source, _ = client()
        service = dict(self.service, max_bytes=3, expires_seconds=3600)
        for changes, key, body in [
            ({}, '', self.spec), ({}, 'a b', self.spec), ({}, 'a,b', self.spec),
            ({'expires_seconds': 60}, 'k', self.spec), ({'max_bytes': 2}, 'k', self.spec),
            ({'max_bytes': True}, 'k', self.spec), ({'creation_receipt': None}, 'k', self.spec),
            ({}, 'k', dict(self.spec, bytes=3.2)), ({}, 'k', dict(self.spec, q4t_replay_only=True)),
            ({}, 'k', dict(self.spec, expires_after=dict(anchor='created_at',seconds=3599))),
        ]:
            with self.assertRaises(ValueError):
                await create_upload_once_async(source, body, key=key,
                                               capabilities=dict(uploads=dict(service, **changes)))
        source.with_options.assert_not_called()

    async def test_create_upload_requires_pending_and_the_original_size(self):
        caps = dict(uploads=dict(self.service, max_bytes=3, expires_seconds=3600))
        def source(op):
            return client(uploads=SimpleNamespace(with_raw_response=SimpleNamespace(create=op)))[0]

        submit = AsyncMock(return_value=response(self.row))
        spec = dict(self.spec, expires_after=dict(anchor='created_at', seconds=3600))
        row = await create_upload_once_async(source(submit), spec, key='k', capabilities=caps)
        self.assertEqual(row, self.row)
        submit.assert_awaited_once_with(**spec, extra_headers={'Idempotency-Key':'k'})
        for changes in [dict(bytes=True), dict(bytes=2), dict(filename='altered'), dict(expires_at=3602),
                        dict(status='expired'), dict(status='cancelled'), dict(file=None)]:
            create = Mock(return_value=response(dict(self.row, **changes)))
            with self.assertRaises(ValueError):
                create_upload_once(source(create), spec, key='k', capabilities=caps)
            create.assert_called_once()

    def test_recovered_file_must_predate_the_upload_deadline(self):
        for time in (3602,3603,3604):
            file = dict(id='file_'+'b'*32, object='file', created_at=time, filename=self.spec['filename'],
                        bytes=3, purpose='user_data', status='processed')
            row = dict(self.row, status='completed', file=file)
            source = client(post=Mock(return_value=response(row)))[0]
            if time < 3603:
                self.assertEqual(recover_upload_write(source, self.spec, **self.opts), row)
            else:
                with self.assertRaises(ValueError):
                    recover_upload_write(source, self.spec, **self.opts)

    async def test_complete_verification_checks_originals_and_known_id_before_get(self):
        opts = dict(self.opts, file_id='file_'+'a'*32, sha256=hashlib.sha256(b'abc').hexdigest())
        source = client()[0]
        for changed in [dict(upload_id=None), dict(file_id='bad'), dict(sha256=None),
                        dict(sha256=opts['sha256']+'\n'), dict(capabilities={})]:
            with self.assertRaises(ValueError):
                verify_completed_upload(source, self.spec, **dict(opts, **changed))
            with self.assertRaises(ValueError):
                await verify_completed_upload_async(source, self.spec, **dict(opts, **changed))
        source.with_options.assert_not_called()
        file = dict(id='file_'+'b'*32, object='file', created_at=4, filename=self.spec['filename'],
                    bytes=3, purpose='user_data', status='processed')
        for reply in [self.row, dict(self.row, status='completed', file=file)]:
            post = AsyncMock(return_value=response(reply))
            source = client(post=post)[0]
            with self.assertRaisesRegex(ValueError, 'unconfirmed'):
                await verify_completed_upload_async(source, self.spec, **opts)
            post.assert_awaited_once()
            source.with_options.assert_called_once()

    def test_verified_completion_streams_the_original_even_if_file_id_was_lost(self):
        file = dict(id='file_'+'b'*32, object='file', created_at=4, filename=self.spec['filename'],
                    bytes=3, purpose='user_data', status='processed')
        row = dict(self.row, status='completed', file=file)
        for chunks in [(b'a', b'bc'), (b'bc', b'a')]:
            stream = MagicMock()
            stream.__enter__.return_value = SimpleNamespace(
                status_code=200, headers={'content-type':'application/octet-stream'},
                iter_bytes=lambda: iter(chunks))
            content = Mock(return_value=stream)
            files = SimpleNamespace(with_streaming_response=SimpleNamespace(content=content))
            source = client(post=Mock(return_value=response(row)), files=files)[0]
            digest = hashlib.sha256(b'abc').hexdigest()
            opts = dict(self.opts, file_id=None, sha256=digest)
            if chunks[0] == b'a':
                result = verify_completed_upload(source, self.spec, **opts)
                self.assertEqual(result, dict(upload=row, content=dict(file_id=file['id'], bytes=3,
                                                                       sha256=digest)))
            else:
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    verify_completed_upload(source, self.spec, **opts)
            stream.__exit__.assert_called_once()
            content.assert_called_once_with(file['id'], extra_headers={'Accept-Encoding':'identity'})

    def multipart(self):
        files = dict(profile='q4t-files-v1', endpoint='/v1/files', create=True, multipart=True, max_file_bytes=4,
                     creation_receipt=dict(header='Idempotency-Key', lookup_query='q4t_replay_only=true',
                                           retention_seconds=86400, match='same_client_key_metadata_and_file_bytes',
                                           missing_receipt='stored_write_outcome_unknown'))
        caps = dict(files=files, uploads=dict(self.service, parts=True, max_part_bytes=4))
        spec = dict(self.spec, data=b'a\x00b')
        del spec['bytes']
        return spec, caps

    async def test_multipart_needs_original_fields_and_an_advertised_receipt(self):
        spec, caps = self.multipart()
        source, _ = client()
        for original in [dict(spec, data=bytearray(3)), dict(spec, data=b'12345'), dict(spec, bytes=3),
                         dict(spec, mime_type='text/plain\r\nX: header'), dict(spec, filename='x"y'),
                         dict(spec, expires_after=None), dict(spec, purpose='batch')]:
            with self.assertRaises(ValueError):
                create_file_once(source, original, key='f', capabilities=caps)
            with self.assertRaises(ValueError):
                await recover_file_write_async(source, original, key='f', capabilities=caps)
        for key, capabilities in [('k', {}), ('a,b', caps), ('', caps)]:
            with self.assertRaises(ValueError):
                recover_file_write(source, spec, key=key, capabilities=capabilities)
            with self.assertRaises(ValueError):
                add_upload_part_once(source, b'abc', upload_id=self.row['id'], key=key, capabilities=capabilities)
        for data in [None, 'abc', b'12345', bytearray(3)]:
            with self.assertRaises(ValueError):
                await recover_upload_part_async(source, data, key='k', upload_id=self.row['id'], capabilities=caps)
        source.with_options.assert_not_called()

    async def test_multipart_single_lookup_checks_file_and_parent(self):
        spec, caps = self.multipart()
        file = dict(id='file_'+'c'*32, object='file', created_at=4, filename=spec['filename'],
                    bytes=3, purpose='user_data', status='processed')
        part = dict(id='part_'+'d'*32, object='upload.part', created_at=5, upload_id=self.row['id'])
        create = AsyncMock(return_value=response(file))
        resource = SimpleNamespace(with_raw_response=SimpleNamespace(create=create))
        source, _ = client(files=resource, _build_request=Mock(), base_url='https://example.invalid/v1/')
        self.assertEqual(await create_file_once_async(source, spec, key='f', capabilities=caps), file)
        create.assert_awaited_once_with(file=(spec['filename'],b'a\x00b','text/plain'), purpose='user_data',
                                        extra_headers={'Idempotency-Key':'f'}, extra_query={})
        opts = dict(key='p', upload_id=self.row['id'], capabilities=caps)
        def parts(call):
            item = SimpleNamespace(with_raw_response=SimpleNamespace(create=call))
            return client(uploads=SimpleNamespace(parts=item), _build_request=Mock(),
                          base_url='https://example.invalid/v1/')[0]
        add = AsyncMock(return_value=response(part))
        self.assertEqual(await add_upload_part_once_async(parts(add), b'abc', **opts), part)
        lookup = Mock(return_value=response(part))
        self.assertEqual(recover_upload_part(parts(lookup), b'abc', part_id=part['id'], **opts), part)
        lookup.assert_called_once_with(self.row['id'], data=b'abc', extra_headers={'Idempotency-Key':'p'},
                                       extra_query={'q4t_replay_only':'true'})
        wrong = Mock(return_value=response(dict(part, upload_id='upload_'+'e'*32)))
        with self.assertRaises(ValueError):
            recover_upload_part(parts(wrong), b'abc', **opts)
        wrong.assert_called_once()

    def test_multipart_lost_query_does_not_create(self):
        spec, caps = self.multipart()
        class URL(str):
            path = '/v1/files'
        wire = SimpleNamespace(url=URL('https://example.invalid/v1/files'), method='POST',
                               headers=SimpleNamespace(get_list={'idempotency-key':['f'],
                                                                'x-stainless-retry-count':['0']}.get,
                                                       get={'content-type':'multipart/form-data; boundary=x'}.get))
        build = Mock(return_value=wire)
        create = Mock()
        source, _ = client(files=SimpleNamespace(with_raw_response=SimpleNamespace(create=create)),
                           _build_request=build, base_url='https://example.invalid/v1/')
        def stripped(**opts):
            source.with_options.return_value._build_request(SimpleNamespace(headers=opts['extra_headers']))
            self.fail('missing receipt selector reached transport')
        create.side_effect = stripped
        with self.assertRaisesRegex(ValueError, 'multipart request'):
            recover_file_write(source, spec, key='f', capabilities=caps)
        build.assert_called_once()

    def test_first_completion_preserves_repeated_parts_and_digest(self):
        part = 'part_' + 'a'*32
        original = dict(part_ids=[part,'part_'+'b'*32,part], md5='Ab'*16)
        file = dict(id='file_'+'c'*32, object='file', created_at=4, purpose='user_data',
                    filename='资料.txt', bytes=3, status='processed')
        row = dict(self.row, status='completed', file=file)
        post = Mock(return_value=response(row))
        upload = row['id']
        for body in [original, dict(part_ids=[part])]:
            self.assertEqual(complete_upload_once(client(post=post)[0], self.spec, upload_id=upload,
                                                  completion=body), row)
            post.assert_called_with('/uploads/'+upload+'/complete', cast_to=object, body=body,
                                    options={'headers':{'X-Stainless-Raw-Response':'true'}})
        self.assertEqual(post.call_count, 2)

    async def test_bad_completion_does_not_send(self):
        source, _ = client()
        part = 'part_'+'b'*32
        for body in [None, {}, dict(part_ids=[]), dict(part_ids=[part]*8193), dict(part_ids=[part,None]),
                     dict(part_ids=[part],md5=None), dict(part_ids=[part],md5='f'*31), dict(part_ids=[part],x=1)]:
            with self.assertRaises(ValueError):
                await complete_upload_once_async(source, self.spec, upload_id=self.row['id'], completion=body)
        source.with_options.assert_not_called()

    async def test_upload_action_must_match_status_and_never_replays(self):
        upload = self.row['id']
        for status in ('cancelled', 'expired'):
            value = dict(self.row, status=status)
            post = Mock(return_value=response(value))
            self.assertEqual(cancel_upload_once(client(post=post)[0], self.spec, upload_id=upload), value)
            post.assert_called_once_with('/uploads/'+upload+'/cancel', cast_to=object,
                                         options={'headers':{'X-Stainless-Raw-Response':'true'}})
            with self.assertRaises(ValueError):
                complete_upload_once(client(post=post)[0], self.spec, upload_id=upload,
                                     completion=dict(part_ids=['part_'+'c'*32]))
        failure = TimeoutError('unknown')
        post = AsyncMock(side_effect=[response(self.row), failure])
        source, _ = client(post=post)
        with self.assertRaises(ValueError):
            await cancel_upload_once_async(source, self.spec, upload_id=upload)
        with self.assertRaises(TimeoutError):
            await cancel_upload_once_async(source, self.spec, upload_id=upload)
        self.assertEqual(post.await_count, 2)

    def test_no_request_without_original_or_receipt_support(self):
        source, _ = client()
        for field in self.info:
            service = dict(self.service, creation_receipt=dict(self.info, **{field: None}))
            with self.subTest(field=field), self.assertRaises(ValueError):
                recover_upload_write(source, self.spec, **dict(self.opts, capabilities=dict(uploads=service)))
        for delta in (dict(upload_id=''), dict(upload_id='upload_A'), dict(key='a,b'), dict(capabilities={})):
            with self.assertRaises(ValueError):
                recover_upload_write(source, self.spec, **dict(self.opts, **delta))
        for delta in (dict(bytes=True), dict(bytes=2**33+1), dict(filename='例'*342), dict(mime_type='\0'),
                      *(dict(bytes=n) for n in (3.5, float('inf'), float('nan'))),
                      *(dict(expires_after=dict(anchor='created_at', seconds=n))
                        for n in (True, 3600.1, float('-inf'), float('nan'), 2592001.0)),
                      dict(purpose='batch'), dict(q4t_replay_only=False), dict(expires_after=None)):
            with self.assertRaises(ValueError):
                recover_upload_write(source, dict(self.spec, **delta), **self.opts)
        source.with_options.assert_not_called()

    def test_status_and_known_id_are_binding(self):
        for delta in (dict(id='upload_'+'b'*32), dict(status='completed'), dict(file=None),
                      dict(bytes=4), dict(expires_at=3604), dict(status='cancelled', file={})):
            post = Mock(return_value=response(dict(self.row, **delta)))
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                recover_upload_write(client(post=post)[0], self.spec, **self.opts)
            post.assert_called_once()

    async def test_integral_json_numbers_in_the_original_body(self):
        request = dict(self.spec, bytes=3.0, expires_after=dict(anchor='created_at', seconds=3.6e3))
        for asynchronous in (False, True):
            call = recover_upload_write_async if asynchronous else recover_upload_write
            post = (AsyncMock if asynchronous else Mock)(return_value=response(self.row))
            result = call(client(post=post)[0], request, **self.opts)
            self.assertEqual(await result if asynchronous else result, self.row)
            post.assert_called_once()
            sent = post.call_args.kwargs['body']
            self.assertIs(type(sent['bytes']), float)
            self.assertIs(type(sent['expires_after']['seconds']), float)

    async def test_completion_clock_and_snapshot(self):
        file = dict(id='file_'+'b'*32, object='file', created_at=7, status='processed',
                    bytes=3, filename='资料.txt', purpose='user_data', expires_at=3607)
        self.spec['expires_after'] = dict(anchor='created_at', seconds=3600)
        expected = dict(self.row, status='completed', file=file)

        async def send(path, **opts):
            self.assertEqual(path, '/uploads')
            self.assertEqual(opts['options']['headers']['Idempotency-Key'], 'create')
            self.assertEqual(opts['body'], dict(self.spec, q4t_replay_only=True))
            self.spec['expires_after']['seconds'] = 3900
            return response(expected)

        result = await recover_upload_write_async(client(post=send)[0], self.spec, **self.opts)
        self.assertEqual(result, expected)
        self.assertNotIn('q4t_replay_only', self.spec)
        with self.assertRaises(ValueError):
            recover_upload_write(client(post=lambda *a, **k: response(expected))[0], self.spec, **self.opts)
