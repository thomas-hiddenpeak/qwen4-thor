import hashlib
import hmac
import json
import unittest
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

from tools.serve_responses.stream_client import (
    _check_event_record, _check_schema_value, _receipt_json, _write_value_matches,
    AssistantStreamError, ResponsePending, ResponseStreamCursor, ResponseStreamError, ResponseStreamProtocolError,
    read_assistant_messages, read_assistant_messages_async,
    read_response_resource, read_response_terminal, read_response_terminal_async, response_client_calls,
    response_mcp_decisions, response_structured_text, response_tool_outputs, verified_response_tool_submission,
    recover_stored_response, recover_stored_response_async,
    recover_stored_write, recover_stored_write_async,
    retrieve_stored_response, retrieve_stored_response_async,
    resume_stored_response, resume_stored_response_async,
    replay_stored_response, replay_stored_response_async,
    CANCELLATION_INCLUDE, cancel_background_response, cancel_background_response_async)


class StoredWriteLookupTests(unittest.IsolatedAsyncioTestCase):
    root = '/v1/conversations'
    target = root + '/conv_x/items'
    receipt = dict(header='Idempotency-Key', match='same_client_key_target_and_body',
                   lookup_field='q4t_replay_only', lookup_value=True,
                   missing_receipt='stored_write_outcome_unknown',
                   post_paths=[root, root + '/{conversation_id}', root + '/{conversation_id}/items',
                               '/v1/chat/completions/{completion_id}'])

    def options(self, **overrides):
        caps = dict(application_state=dict(stored_write_receipts=dict(self.receipt, **overrides)))
        return dict(capabilities=caps, key='test-key')

    async def test_check_target_capabilities_body_and_key_before_any_sdk_call(self):
        from unittest.mock import Mock
        client = Mock()
        valid = dict(target=self.target, request=dict(items=[]), **self.options())
        changes = [dict(target=s) for s in (
            'http://example.invalid/v1/conversations', self.root + '/../../items',
            self.root + '/%2e%2e/items', self.target + '\n', self.target + '#item',
            self.target + '?limit=1', self.target + '?include=x', self.target + '?include%ZZ=bad',
            self.target + '?include=file_search_call.results&include[]=file_search_call.results',
            '/v1/responses', '/v1/chat/completions')]
        changes += [dict(key=k) for k in ('', 'bad,duplicate', 'a\n', None, 'a' * 256)]
        changes += [self.options(**c) for c in (
            dict(post_paths=[self.root]), dict(post_paths=self.receipt['post_paths'][2]),
            dict(match='same_key'), dict(lookup_value=1), dict(lookup_field='retry'),
            dict(header='X-Other'), dict(missing_receipt=None))]
        changes += [dict(request=r) for r in (
            None, {}, dict(items=None), dict(items=[{}]*21), dict(items=[None]),
            dict(items=[], q4t_replay_only=True), dict(items=[], extra_body={}))]
        changes += [dict(target=self.root, request=dict(metadata=m))
                    for m in (0, [], {'k': 1}, {'k' * 65: 'v'}, {'k': 'v' * 513})]
        for change in changes:
            with self.subTest(change=change):
                args = valid | change
                with self.assertRaises(ResponseStreamProtocolError):
                    recover_stored_write(client, **args)
                with self.assertRaises(ResponseStreamProtocolError):
                    await recover_stored_write_async(client, **args)
        self.assertFalse(client.mock_calls)

    async def test_stored_append_checks_only_the_retained_results_locally(self):
        from unittest.mock import AsyncMock, Mock
        row = dict(type='function_call_output', id='__proto__', status='completed',
                   call_id='original', output=[dict(type='input_text', text='answer')])
        page = dict(object='list', data=[row], has_more=False, first_id=row['id'], last_id=row['id'])
        body = dict(items=[dict(id=row['id'], type=None)])
        local = deepcopy([row])
        sdk = Mock()
        post = sdk.with_options.return_value
        post.post.return_value = page
        result = recover_stored_write(sdk, self.target, body, stored_tool_items=local, **self.options())
        self.assertEqual(result, page)
        self.assertEqual(post.post.call_args.kwargs['body'], dict(body, q4t_replay_only=True))
        self.assertEqual(local, [row])
        for field in (dict(call_id='other'), dict(output='changed'), dict(status='incomplete')):
            post.post.return_value = dict(page, data=[dict(row, **field)])
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(sdk, self.target, body, stored_tool_items=local, **self.options())
        self.assertEqual(post.post.call_count, 4)

        async def mutate(*args, **kwargs):
            local[0]['output'][0]['text'] = 'later'
            return page

        post.post = AsyncMock(side_effect=mutate)
        result = await recover_stored_write_async(sdk, self.target, body, stored_tool_items=local, **self.options())
        self.assertEqual(result, page)
        post.post.assert_awaited_once()
        self.assertEqual(body, dict(items=[dict(id='__proto__', type=None)]))

    async def test_conflicting_or_invalid_saved_append_results_never_send(self):
        from unittest.mock import Mock
        client = Mock()
        row = dict(id='out', type='function_call_output', call_id='a', status='completed', output='42')
        reference = dict(id='out')
        cases = [([reference], value) for value in (
            [], [None], {}, [dict(row, call_id='')], [dict(row, call_id=1)],
            [dict(row, output='\ud800')], [dict(row, output=[dict(type='input_text', text='\udfff')])],
            [dict(row, output=42)], [dict(row, id='unknown')], [dict(row, type='function_call')])]
        cases += [([reference, dict(id='other')], [row, row]), ([reference, reference], [row]),
                  ([dict(reference, extra=True)], [row]), ([dict(row, output='other')], [row]),
                  ([dict(row, call_id='wrong')], [row])]
        for items, saved in cases:
            kwargs = dict(stored_tool_items=saved, **self.options())
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.target, dict(items=items), **kwargs)
            with self.assertRaises(ResponseStreamProtocolError):
                await recover_stored_write_async(client, self.target, dict(items=items), **kwargs)
        with self.assertRaises(ResponseStreamProtocolError):
            recover_stored_write(client, self.root, dict(items=[reference]), stored_tool_items=[row], **self.options())
        self.assertFalse(client.mock_calls)

    async def test_screenshot_append_binds_saved_action_and_original_source(self):
        from copy import deepcopy
        from unittest.mock import AsyncMock, Mock
        check = dict(id='confirm', code=None)
        call = dict(id='a', type='computer_call', call_id='c', action=dict(type='screenshot'),
                    pending_safety_checks=[check], status='completed')
        shot = dict(type='computer_screenshot', image_url='https://example.invalid/a')
        result = dict(id='b', type='computer_call_output', call_id='c', status='completed',
                      output=shot, acknowledged_safety_checks=[check])
        hidden = dict(result, output=dict(type='computer_screenshot'))
        page = dict(object='list', data=[call, hidden], first_id='a', last_id='b', has_more=False)
        body = dict(items=[dict(id='a'), dict(id='b')])
        sdk, originals = Mock(), deepcopy([call, result])
        post = sdk.with_options.return_value.post = AsyncMock()
        visible = self.target + '?include[]=computer_call_output.output.image_url'

        async def reply(path, **options):
            self.assertEqual(options['body'], dict(body, q4t_replay_only=True))
            originals[0]['action']['type'] = 'wait'
            return page

        post.side_effect = reply
        self.assertEqual(await recover_stored_write_async(
            sdk, self.target, body, stored_tool_items=originals, **self.options()), page)
        with self.assertRaises(ResponseStreamProtocolError):
            await recover_stored_write_async(sdk, self.target, body, stored_tool_items=originals, **self.options())
        post.side_effect = None
        post.return_value = page
        with self.assertRaises(ResponseStreamProtocolError):
            await recover_stored_write_async(sdk, visible, body, **self.options())
        for bad in (dict(shot, file_id='f'), dict(shot, image_url='AB=='), hidden['output']):
            with self.assertRaises(ResponseStreamProtocolError):
                await recover_stored_write_async(sdk, self.target,
                    dict(items=[call, dict(result, output=bad)]), **self.options())
        with self.assertRaises(ResponseStreamProtocolError):
            await recover_stored_write_async(sdk, visible, body, stored_tool_items=[hidden], **self.options())
        self.assertEqual(post.await_count, 6)
        self.assertIn('image_url', shot)

    def test_keyed_append_retains_old_annotation_and_score_for_audit(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        from unittest.mock import Mock

        part = dict(type='output_text', text='x', annotations=[dict(type='file_path', file_id='f', index=0.5)],
                    logprobs=[dict(token='x', bytes=[256], logprob=0.01, top_logprobs=[])])
        row = dict(id='msg_a', type='message', role='assistant', status='completed', content=[part])
        page = dict(object='list', data=[row], first_id='msg_a', last_id='msg_a', has_more=False)
        target = self.target + '?include=message.output_text.logprobs'
        sdk = Mock()
        sdk.with_options.return_value.post.side_effect = lambda *a, **kw: _checked_recovery_json(
            raw, None, write_receipt=True)
        original = deepcopy(row)
        for valid in (True, False):
            if not valid:
                part['logprobs'][0]['logprob'] = 0.02
            text = json.dumps(page)
            wire = SimpleNamespace(status_code=200, content=text.encode(), headers={'content-type':'application/json'})
            raw = SimpleNamespace(http_response=wire, parse=lambda:json.loads(text))
            with self.assertRaises(ResponseStreamProtocolError):
                _checked_recovery_json(raw, 'resp_a')
            if valid:
                self.assertEqual(recover_stored_write(sdk, target, dict(items=[original]), **self.options()), page)
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    recover_stored_write(sdk, target, dict(items=[original]), **self.options())

    def test_keyed_append_rejects_rounded_rewrites(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        from unittest.mock import Mock

        part = dict(type='output_text', text='x', annotations=[dict(type='file_path', file_id='f', index=1)],
                    logprobs=[dict(token='x', bytes=[120], logprob=0,
                                   top_logprobs=[dict(token='y', bytes=[121], logprob=-0.3)])])
        row = dict(id='msg_a', type='message', role='assistant', status='completed', content=[part])
        page = dict(object='list', data=[row], first_id='msg_a', last_id='msg_a', has_more=False)
        target = self.target + '?include=message.output_text.logprobs'
        sdk = Mock()
        sdk.with_options.return_value.post.side_effect = lambda *a, **kw: _checked_recovery_json(
            raw, None, write_receipt=True)
        body = dict(items=[deepcopy(row)])
        source = json.dumps(page, separators=(',', ':'))
        for key, token, ok in [('"index":1', '"index":1e0', True),
                               ('"index":1', '"index":1.00000000000000001', False),
                               ('"logprob":0', '"logprob":1e-400', False),
                               ('"logprob":0', '"logprob":-1e-400', False),
                               ('[120]', '[120.000000000000001]', False),
                               ('[121]', '[121.000000000000001]', False),
                               ('-0.3', '-0.29999999999999999', True),
                               ('-0.3', '-0.30000000000000001', False)]:
            with self.subTest(token=token):
                text = source.replace(key, token)
                self.assertNotEqual(text, source)
                self.assertEqual(json.loads(text), page)
                wire = SimpleNamespace(status_code=200, content=text.encode(), headers={'content-type':'application/json'})
                raw = SimpleNamespace(http_response=wire, parse=lambda:json.loads(text))
                if ok:
                    self.assertEqual(recover_stored_write(sdk, target, body, **self.options()), page)
                else:
                    with self.assertRaises(ResponseStreamProtocolError):
                        recover_stored_write(sdk, target, body, **self.options())

    def test_append_coordinates_must_survive_sdk_decoding(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        row = dict(type='computer_call', actions=[dict(type='drag', path=[dict(x=1, y=0)])])
        for token in ('1.0', '1e0', '1.00000000000000001'):
            text = json.dumps(dict(data=[row])).replace('"x": 1', '"x": ' + token)
            wire = SimpleNamespace(status_code=200, content=text.encode(),
                                   headers={'content-type':'application/json'})
            raw = SimpleNamespace(http_response=wire, parse=lambda:json.loads(text))
            if token == '1.00000000000000001':
                with self.assertRaises(ResponseStreamProtocolError):
                    _checked_recovery_json(raw, None, write_receipt=True)
            else:
                self.assertEqual(_checked_recovery_json(raw, None, write_receipt=True)['data'], [row])

    def test_appended_actions_match_retained_public_items(self):
        from unittest.mock import Mock
        rows = [
            dict(type='shell_call', id='s', call_id='c', environment=None, status='completed',
                 action=dict(commands=['one'], timeout_ms=None, max_output_length=None)),
            dict(type='shell_call_output', id='o', call_id='c', status='completed', max_output_length=None,
                 output=[dict(stdout='a', stderr='', outcome=dict(type='exit', exit_code=0))]),
            dict(type='apply_patch_call', id='p', call_id='edit', status='completed',
                 operation=dict(type='create_file', path='a', diff='text')),
            dict(type='apply_patch_call_output', id='q', call_id='edit', status='failed', output=None),
            dict(type='local_shell_call', id='l', call_id='local', status='completed',
                 action=dict(type='exec', command=['two'], env={'__proto__': 'value'})),
            dict(type='local_shell_call_output', id='t', call_id='local', output='ok')]
        body = dict(items=[dict(id='s', type='shell_call', call_id='c', action=dict(commands=['one'])),
                           dict(id='o', type='item_reference'), dict(id='p'), dict(id='q'), dict(id='l'),
                           dict(id='t', type='local_shell_call_output', output='ok')])
        page = dict(object='list', data=rows, has_more=False, first_id='s', last_id='t')
        sdk = Mock()
        post = sdk.with_options.return_value.post
        post.return_value = page

        def lookup(saved):
            return recover_stored_write(sdk, self.target, body, stored_tool_items=saved, **self.options())

        self.assertEqual(lookup(rows[::-1]), page)
        self.assertEqual(post.call_args.kwargs['body'], dict(body, q4t_replay_only=True))
        for i, change in ((0, dict(action=dict(rows[0]['action'], timeout_ms=0))),
                          (1, dict(output=[dict(rows[1]['output'][0], stderr='changed')])),
                          (2, dict(operation=dict(rows[2]['operation'], path='b'))),
                          (3, dict(output='')), (4, dict(action=dict(rows[4]['action'], env={}))),
                          (5, dict(call_id='t'))):
            data = deepcopy(rows)
            data[i].update(change)
            post.return_value = dict(page, data=data)
            with self.subTest(i=i), self.assertRaises(ResponseStreamProtocolError):
                lookup(rows)
        self.assertEqual(post.call_count, 7)

    def test_discovery_records_keep_public_defaults_without_dispatch(self):
        from unittest.mock import Mock
        schema = {'properties': {'authorization': {'const': True}}}
        child = dict(type='function', name='read', parameters=schema)
        ns = dict(type='namespace', name='project', description='docs', tools=[child])
        add = dict(type='additional_tools', id='a', role='developer',
                   tools=[dict(child, strict=None)])
        call = dict(type='tool_search_call', id='c', execution='server', call_id=None,
                    status='in_progress', arguments={'pending': [1, True, None]})
        result = dict(type='tool_search_output', id='o', execution='client', call_id='query',
                      status='completed', tools=[ns])
        body = dict(items=[dict(add, tools=[child]), dict(type='item_reference', id='c'), dict(id='o')])
        sdk = Mock()
        post = sdk.with_options.return_value.post
        def lookup(saved, data):
            post.return_value = dict(object='list', data=data, first_id='a', last_id='o', has_more=False)
            return recover_stored_write(sdk, self.target, body, stored_tool_items=saved, **self.options())

        rows = [add, call, result]
        self.assertEqual(lookup(rows[::-1], rows)['data'], rows)
        self.assertEqual(post.call_args.kwargs['body'], dict(body, q4t_replay_only=True))
        for i, change in [(1, dict(arguments={'pending': [1, 1, None]})), (2, dict(call_id='other')),
                          (2, dict(tools=[dict(ns, tools=[dict(child, strict=None)])]))]:
            data = deepcopy(rows)
            data[i].update(change)
            self.assertEqual(lookup([add], data)['data'], data)
            with self.assertRaises(ResponseStreamProtocolError):
                lookup([rows[i]], data)
        self.assertEqual(post.call_count, 7)

    def test_discovery_rejects_private_or_non_json_local_history(self):
        from unittest.mock import Mock
        sdk = Mock()
        call = dict(type='tool_search_call', id='a', status='completed', call_id='x', execution='client')
        body = dict(items=[dict(id='a')])
        mcp = dict(type='mcp', server_label='project', headers={'example': 'fixture'})
        loop = []
        loop.append(loop)
        for row in [dict(type='additional_tools', role='developer', id='a', tools=[mcp]), call,
                    *(dict(call, arguments=x) for x in (loop, [float('nan')], float('inf'), {'x': {1}},
                                                       {'y': object()}, {'\ud800': 3}, {1: 2}))]:
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(sdk, self.target, body, stored_tool_items=[row], **self.options())
        self.assertFalse(sdk.mock_calls)

    def test_local_action_rejects_non_json_original_before_lookup(self):
        from unittest.mock import Mock
        row = dict(type='local_shell_call', id='a', call_id='c', status='completed')
        client = Mock()
        for fields in (dict(env={1: 'value'}), dict(env={'\ud800': 'value'}), dict(timeout_ms=float('nan'))):
            local = dict(row, action=dict(dict(type='exec', command=['a'], env={}), **fields))
            with self.subTest(fields=fields), self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.target, dict(items=[dict(id='a')]),
                                     stored_tool_items=[local], **self.options())
        self.assertFalse(client.mock_calls)

    async def test_original_tool_items_bind_approval_and_custom_result_by_id(self):
        from unittest.mock import AsyncMock, Mock
        ask = dict(type='mcp_approval_request', id='a', server_label='project', name='read', arguments='{}')
        decision = dict(type='mcp_approval_response', id='b', approval_request_id='a', request_id='a',
                        approve=False, reason=None)
        tool = dict(type='custom_tool_call', id='c', call_id='a'*257, input='version', name='read')
        result = dict(type='custom_tool_call_output', id='d', call_id=tool['call_id'], output='794')
        rows = [ask, decision, tool, result]
        body = dict(items=[dict(id=row['id']) for row in rows])
        page = dict(object='list', data=rows, has_more=False, first_id='a', last_id='d')
        sdk = Mock()
        post = sdk.with_options.return_value.post = AsyncMock()

        async def lookup(saved, returned):
            post.return_value = dict(page, data=returned)
            return await recover_stored_write_async(
                sdk, self.target, body, stored_tool_items=saved, **self.options())

        for bad in (dict(decision, approve=1), dict(decision, request_id='other'),
                    dict(ask, arguments='\ud800'), dict(result, status='completed')):
            with self.assertRaises(ResponseStreamProtocolError):
                await lookup([bad], rows)
        wrong = dict(result, type='function_call_output', status='completed')
        with self.assertRaises(ResponseStreamProtocolError):
            await lookup([wrong, tool], rows)
        self.assertFalse(sdk.mock_calls)
        self.assertEqual(await lookup(rows[::-1], rows), page)
        for index, change in ((0, dict(name='other')), (1, dict(approve=True)),
                              (1, dict(approval_request_id='other', request_id='other')),
                              (2, dict(input='tests')), (3, dict(output='other'))):
            altered = deepcopy(rows)
            altered[index].update(change)
            with self.assertRaises(ResponseStreamProtocolError):
                await lookup(rows, altered)
            self.assertEqual((await lookup([rows[(index + 1) % 4]], altered))['data'], altered)
        self.assertEqual(post.await_count, 11)

    def test_append_binds_order_call_content_and_ids(self):
        from unittest.mock import Mock
        client = Mock()
        request = dict(items=[dict(id='item_old'), dict(type='function_call_output',
                            call_id='c', output='42'), dict(role='user', content='ok')])
        reply = dict(object='list', first_id='item_old', last_id='item_b', has_more=False,
                     data=[dict(id='item_old', type='message', role='user', status='completed',
                                content=[dict(type='input_text', text='earlier')]),
                           dict(id='item_a', status='completed', **request['items'][1]),
                           dict(id='item_b', type='message', role='user', status='completed',
                                content=[dict(type='input_text', text='ok')])])
        sdk = client.with_options.return_value
        sdk.post.return_value = reply
        self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), reply)
        client.with_options.assert_called_once_with(max_retries=0)
        sdk.post.assert_called_once_with(self.target[3:], cast_to=object,
            body=dict(request, q4t_replay_only=True), options={'headers': {'Idempotency-Key': 'test-key'}})
        for i, change in [(0, dict(id='other')), (1, dict(id='item_b')), (1, dict(output='43')),
                          (1, dict(call_id='other')), (2, dict(role='assistant')), (2, dict(content=[]))]:
            bad = deepcopy(reply)
            bad['data'][i].update(change)
            bad['first_id'] = bad['data'][0]['id']
            sdk.post.return_value = bad
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.target, request, **self.options())
        self.assertNotIn('q4t_replay_only', request)

    def test_referenced_item_fields_follow_the_published_union(self):
        from tools.serve_responses import receipt_shapes
        from tools.serve_responses.stream_client import _CONVERSATION_SHAPES, _CONVERSATION_NODES, _OUTPUT_SHAPES
        defs = json.loads(receipt_shapes.SCHEMA.read_bytes())['$defs']
        from tools.serve_responses.stream_client import _APPEND_MESSAGE_SHAPE, _LEGACY_RECEIPT_MESSAGE
        from tools.serve_responses.stream_client import _COMPACT_AGENT_SHAPES, _FUNCTION_RESULT_SHAPE
        from tools.serve_responses.stream_client import _ACTION_INPUT_SHAPES, _STORED_SHELL_SHAPE
        (roots, output, message, legacy, function_result, agents,
         actions, stored_shell, nodes) = receipt_shapes.graph(defs)
        self.assertEqual(actions, _ACTION_INPUT_SHAPES)
        self.assertEqual(set(actions), {kind + suffix for kind in
                         ('shell_call', 'local_shell_call', 'apply_patch_call', 'computer_call')
                         for suffix in ('', '_output')})
        self.assertEqual(stored_shell, _STORED_SHELL_SHAPE)
        self.assertNotEqual(stored_shell, roots['shell_call'])
        self.assertEqual(agents, _COMPACT_AGENT_SHAPES)
        self.assertEqual(set(agents), {'message', 'multi_agent_call', 'multi_agent_call_output'})
        self.assertFalse((agents.keys() - {'message'}) & (roots.keys() | output.keys()))
        self.assertEqual(function_result, _FUNCTION_RESULT_SHAPE)
        self.assertEqual(legacy, _LEGACY_RECEIPT_MESSAGE)
        self.assertEqual(message, _APPEND_MESSAGE_SHAPE)
        self.assertEqual(len(roots), 29)
        self.assertEqual(_CONVERSATION_SHAPES, roots)
        self.assertEqual(len(output), 28)
        self.assertEqual(_OUTPUT_SHAPES, output)
        self.assertEqual(_CONVERSATION_NODES, tuple(nodes))
        receipt_shapes.generate(check=True)

    def test_web_history_binds_restored_images_and_include_selectors(self):
        from unittest.mock import Mock
        client = Mock()
        post = client.with_options.return_value.post
        web = dict(id='ws', type='web_search_call', status='completed')
        image = dict(type='image_result', image_url='https://example.org/a',
                     source_website_url='https://example.org', image_height=50)
        row = dict(web, results=[image])
        action = dict(type='search', sources=[dict(type='url', url='https://example.org')])
        target = self.target + '?include%5B%5D=web_search_call.results'
        both = target + '&include%5B%5D=web_search_call.action.sources'

        def read(path, source, item):
            page = dict(object='list', data=[item], has_more=False, first_id='ws', last_id='ws')
            post.return_value = page
            result = recover_stored_write(client, path, dict(items=[source]), **self.options())
            self.assertEqual(result, page)

        ref = dict(type='item_reference', id='ws')
        for source in (ref, web):
            read(target, source, row)
            read(self.target, source, dict(web, results=None))
            for bad in (dict(row, results=[{}]), dict(row, results=[dict(image, image_width=True)]),
                        dict(row, action=None), dict(row, status='other')):
                with self.assertRaises(ResponseStreamProtocolError):
                    read(target, source, bad)
            with self.assertRaises(ResponseStreamProtocolError):
                read(self.target, source, row)
        read(both, ref, dict(row, action=action))
        with self.assertRaises(ResponseStreamProtocolError):
            read(target, ref, dict(row, action=action))
        with self.assertRaises(ResponseStreamProtocolError):
            read(target, row, dict(row, results=[dict(image, image_height=60)]))
        with self.assertRaises(ResponseStreamProtocolError):
            read(target, ref, dict(row, results=[dict(image, caption='\ud800')]))

        from tools.serve_responses.stream_client import _checked_recovery_json
        for token in ('50e0', '50.000000000000001', '9007199254740993.0'):
            data = json.dumps(dict(object='list', data=[row])).replace('"image_height": 50',
                                                                      '"image_height": '+token)
            wire = SimpleNamespace(status_code=200, content=data.encode(),
                                   headers={'content-type':'application/json'})
            raw = SimpleNamespace(http_response=wire, parse=lambda: json.loads(data))
            if token == '50e0':
                self.assertEqual(_checked_recovery_json(raw, None)['data'], [row])
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    _checked_recovery_json(raw, None)
    def test_reference_requires_real_content_and_requested_source(self):
        from unittest.mock import Mock
        client = Mock()
        post = client.with_options.return_value.post
        target = self.target + '?include%5B%5D=message.input_image.image_url'
        request = dict(items=[dict(type='item_reference', id='a')])
        hidden = dict(type='input_image', image_url=None, detail='auto')
        row = dict(id='a', type='message', role='user', status='completed', content=[hidden])
        page = dict(object='list', data=[row], has_more=False, first_id='a', last_id='a')
        post.return_value = page
        self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), page)
        for item in (row, dict(id='a', type='message'), dict(id='a', type='item_reference'),
                     dict(row, content=[dict(type='input_text')]),
                     dict(row, content=[dict(hidden, image_url='data:image/png;base64,AB==')]),
                     dict(row, content=[dict(type='input_file', file_id='f', file_data='AA==')]),
                     dict(id='a', type='custom_tool_call_output', call_id='call', output=[hidden]),
                     dict(id='a', type='function_call', name='read', call_id='c', status='completed')):
            post.reset_mock()
            post.return_value = dict(page, data=[item])
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, target, request, **self.options())
            post.assert_called_once()
        self.assertEqual(request, dict(items=[dict(type='item_reference', id='a')]))

    def test_referenced_tools_bind_only_direct_calls_in_the_page(self):
        from unittest.mock import Mock
        client = Mock()
        post = client.with_options.return_value.post

        def read(*rows):
            request = dict(items=[dict(id=row['id']) for row in rows])
            page = dict(object='list', data=list(rows), has_more=False,
                        first_id=rows[0]['id'], last_id=rows[-1]['id'])
            post.return_value = page
            self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), page)

        call = dict(id='a', type='function_call', call_id='__proto__', name='read',
                    arguments='{"partial":', namespace='docs', status='incomplete')
        out = dict(id='b', type='function_call_output', call_id=call['call_id'], name='read',
                   namespace='docs', output='ok', caller=None, status='in_progress')
        custom = dict(id='c', type='custom_tool_call', call_id='two', input='q', name='get')
        result = dict(id='d', type='custom_tool_call_output', call_id='two',
                      output=[dict(type='input_text', text='ok')])
        program = dict(type='program', caller_id='owner')
        read(out, call, result, custom)
        read(out, dict(out, id='old'))
        read(call, dict(call, id='other'))
        read(dict(call, caller=program), dict(out, name='other'))
        for changes in (dict(call_id=[]), dict(name=None), dict(arguments={}), dict(status='bad'),
                        {'async': 1}, dict(async_=False), dict(caller=dict(type='direct', caller_id='p')),
                        dict(caller=dict(type='program')), dict(namespace=None), dict(created_by=2)):
            with self.subTest(changes=changes), self.assertRaises(ResponseStreamProtocolError):
                read(dict(call, **changes))
        for rows in ((call, dict(out, name='other')), (dict(out, namespace='other'), call),
                     (call, dict(out, caller=program)), (custom, dict(out, call_id='two')),
                     (dict(result, call_id=call['call_id']), call), (out, dict(out, id='old'), call),
                     (call, out, dict(call, id='other')), (dict(custom, input=[]),),
                     (dict(out, call_id=None),), (dict(result, output=[dict(result['output'][0], extra=0)]),)):
            with self.subTest(rows=rows), self.assertRaises(ResponseStreamProtocolError):
                read(*rows)

    def test_referenced_mcp_approval_preserves_false_and_checks_alias(self):
        from unittest.mock import Mock
        client = Mock()
        post = client.with_options.return_value.post
        request = dict(items=[dict(id='ask', type=None), dict(id='reply', type='item_reference')])
        ask = dict(id='ask', type='mcp_approval_request', arguments='{}', name='read', server_label='docs')
        reply = dict(id='reply', type='mcp_approval_response', approval_request_id='ask',
                     request_id='ask', approve=False, reason=None)
        page = dict(object='list', data=[ask, reply], has_more=False, first_id='ask', last_id='reply')
        post.return_value = page
        self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), page)
        for index, change in ((0, dict(arguments={})), (0, dict(server_label=None)),
                              (1, dict(approve=0)), (1, dict(request_id='other')), (1, dict(reason=[]))):
            bad = deepcopy(page)
            bad['data'][index].update(change)
            post.return_value = bad
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.target, request, **self.options())

    def test_append_matches_owner_and_implicit_call_with_history(self):
        from unittest.mock import Mock
        client = Mock()
        call = dict(type='function_call', call_id='one', name='read', arguments='{}',
                    caller=dict(type='program', caller_id='p'), **{'async': True})
        out = dict(type='function_call_output', output='42', caller=call['caller'])
        request = dict(items=[call, out, dict(type=out['type'], output='old')])
        rows = [dict(call, id='a', status='completed'),
                dict(out, id='b', call_id='one', status='completed'),
                dict(request['items'][2], id='c', call_id='prior', status='completed')]
        reply = dict(object='list', data=rows, has_more=False, first_id='a', last_id='c')
        sdk = client.with_options.return_value
        sdk.post.return_value = reply
        self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), reply)
        for index, change in [(0, {'async': 1}), (0, dict(caller=dict(type='direct'))),
                              (1, dict(caller=dict(type='program', caller_id='other'))),
                              (1, dict(call_id='wrong')), (1, dict(status=None)),
                              (2, dict(call_id='one')), (2, dict(call_id=''))]:
            bad = deepcopy(reply)
            bad['data'][index].update(change)
            sdk.post.return_value = bad
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.target, request, **self.options())

    def test_only_inferred_outputs_require_a_consistent_call_prefix(self):
        from unittest.mock import Mock
        client = Mock()
        call = dict(type='function_call', call_id='first', name='lookup', arguments='{}')
        other = dict(type='custom_tool_call', call_id='first', name='scan', input='query')
        second = dict(call, call_id='second', name='version')
        output = dict(type='function_call_output', name='version', output=[dict(type='input_text', text='v1')])
        owner = dict(type='program', caller_id='p')
        owned = dict(call, caller=owner)
        answer = dict(type='function_call_output', call_id='first', output='ok', caller=owner)
        wildcard = dict(type='function_call_output', output='v1')
        another = dict(wildcard, name='lookup')

        def lookup(*items):
            data = []
            for i, item in enumerate(items):
                row = dict(item, id=f'i{i}')
                if item['type'] in ('function_call', 'function_call_output'):
                    row['status'] = 'completed'
                if item is output or item is wildcard:
                    row['call_id'] = 'second'
                if item is another:
                    row['call_id'] = 'first'
                data.append(row)
            page = dict(object='list', data=data, has_more=False, first_id='i0', last_id=data[-1]['id'])
            client.with_options.return_value.post.return_value = page
            self.assertEqual(recover_stored_write(client, self.target, dict(items=list(items)), **self.options()), page)

        lookup(owned, answer, second, output)
        lookup(second, output, call, other)
        lookup(call, other, second, dict(output, call_id='second'))
        for prefix in ([call, other], [owned, answer, other], [owned, dict(answer, caller=dict(owner, caller_id='q'))]):
            with self.assertRaises(ResponseStreamProtocolError):
                lookup(*prefix, second, output)

        explicit = dict(output, call_id='second')
        custom = dict(type='custom_tool_call_output', call_id='second', output='archived')
        lookup(explicit, second)
        lookup(explicit, custom)
        lookup(output, dict(second, caller=owner))
        lookup(wildcard, call, another)
        lookup(output, another)
        for rows in ([output, second], [output, explicit], [custom, output], [output, custom],
                     [wildcard, another], [second, wildcard, another],
                     [output, dict(second, caller=owner), call, another]):
            with self.assertRaises(ResponseStreamProtocolError):
                lookup(*rows)

    async def test_append_checks_only_public_image_value_and_keeps_file_identity(self):
        from unittest.mock import AsyncMock, Mock
        client = Mock()
        image = dict(type='input_image', detail='auto', image_url='data:image/png;base64,AQ==')
        file = dict(type='input_file', file_id='file_a')
        request = dict(items=[dict(role='user', content=[image, file])])
        original = deepcopy(request)
        for query in ('', '?include%5B%5D=message.input_image.image_url'):
            visible = image['image_url'] if query else None
            row = dict(id='a', type='message', role='user', status='completed',
                       content=[dict(image, image_url=visible), file])
            reply = dict(object='list', data=[row], has_more=False, first_id='a', last_id='a')
            sdk = client.with_options.return_value
            sdk.post = AsyncMock(return_value=reply)
            args = client, self.target + query, request
            self.assertEqual(await recover_stored_write_async(*args, **self.options()), reply)
            for i, change in [(0, dict(image_url='other')), (1, dict(file_id='file_b'))]:
                bad = deepcopy(reply)
                bad['data'][0]['content'][i].update(change)
                sdk.post.return_value = bad
                with self.assertRaises(ResponseStreamProtocolError):
                    await recover_stored_write_async(*args, **self.options())
            self.assertEqual(request, original)

    def test_matching_public_message_cannot_hide_an_invalid_source(self):
        from unittest.mock import Mock
        client = Mock()
        post = client.with_options.return_value.post
        image = dict(type='input_image', detail='auto', image_url='data:image/png;base64,AQ==')
        file = dict(type='input_file', file_data='')
        for query in ('', '?include%5B%5D=message.input_image.image_url'):
            for part, valid in [
                    (image, True), (file, True), (dict(image, file_id=None), True),
                    (dict(image, image_url=None, file_id='file_ok'), True),
                    (dict(image, image_url=None), False), (dict(image, file_id='file_ok'), False),
                    (dict(image, image_url='data:image/png;base64,AB=='), False),
                    (dict(file, file_id='file_ok'), False), (dict(file, filename=None), False),
                    (dict(type='input_file'), False), (dict(file, prompt_cache_breakpoint=None), False)]:
                with self.subTest(query=query, part=part):
                    request = dict(items=[dict(role='user', content=[part])])
                    original = deepcopy(request)
                    shown = dict(part, image_url=None) if not query and 'image_url' in part else part
                    row = dict(id='a', type='message', role='user', status='completed', content=[shown])
                    page = dict(object='list', data=[row], has_more=False, first_id='a', last_id='a')
                    post.reset_mock()
                    post.return_value = page
                    args = client, self.target + query, request
                    if valid:
                        self.assertEqual(recover_stored_write(*args, **self.options()), page)
                    else:
                        with self.assertRaises(ResponseStreamProtocolError):
                            recover_stored_write(*args, **self.options())
                    post.assert_called_once()
                    self.assertEqual(request, original)

    async def test_append_message_shapes_preserve_legacy_receipts(self):
        from unittest.mock import AsyncMock, Mock
        client = Mock()
        send = client.with_options.return_value.post = AsyncMock()
        text = dict(type='input_text', text='old')
        answer = dict(type='output_text', text='answer', annotations=[])
        old = dict(role='user', content='old', phase='commentary')
        retained = dict(type='message', id='a', role='assistant', status='completed',
                        phase='final_answer', content=[text])
        for source, valid in [
                (old, True), (dict(old, phase=None), True), (retained, True),
                (dict(old, content=(text,)), True), (dict(retained, content=[answer]), True),
                (dict(old, phase=False), False), (dict(old, phase='unknown'), False),
                (dict(old, role='invented'), False), (dict(old, status='completed'), False),
                (dict(retained, content=[text, answer]), False),
                (dict(retained, content=[dict(text, text=1)]), False),
                (dict(retained, role='developer'), False),
                (dict(retained, status='unknown'), False)]:
            with self.subTest(source=source):
                body = dict(items=[source])
                original = deepcopy(body)
                parts = [text] if isinstance(source['content'], str) else source['content']
                shown = [dict(p, logprobs=[]) if p['type'] == 'output_text' else p for p in parts]
                row = dict(source, type='message', id='a', status=source.get('status', 'completed'),
                           content=shown)
                page = dict(object='list', data=[row], has_more=False, first_id='a', last_id='a')
                send.reset_mock()
                send.return_value = page
                lookup = recover_stored_write_async(client, self.target, body, **self.options())
                if valid:
                    self.assertEqual(await lookup, page)
                else:
                    with self.assertRaises(ResponseStreamProtocolError):
                        await lookup
                send.assert_awaited_once()
                self.assertEqual(body, original)

    def test_append_nested_request_tuples_and_historical_output(self):
        from unittest.mock import Mock
        client = Mock()
        post = client.with_options.return_value.post
        target = self.target + '?include=message.output_text.logprobs'
        top = dict(token='A', logprob=-1, bytes=(65,))
        score = dict(top, top_logprobs=(top,))
        text = dict(type='output_text', text='A', annotations=(), logprobs=(score,))
        item = dict(type='message', role='assistant', id='a', status='completed', content=(text,))
        def lookup(source, reply):
            result = dict(object='list', data=[reply], has_more=False, first_id='a', last_id='a')
            post.return_value = result
            self.assertEqual(recover_stored_write(client, target, dict(items=[source]),
                                                  **self.options()), result)
        for token in (score, dict(score, logprob=1), dict(score, bytes=(256,))):
            source = dict(item, content=(dict(text, logprobs=(token,)),))
            original = deepcopy(source)
            reply = json.loads(json.dumps(source))
            lookup(source, reply)
            self.assertEqual(source, original)
            with self.assertRaises(ResponseStreamProtocolError):
                lookup(source, source)  # A reply must contain JSON arrays.
            reply['content'][0]['text'] = 'different'
            with self.assertRaises(ResponseStreamProtocolError):
                lookup(source, reply)
        for token in (dict(score, bytes=(True,)), dict(score, top_logprobs=(dict(top, logprob='1'),))):
            source = dict(item, content=(dict(text, logprobs=(token,)),))
            with self.assertRaises(ResponseStreamProtocolError):
                lookup(source, json.loads(json.dumps(source)))
        reply = json.loads(json.dumps(item))
        for ref in (dict(id='a'), dict(id='a', type=None), dict(id='a', type='item_reference')):
            lookup(ref, reply)
            for bad in (dict(ref, phase=0), dict(ref, type=False), dict(ref, type='')):
                with self.assertRaises(ResponseStreamProtocolError):
                    lookup(bad, reply)

    async def test_saved_messages_are_local_and_stable_across_await(self):
        from unittest.mock import AsyncMock, Mock
        item = dict(type='message', role='user', status='completed', id='a',
                    content=[dict(type='input_text', text='same')])
        other = dict(item, id='b')
        saved = deepcopy([item, other])
        request = dict(items=[dict(id='a', type=None), dict(id='b')])
        page = dict(object='list', data=[item, other], first_id='a', last_id='b', has_more=False)
        client = Mock()
        async def receive(path, **options):
            self.assertEqual(options['body'], dict(request, q4t_replay_only=True))
            saved[0]['content'][0]['text'] = 'late'
            return page
        send = client.with_options.return_value.post = AsyncMock(side_effect=receive)
        async def lookup():
            return await recover_stored_write_async(client, self.target, request,
                                                    stored_message_items=saved, **self.options())
        self.assertEqual(await lookup(), page)
        self.assertEqual(item['content'][0]['text'], 'same')
        with self.assertRaises(ResponseStreamProtocolError):
            await lookup()
        saved[:] = deepcopy([item, other])
        send.side_effect = None
        send.return_value = dict(page, data=[other, item], first_id='b', last_id='a')
        with self.assertRaises(ResponseStreamProtocolError):
            await lookup()
        self.assertEqual(send.await_count, 3)
        failed = RuntimeError('first lookup failed')
        send.side_effect = failed
        with self.assertRaises(RuntimeError) as caught:
            await lookup()
        self.assertIs(caught.exception, failed)
        self.assertEqual(send.await_count, 4)

    def test_saved_messages_require_unique_public_reference_before_post(self):
        from unittest.mock import Mock
        client = Mock()
        item = dict(type='message', role='assistant', status='completed', id='a',
                    content=[dict(type='refusal', refusal='stop')])
        ref = dict(id='a')
        tool = dict(id='a', type='function_call_output', call_id='f', status='completed', output='v1')
        cycle = deepcopy(item)
        cycle['content'].append(cycle)
        missing = dict(item, content=[dict(type='output_text', text='x', annotations=[])])
        for path, request, messages, tools in [
                (self.root, [ref], [item], None),
                (self.target, [ref], [cycle], None),
                (self.target, [ref], [missing], None),
                (self.target, [ref], [dict(item, role='user')], None),
                (self.target, [ref, ref], [item], None),
                (self.target, [ref, dict(id='b')], [item, item], None),
                (self.target, [ref, dict(id='b')], [item], [tool]),
                (self.target, [item], [item], None),
                (self.target, [ref]*21, [item], None)]:
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, path, dict(items=request), stored_message_items=messages,
                                     stored_tool_items=tools, **self.options())
        self.assertFalse(client.mock_calls)

    def test_append_binds_approval_and_redacts_only_declaration_credentials(self):
        from unittest.mock import Mock
        client = Mock()
        sdk = client.with_options.return_value
        decision = dict(type='mcp_approval_response', approval_request_id='auth', approve=False)
        server = dict(type='mcp', server_label='docs', server_url='https://docs.invalid/mcp')
        fn = dict(type='function', name='read', parameters=dict(properties=dict(headers={})))
        request = dict(items=[decision, dict(type='additional_tools', role='developer',
                       tools=[dict(server, headers={'X-Test': 'fixture'}), fn]), dict(id='ref')])
        original = deepcopy(request)
        tools = [server, dict(fn, strict=None)]
        reply = dict(object='list', has_more=False, first_id='approval', last_id='ref',
                     data=[dict(decision, id='approval', request_id='auth'),
                           dict(request['items'][1], id='new', tools=deepcopy(tools)),
                           dict(request['items'][1], id='ref', tools=tools)])
        sdk.post.return_value = reply
        self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), reply)
        for i, change in [(0, dict(approve=True)), (0, dict(request_id='elsewhere')),
                          (1, dict(headers={'X-Test': 'fixture'})), (2, dict(authorization='fixture'))]:
            bad = deepcopy(reply)
            row = bad['data'][i]
            (row['tools'][0] if i else row).update(change)
            sdk.post.return_value = bad
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.target, request, **self.options())
        self.assertEqual(request, original)

    def test_compaction_trigger_checks_embedded_item_id(self):
        from unittest.mock import Mock
        client = Mock()
        sdk = client.with_options.return_value
        request = dict(items=[dict(type='compaction_trigger')])
        for opaque in ('q4tc1:seal:q4t1:fixture', 'q4tc1:other:q4t1:fixture', None):
            item = dict(type='compaction', id='seal', encrypted_content=opaque)
            reply = dict(object='list', has_more=False, first_id='seal', last_id='seal', data=[item])
            sdk.post.return_value = reply
            if opaque == 'q4tc1:seal:q4t1:fixture':
                self.assertEqual(recover_stored_write(client, self.target, request, **self.options()), reply)
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    recover_stored_write(client, self.target, request, **self.options())

    @staticmethod
    def chat_reply(metadata):
        return dict(object='chat.completion', id='user_id', created=42, model='fixture',
                    metadata=metadata, usage=dict(prompt_tokens=2, completion_tokens=1, total_tokens=3),
                    choices=[dict(index=0, message=dict(role='assistant', content='OK'), finish_reason='stop')])

    def test_chat_receipt_scores_are_checked_before_sdk_coercion(self):
        from unittest.mock import Mock
        from tools.serve_responses.stream_client import _checked_recovery_json
        reply = self.chat_reply(None)
        alt = dict(token="A", bytes=[65], logprob="#score")
        reply["choices"][0]["logprobs"] = dict(refusal=None, content=[
            dict(alt, logprob=-0.25, top_logprobs=[alt])])
        for score in ("-1e-400", "1e-400", "true", "null", '"-1"', "-1e309"):
            raw = json.dumps(reply).replace('"#score"', score)
            wire = SimpleNamespace(status_code=200, content=raw.encode(), headers={'content-type':'application/json'})
            projected = SimpleNamespace(http_response=wire, parse=Mock())
            with self.assertRaisesRegex(ResponseStreamProtocolError, "token probability"):
                _checked_recovery_json(projected, None, write_receipt=True)
            projected.parse.assert_not_called()

    def test_chat_extreme_zero_scores_never_relax_receipt_declarations(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        reply = self.chat_reply(None)
        alt = dict(token='A', bytes=[65], logprob='#zero')
        reply['choices'][0]['logprobs'] = dict(content=[dict(alt,top_logprobs=[alt])], refusal=None)
        for prefix in ('0e+', '-0.0e-'):
            literal = prefix+'9'*24
            data = json.dumps(reply).replace('"#zero"', literal)

            def check(raw):
                wire = SimpleNamespace(status_code=200, content=raw.encode(),
                                       headers={'content-type':'application/json'})
                response = SimpleNamespace(http_response=wire, parse=lambda: json.loads(raw))
                return _checked_recovery_json(response, None, write_receipt=True)

            self.assertEqual(check(data), json.loads(data))
            for bad in (data.replace('"index": 0', '"index": '+literal),
                        data[:-1]+',"tools":[{"minimum":'+literal+'}]}',
                        data.replace(literal, '1e-'+'9'*24, 1),
                        data.replace(literal, '-1e+'+'9'*24, 1)):
                with self.assertRaises(ResponseStreamProtocolError):
                    check(bad)

    def test_chat_receipt_wire_limits_before_decimal_projection(self):
        from unittest.mock import Mock
        from tools.serve_responses.stream_client import _checked_recovery_json
        raw = json.dumps(self.chat_reply(None))
        for token, valid in (('0.0E+2147483647', True), ('-0.0e-2147483648', True),
                             ('0.0E+2147483648', False), ('-0e-2147483649', False),
                             ('0.'+'0'*16382, True), ('0.'+'0'*16383, False)):
            data = raw.replace('"index": 0', '"index": '+token).replace('"created": 42', '"created": 42.0')
            wire = SimpleNamespace(status_code=200, content=data.encode(), headers={'content-type':'application/json'})
            projected = SimpleNamespace(http_response=wire, parse=Mock(return_value=json.loads(data)))
            if valid:
                self.assertEqual(_checked_recovery_json(projected, None, write_receipt=True), self.chat_reply(None))
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    _checked_recovery_json(projected, None, write_receipt=True)
                projected.parse.assert_not_called()

    def test_chat_receipt_checks_integer_digits_and_retains_sdk_reply(self):
        from unittest.mock import Mock
        from tools.serve_responses.stream_client import _checked_recovery_json
        path = '/v1/chat/completions/user_id'
        reply = self.chat_reply(None)
        reply['created'] = 42.0
        reply['choices'][0]['index'] = 0.0
        reply['usage']['completion_tokens'] = 1.0
        original = json.dumps(reply)
        for token in ('1e0', '1.00000000000000001', '1e-400', 'true'):
            raw = original.replace('"completion_tokens": 1.0', '"completion_tokens": '+token)
            wire = SimpleNamespace(status_code=200, content=raw.encode(),
                                   headers={'content-type':'application/json'})
            projected = SimpleNamespace(http_response=wire, parse=Mock(return_value=reply))
            client = Mock()
            client.with_options.return_value.post.side_effect = lambda *a, **kw: _checked_recovery_json(
                projected, None, write_receipt=True)
            if token=='1e0':
                self.assertIs(recover_stored_write(client, path, dict(metadata=None), **self.options()), reply)
                self.assertEqual(json.dumps(reply), original)
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    recover_stored_write(client, path, dict(metadata=None), **self.options())
                projected.parse.assert_not_called()
            client.with_options.return_value.post.assert_called_once()

    def test_chat_receipt_offsets_checked_before_the_sdk_rounds_them(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        reply = self.chat_reply(None)
        reply['choices'].append(dict(deepcopy(reply['choices'][0]), index=1))
        reply['choices'][1]['message']['annotations'] = [dict(type='url_citation', url_citation=dict(
            url='x:log', title='', start_index=0, end_index='#end'))]
        for token in ('1.0', '1e0', '1.00000000000000001', '1e-400'):
            raw = json.dumps(reply).replace('"#end"', token)
            wire = SimpleNamespace(status_code=200, content=raw.encode(),
                                   headers={'content-type':'application/json'})
            response = SimpleNamespace(http_response=wire, parse=lambda:json.loads(raw))
            if token in ('1.0', '1e0'):
                self.assertEqual(_checked_recovery_json(response, None, write_receipt=True), json.loads(raw))
            else:
                response.parse = lambda:self.fail('should reject before parsing')
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'recovery position'):
                    _checked_recovery_json(response, None, write_receipt=True)

    async def test_chat_metadata_lookup_checks_every_choice_without_mutating_the_receipt(self):
        from unittest.mock import AsyncMock, Mock

        client = Mock()
        sdk = client.with_options.return_value
        path = '/v1/chat/completions/user_id'
        body = dict(metadata={'k': 'v'})
        reply = self.chat_reply(body['metadata'])
        choice = reply['choices'][0]
        unordered = dict(reply, choices=[dict(choice, index=1), choice])
        for sync in (True, False):
            for patch in [dict(choices=[{}]), dict(choices=[choice, dict(index=1)]),
                          dict(choices=[choice, choice]), dict(choices=[dict(choice, finish_reason='tool_calls')]),
                          dict(model=None), dict(usage=dict(reply['usage'], total_tokens=42)), dict(error={})]:
                sdk.post = (Mock if sync else AsyncMock)(return_value=dict(reply, **patch))
                with self.subTest(patch=patch, sync=sync), self.assertRaises(ResponseStreamProtocolError):
                    if sync:
                        recover_stored_write(client, path, body, **self.options())
                    else:
                        await recover_stored_write_async(client, path, body, **self.options())
                sdk.post.assert_called_once()
            sdk.post = (Mock if sync else AsyncMock)(return_value=unordered)
            result = (recover_stored_write(client, path, body, **self.options()) if sync else
                      await recover_stored_write_async(client, path, body, **self.options()))
            self.assertIs(result, unordered)
            self.assertEqual([row['index'] for row in result['choices']], [1, 0])
            sdk.post.assert_called_once()

    async def test_chat_metadata_history_condition_keeps_exact_target_and_never_falls_back(self):
        from unittest.mock import AsyncMock, Mock
        path = '/v1/chat/completions/user_id'
        options = self.options()
        history = dict(query='q4t_history_id', mismatch='stored_chat_history_changed',
                       operations=['metadata_update'])
        options['capabilities']['stored_chat'] = dict(history=history)
        body = dict(metadata={'test': 'edited'})
        reply = self.chat_reply(body['metadata'])
        tag = 'ab' * 16
        target = path + '?q4t_history_id=' + tag
        client = Mock()
        for changed, opts in [
                *[(path + '?' + q, options) for q in (
                    '', 'q4t_history_id=', 'q4t_history_id=' + tag.upper(), 'q4t_history_id=' + tag + '%0a',
                    'q4t_history_id=' + tag + '&q4t_history_id=' + tag, 'q4t_history_id=' + tag + '&',
                    'q4t_history_id=' + tag + '#', 'q4t_history_id=' + tag + '?', 'extra=' + tag,
                    'q4t_history_id=%zz', 'q4t_history_id=%2561' + tag[1:])],
                (self.root + '/conv_a?q4t_history_id=' + tag, options),
                (target, self.options()),
                *[(target, dict(options, capabilities=dict(options['capabilities'],
                    stored_chat=dict(history=dict(history, **change))))) for change in (
                        dict(query='version'), dict(mismatch='other'), dict(operations='metadata_update'),
                        dict(operations=['retrieve']))]]:
            with self.subTest(target=changed), self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, changed, body, **opts)
            with self.assertRaises(ResponseStreamProtocolError):
                await recover_stored_write_async(client, changed, body, **opts)
        self.assertFalse(client.mock_calls)
        for query in ('q4t_history_id=' + tag, '%714t_history_id=%61' + tag[1:]):
            for sync in (True, False):
                sdk = client.with_options.return_value
                sdk.default_query = {}
                sdk.post = (Mock if sync else AsyncMock)(return_value=reply)
                args = client, path + '?' + query, body
                result = (recover_stored_write(*args, **options) if sync else
                          await recover_stored_write_async(*args, **options))
                self.assertEqual(result, reply)
                sdk.post.assert_called_once_with(args[1][3:], cast_to=object,
                    body=dict(body, q4t_replay_only=True), options={'headers': {'Idempotency-Key': 'test-key'}})
                sdk.post.reset_mock()
                sdk.default_query = dict(q4t_history_id='0' * 32)
                with self.assertRaises(ResponseStreamProtocolError):
                    recover_stored_write(*args, **options)
                sdk.post.assert_not_called()

    async def test_unconditional_write_lookup_must_stay_unconditional(self):
        from unittest.mock import Mock
        for base, defaults in [('https://q4t.invalid/v1', dict(include='file_search_call.results')),
                               ('https://q4t.invalid/v1?extra=1', {}),
                               ('https://q4t.invalid/v1#other', {})]:
            client = Mock()
            lookup = client.with_options.return_value
            lookup.base_url, lookup.default_query = base, defaults
            for target, body in [(self.root, {}), (self.root+'/conv_a', dict(metadata={})),
                                 (self.target, dict(items=[])),
                                 ('/v1/chat/completions/user_id', dict(metadata=None))]:
                with self.subTest(base=base, target=target):
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                        recover_stored_write(client, target, body, **self.options())
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                        await recover_stored_write_async(client, target, body, **self.options())
                    lookup.post.assert_not_called()

    async def test_workload_replay_is_consumed_only_on_the_private_copy(self):
        from unittest.mock import AsyncMock, Mock
        for asynchronous in (False, True):
            send = AsyncMock() if asynchronous else Mock()
            private = SimpleNamespace(request=Mock(), _workload_identity_auth=object(), _send_with_auth_retry=send)
            client = SimpleNamespace(with_options=Mock(return_value=private), _send_with_auth_retry=send)
            failure = RuntimeError('first 401')
            send.side_effect = failure
            private.post = lambda path, **kw: private._send_with_auth_retry(path)
            call = recover_stored_write_async if asynchronous else recover_stored_write
            with self.assertRaises(RuntimeError) as caught:
                result = call(client, self.root, {}, **self.options())
                if asynchronous:
                    await result
            self.assertIs(caught.exception, failure)
            send.assert_called_once_with('/conversations', retried=True)
            self.assertIs(client._send_with_auth_retry, send)
            private._send_with_auth_retry = None
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'authentication replay'):
                recover_stored_write(client, self.root, {}, **self.options())

    async def test_private_request_disables_redirects_without_changing_shared_transport(self):
        from unittest.mock import AsyncMock, Mock
        client = Mock()
        http = SimpleNamespace(params={}, follow_redirects=True)
        reply = dict(id='conv_test', object='conversation', created_at=1, metadata={})
        for asynchronous in (False, True):
            wire = SimpleNamespace(status_code=200, headers={'content-type': 'application/json'},
                                   content=json.dumps(reply).encode())
            raw = SimpleNamespace(http_response=wire, parse=Mock(return_value=reply))
            send = (AsyncMock if asynchronous else Mock)(return_value=raw)
            private = SimpleNamespace(request=send, _client=http)
            options = SimpleNamespace(follow_redirects=None, headers={'operation': 'test'})
            private.post = lambda path, **kw: private.request(kw['cast_to'], options, stream=False)
            client.with_options.return_value = private
            if asynchronous:
                value = await recover_stored_write_async(client, self.root, {}, **self.options())
            else:
                value = recover_stored_write(client, self.root, {}, **self.options())
            self.assertEqual(value, reply)
            raw.parse.assert_called_once_with()
            self.assertEqual(options.headers, {'operation': 'test', 'X-Stainless-Raw-Response': 'true'})
            self.assertIs(options.follow_redirects, False)
            send.assert_called_once_with(object, options, stream=False)
            self.assertIs(http.follow_redirects, True)
            client.request.assert_not_called()

    def test_raw_recovery_event_guard_keeps_valid_prefix_and_bounds_partial_records(self):
        from tools.serve_responses.stream_client import _RecoveryRecords
        from unittest.mock import patch
        reader = _RecoveryRecords('resp_a')
        first = b'data: {"type":"response.created","sequence_number":0}\n\n'
        bad = b'data: {"type":"response.completed","response":{"id":null,"id":"resp_a"}}\n\n'
        chunks = reader.feed(first + bad)
        self.assertEqual(next(chunks), first)
        with self.assertRaises(ResponseStreamProtocolError):
            next(chunks)
        reader = _RecoveryRecords('resp_a')
        with patch('tools.serve_responses.stream_client._RECOVERY_EVENT_BYTES', 32):
            self.assertEqual(list(reader.feed(b':' * 32)), [])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Oversized'):
                list(reader.feed(b'x'))

    def test_recovery_marker_does_not_end_the_sdk_before_http_eof(self):
        from tools.serve_responses.stream_client import _RecoveryRecords
        done = b'event: message\r\ndata: [DONE]\r\n\r\n'
        beat = b': heartbeat\n\nretry: 10\n\n'
        data = b'data: {"type":"error","message":"late"}\n\n'
        for tail in (done, data, data[:-1], b'event: error\n\n', b'data: not-json\n\n'):
            records = _RecoveryRecords('resp_a')
            for byte in done + beat:
                self.assertEqual(list(records.feed(bytes([byte]))), [])
            with self.assertRaises(ResponseStreamProtocolError):
                list(records.feed(tail))
                records.finish()
        records = _RecoveryRecords('resp_a')
        self.assertEqual(list(records.feed(done + beat + b': pong\r')), [])
        records.finish()

    def test_raw_recovery_positions_must_be_exact_integers(self):
        def wire(event, token):
            raw = json.dumps(event).replace('"number"', token)
            return b'data: ' + raw.encode() + b'\n\n'

        references = [('file_citation', 'index'), ('file_path', 'index'),
                      ('url_citation', 'start_index'), ('url_citation', 'end_index'),
                      ('container_file_citation', 'start_index'), ('container_file_citation', 'end_index')]
        events = [dict(type='response.output_text.annotation.added', annotation={'type': kind, key: 'number'})
                  for kind, key in references]
        for name, key in [('output_item.done', 'output_index'), ('output_text.delta', 'content_index'),
                          ('reasoning_summary_text.done', 'summary_index'),
                          ('reasoning_summary_part.added', 'summary_index'),
                          ('output_text.annotation.added', 'annotation_index'),
                          ('function_call_arguments.delta', 'output_index'),
                          ('file_search_call.searching', 'output_index'),
                          ('shell_call_command.added', 'command_index'),
                          ('shell_call_output_content.done', 'command_index')]:
            events.append({'type': 'response.' + name, key: 'number'})
        for event in events:
            for token in ('0e-1', '2.00', '2e0', '9007199254740991'):
                raw = wire(event, token)
                self.assertEqual(_check_event_record(raw, 'resp_test'), raw)
            for token in ('1e-400', '2.00000000000000001', '9007199254740992', '-1', '"2"', 'false'):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid recovery position'):
                    _check_event_record(wire(event, token), 'resp_test')
        extension = dict(type='response.vendor', output_index='number', annotation_index='number')
        raw = wire(extension, '1e-400')
        self.assertEqual(_check_event_record(raw, 'resp_test'), raw)

    def test_only_same_record_can_restore_untyped_annotation_positions(self):
        from tools.serve_responses.stream_client import _RecoveryRecords, _recovery_event

        kind = 'response.output_text.annotation.added'
        event = dict(type=kind, sequence_number=4,
                     annotation=dict(type='url_citation', start_index=1.0, end_index=3.0))
        records = _RecoveryRecords('resp_test')
        raw = b'data: ' + json.dumps(event).encode() + b'\n\n'
        self.assertEqual(list(records.feed(raw)), [raw])
        for original in (event, SimpleNamespace(**event)):
            fixed = _recovery_event(original, {}, 'resp_test', records)
            ref = fixed['annotation'] if isinstance(fixed, dict) else fixed.annotation
            for key in ('start_index', 'end_index'):
                self.assertIs(type(ref[key]), int)
                self.assertEqual(ref[key], event['annotation'][key])
                self.assertIs(type(event['annotation'][key]), float)
            self.assertIs(_recovery_event(original, {}, 'resp_test'), original)
        for changed in [dict(event, sequence_number=5), dict(event, annotation=dict(
                type='url_citation', start_index=2.0, end_index=4.0))]:
            self.assertIs(_recovery_event(changed, {}, 'resp_test', records), changed)
        later = b'data: {"type":"response.in_progress","sequence_number":5}\n\n'
        self.assertEqual(list(records.feed(later)), [later])
        self.assertEqual(records.annotation_positions, ())

    def test_wire_diagnostic_is_checked_before_the_sdk_sees_an_error(self):
        from tools.serve_responses.stream_client import _RecoveryRecords

        def encode(event):
            return b'event: error\ndata: ' + json.dumps(event).encode() + b'\n\n'

        msg = dict(type='error', message='read the original', sequence_number=9)
        legacy = encode({'error': {'message': 'legacy'}})
        self.assertEqual(_check_event_record(legacy, 'resp_test'), legacy)
        for name in (b'', b'event: message\n', b'event: error\n'):
            raw = name + b'data: {"error":{"message":"old"}}\n\n'
            self.assertEqual(_check_event_record(raw, 'resp_test'), raw)
            for invalid in ({'error': {'message': 1}}, {'error': {'message': 'old'}, 'code': 'new'},
                            {'type': 'response.in_progress', 'error': {'message': 'old'}}):
                with self.assertRaises(ResponseStreamProtocolError):
                    _check_event_record(name + b'data: ' + json.dumps(invalid).encode(), 'resp_test')
        for invalid in ({'message': 'flat'}, {'error': {'message': 7}},
                        {'error': {'message': 'nested'}, 'code': 'different'}):
            with self.assertRaises(ResponseStreamProtocolError):
                _check_event_record(encode(invalid), 'resp_test')
        for changes in ({}, {'sequence_number': 8}, {'code': None}, {'code': 'capacity', 'param': 'input'}):
            records = _RecoveryRecords('resp_test', after=8)
            wire = encode(dict(msg, **changes))
            self.assertEqual(list(records.feed(wire)), [wire])
            self.assertEqual(records.last, 8)
        for changes in ({'code': []}, {'param': False}, {'message': 7}, {'sequence_number': 7},
                        {'sequence_number': 10}, {'error': {'message': 'different'}}):
            records = _RecoveryRecords('resp_test', after=7)
            progress = b'data: {"type":"response.in_progress","sequence_number":8}\n\n'
            stream = records.feed(progress + b': heartbeat\n\n' + encode(dict(msg, **changes)))
            self.assertEqual(next(stream), progress)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid recovery event') as exc:
                next(stream)
            self.assertEqual(exc.exception.response_id, 'resp_test')
            self.assertEqual(records.last, 8)
        for key in ('sequence_number', 'message'):
            with self.assertRaises(ResponseStreamProtocolError):
                _check_event_record(encode({k:v for k,v in msg.items() if k != key}), 'resp_test')

    def test_check_response_before_sdk_parsing(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        from unittest.mock import Mock
        mime = {'content-type': 'application/json'}
        for status, extra, data in (
                (202, {}, b'{}'), (206, {}, b'{}'), (200, {'content-range': 'bytes 0-1/2'}, b'{}'),
                (200, {'content-length': '1'}, b'{}'), (200, {'content-type': 'text/plain'}, b'{}'),
                (200, {'content-length': '2', 'transfer-encoding': 'chunked'}, b'{}'),
                (200, {}, b'{"id":0,"\\u0069d":1}'), (200, {}, b'{"o":[{"x":0,"x":1}]}'),
                (200, {}, b'{"s":"\\xff"}'), (200, {}, b'[]'), (200, {}, b'{"n": NaN}')):
            wire = SimpleNamespace(status_code=status, headers={**mime, **extra}, content=data)
            raw = SimpleNamespace(http_response=wire, parse=Mock())
            with self.assertRaises(ResponseStreamProtocolError) as exc:
                _checked_recovery_json(raw, 'resp_bound')
            self.assertEqual(exc.exception.response_id, 'resp_bound')
            raw.parse.assert_not_called()

    def test_refuse_unisolated_sdk_or_unknown_redirect_option(self):
        from unittest.mock import Mock
        client = Mock()
        private = SimpleNamespace(request=Mock())
        private.post = lambda path, **kw: private.request(kw['cast_to'], object())
        for copy in (client, private):
            client.with_options.return_value = copy
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_write(client, self.root, {}, **self.options())
        client.post.assert_not_called()

    async def test_transport_params_cannot_change_a_write_receipt(self):
        from unittest.mock import Mock
        client = Mock()
        lookup = client.with_options.return_value
        lookup.default_query = {}
        lookup._client.params = {'extra': '1'}
        for path, body in [(self.root, {}), (self.target, dict(items=[])),
                           (self.root+'/conv_a', dict(metadata={})),
                           ('/v1/chat/completions/user_id', dict(metadata=None))]:
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                recover_stored_write(client, path, body, **self.options())
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                await recover_stored_write_async(client, path, body, **self.options())
        lookup.post.assert_not_called()

    async def test_null_metadata_and_empty_page(self):
        from unittest.mock import Mock, AsyncMock
        client = Mock()
        sdk = client.with_options.return_value
        for path, body, reply in [
            (self.root, {}, dict(object='conversation', id='conv_a', created_at=42, metadata={})),
            (self.root + '/conv_a', dict(metadata=None),
             dict(object='conversation', id='conv_a', created_at=42, metadata={})),
            ('/v1/chat/completions/user_id', dict(metadata=None),
             self.chat_reply(None)),
            (self.target, dict(items=[]), dict(object='list', data=[], first_id='', last_id='', has_more=False)),
        ]:
            sdk.post = AsyncMock(return_value=reply)
            self.assertEqual(await recover_stored_write_async(client, path, body, **self.options()), reply)
            sdk.post.assert_awaited_once()
            self.assertIs(sdk.post.call_args.kwargs['body']['q4t_replay_only'], True)


class ReceiptLookupTests(unittest.IsolatedAsyncioTestCase):
    receipt = dict(header='Idempotency-Key', requires_store=True, lookup_field='q4t_replay_only',
                   lookup_value=True, recovery='retrieve_original_resource_or_stream',
                   missing_receipt='stored_write_outcome_unknown')

    def test_recovery_copy_retains_project_and_checks_shared_headers_after_auth(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from tools.serve_responses.stream_client import _recovery_client

        shared = SimpleNamespace(raw=[])
        copy = SimpleNamespace(request=Mock(), _client=SimpleNamespace(headers=shared),
                               _build_request=Mock(), organization='new', project='new',
                               _custom_headers={'X-Extra': 'later'})
        client = SimpleNamespace(with_options=Mock(return_value=copy), organization=None,
                                 project=None, _custom_headers={'X-Scope': 'first'})
        reader = _recovery_client(client, 'resp_a')
        client._custom_headers['X-Scope'] = 'changed'
        self.assertIsNone(reader.organization)
        self.assertIsNone(reader.project)
        self.assertEqual(reader._custom_headers, {'X-Scope': 'first'})
        shared.raw.append((b'x-extra', b'other'))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Shared HTTP headers') as caught:
            reader._build_request(None)
        self.assertEqual(caught.exception.response_id, 'resp_a')
        client.with_options.assert_called_once_with(max_retries=0)

    async def test_lookup_diagnostics_only_retain_verified_positions(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, AsyncMock
        request = dict(input='Q', stream=True)
        base = dict(id='resp_ok', object='response', status='in_progress', store=True,
                    metadata={}, output=[], background=False)
        opts = dict(key='chosen', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        for prior in (None, 'resp_ok'):
            for fields, number in [({}, 0), ({'id': 'msg_wrong'}, 0), ({'object': 'message'}, 0), ({}, 1)]:
                start = dict(type='response.created', sequence_number=number, response=dict(base, **fields))

                def events():
                    yield start
                    raise ResponseStreamProtocolError('bad next event', None)

                async def asynchronous():
                    for event in events():
                        yield event

                for sync in (True, False):
                    client = Mock()
                    client.with_options.return_value.responses.create = (
                        Mock(return_value=nullcontext(events())) if sync else
                        AsyncMock(return_value=nullcontext(asynchronous())))
                    with self.assertRaises(ResponseStreamProtocolError) as caught:
                        if sync:
                            recover_stored_response(client, request, response_id=prior, **opts)
                        else:
                            await recover_stored_response_async(client, request, response_id=prior, **opts)
                    self.assertEqual(caught.exception.response_id, prior if fields or number else 'resp_ok')

    async def test_late_lookup_error_keeps_event_but_not_unconfirmed_terminal_id(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, AsyncMock
        request = dict(input='Q', stream=True)
        resource = dict(id='resp_x', object='response', status='failed', error=None,
                        store=True, metadata={}, output=[], background=False)
        diagnostic = dict(type='error', sequence_number=1, code='object_commit_unknown', message='check')
        frames = [dict(type='response.failed', sequence_number=0, response=resource), diagnostic]
        opts = dict(key='chosen', capabilities=dict(responses=dict(creation_receipt=self.receipt)))

        async def events():
            for frame in frames:
                yield frame

        for prior in (None, 'resp_x'):
            for sync in (True, False):
                client = Mock()
                client.with_options.return_value.responses.create = (
                    Mock(return_value=nullcontext(iter(frames))) if sync else
                    AsyncMock(return_value=nullcontext(events())))
                with self.assertRaises(ResponseStreamError) as caught:
                    if sync:
                        recover_stored_response(client, request, response_id=prior, **opts)
                    else:
                        await recover_stored_response_async(client, request, response_id=prior, **opts)
                self.assertIs(caught.exception.event, diagnostic)
                self.assertEqual(caught.exception.response_id, prior)

    async def test_write_recovery_rejects_operation_defaults(self):
        from unittest.mock import Mock
        request = dict(input='Q', background=True)
        lookup = dict(key='chosen', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        for beta in (True, False):
            for name in ('Idempotency-key', b'x-stainless-Retry-Count'):
                client = Mock()
                private = client.with_options.return_value
                private._client.headers = {name: '7'}
                for sync, asynchronous, opts in [
                        (recover_stored_response, recover_stored_response_async, lookup),
                        (cancel_background_response, cancel_background_response_async, dict(response_id='resp_a'))]:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'operation headers'):
                        sync(client, request, beta=beta, **opts)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'operation headers'):
                        await asynchronous(client, request, beta=beta, **opts)
                self.assertFalse(private.responses.mock_calls or private.beta.responses.mock_calls)

    async def test_multi_agent_is_never_selected_by_recovery_defaults(self):
        from unittest.mock import Mock
        request = dict(input='Q', background=True)
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        for beta in (False, True):
            for source in ('sdk', 'transport'):
                client = Mock()
                copy = client.with_options.return_value
                headers = {'oPenAi-beTA': 'responses_multi_agent=v1'}
                if source == 'sdk':
                    copy._custom_headers = headers
                else:
                    copy._client.headers = headers
                cursor = ResponseStreamCursor('resp_a', 0)
                for sync, asynchronous, opts in [
                        (recover_stored_response, recover_stored_response_async, lookup),
                        (retrieve_stored_response, retrieve_stored_response_async, dict(response_id='resp_a')),
                        (cancel_background_response, cancel_background_response_async, dict(response_id='resp_a')),
                        (resume_stored_response, resume_stored_response_async, dict(cursor=cursor))]:
                    body = dict(input='Q', stream=True) if 'cursor' in opts else request
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'OpenAI-Beta'):
                        sync(client, body, beta=beta, multi_agent=False, **opts)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'OpenAI-Beta'):
                        await asynchronous(client, body, beta=beta, multi_agent=True, **opts)
                self.assertFalse(copy.responses.mock_calls or copy.beta.responses.mock_calls)
                self.assertEqual(cursor.sequence_number, 0)

    async def test_resume_requires_an_unfinished_single_target(self):
        from unittest.mock import Mock
        request = dict(stream=True, input='Q')
        valid = ResponseStreamCursor('resp_a', 0)
        finished = ResponseStreamCursor('resp_a')
        terminal = dict(object='response', id='resp_a', status='completed', output=[])
        read_response_terminal([dict(type='response.completed', sequence_number=0, response=terminal)],
                               cursor=finished)
        client = Mock()
        for cursor, body, extra in [
                (None, request, {}), (ResponseStreamCursor(), request, {}),
                (ResponseStreamCursor('resp_a?beta=true'), request, {}),
                (finished, request, {}), (valid, dict(request, stream=False), {}),
                (valid, request, dict(beta='true')), (valid, request, dict(multi_agent=1)),
                (valid, request, dict(retrieval_include=['unknown']))]:
            with self.assertRaises(ResponseStreamProtocolError):
                resume_stored_response(client, body, cursor=cursor, **extra)
            with self.assertRaises(ResponseStreamProtocolError):
                await resume_stored_response_async(client, body, cursor=cursor, **extra)
        client.with_options.assert_not_called()
        scoped = client.with_options.return_value
        scoped.beta = None
        scoped.responses.retrieve.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            resume_stored_response(client, request, cursor=valid, beta=True)
        scoped.responses.retrieve.assert_called_once_with(
            'resp_a', starting_after=0, stream=True, extra_query={'beta': 'true'})
        self.assertEqual(valid.sequence_number, 0)
        self.assertFalse(valid.terminal)

    async def test_beta_is_an_explicit_boolean_not_a_wire_field(self):
        from unittest.mock import Mock
        request = dict(background=True, input='Q')
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        known = dict(response_id='resp_a')
        for sync, asynchronous, opts in [
                (recover_stored_response, recover_stored_response_async, lookup),
                (retrieve_stored_response, retrieve_stored_response_async, known),
                (cancel_background_response, cancel_background_response_async, known)]:
            for body, beta in [(request, 'true'), (request, 1), (request, None),
                               (dict(request, beta=True), False), (dict(request, betas=[]), True)]:
                with self.assertRaises(ResponseStreamProtocolError):
                    sync(None, body, beta=beta, **opts)
                with self.assertRaises(ResponseStreamProtocolError):
                    await asynchronous(None, body, beta=beta, **opts)
            for named in (False, True):
                client = Mock()
                copy = client.with_options.return_value
                if not named:
                    copy.beta = None
                api = copy.beta.responses if named else copy.responses
                send = (api.create if opts is lookup else api.retrieve
                        if sync is retrieve_stored_response else api.cancel)
                send.side_effect = TimeoutError
                with self.assertRaises(TimeoutError):
                    sync(client, request, beta=True, multi_agent=True, **opts)
                send.assert_called_once()
                kwargs = send.call_args.kwargs
                self.assertEqual(kwargs.get('extra_query'), None if named else {'beta': 'true'})
                self.assertEqual(kwargs['extra_headers']['OpenAI-Beta'], 'responses_multi_agent=v1')
                self.assertNotIn('beta', kwargs.get('extra_body', {}))
                client.with_options.assert_called_once_with(max_retries=0)

    def test_recovery_rechecks_both_query_sources_around_url_construction(self):
        from unittest.mock import Mock
        for source in ('sdk', 'transport'):
            for phase in ('before', 'during'):
                with self.subTest(source=source, phase=phase):
                    client = Mock()
                    view = client.with_options.return_value
                    view.default_query = {}
                    view._client.params = {}
                    defaults = view.default_query if source == 'sdk' else view._client.params
                    def build():
                        defaults['beta'] = 'true'
                        return SimpleNamespace(headers=Mock(get_list=Mock(return_value=[])))

                    def retrieve(*args, **kwargs):
                        if phase == 'before':
                            defaults['beta'] = 'true'
                        view._build_request()
                        self.fail('Unexpected transport call')

                    view._build_request = Mock(side_effect=build)
                    view.responses.retrieve.side_effect = retrieve
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                        retrieve_stored_response(client, dict(input='Q'), response_id='resp_a')
                    self.assertEqual(defaults, dict(beta='true'))

    async def test_original_tool_choice_blocks_all_io(self):
        from unittest.mock import Mock
        client = Mock()
        fn = dict(type='function', name='read')
        docs = dict(type='namespace', name='docs', tools=[fn], description='Docs')
        server = dict(type='mcp', server_label='docs', allowed_tools=['title'])
        request = dict(input='read', tools=[docs, server], background=True)
        group = dict(type='allowed_tools', mode='auto', tools=[fn])
        mcp = dict(type='mcp', server_label='docs')
        title = dict(mcp, name='title')
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        web = dict(type='web_search')
        for choice in (None, 'sometimes', {}, dict(group, tools=[]), dict(group, mode='bad'),
                       dict(group, extra=None), dict(group, tools=[fn, dict(fn, name='docs.read')]),
                       dict(group, tools=[fn, group]), dict(fn, description=None), dict(fn, name='wrong'),
                       dict(fn, type='custom'), dict(group, tools=[mcp, title]), dict(mcp, name='private'),
                       dict(mcp, server_label='other'), dict(title, extra=0), dict(type='shell'), web):
            body = dict(request, tool_choice=choice)
            for sync, asynchronous, flags in (
                    (retrieve_stored_response, retrieve_stored_response_async, dict(response_id='resp_a')),
                    (cancel_background_response, cancel_background_response_async, dict(response_id='resp_a')),
                    (recover_stored_response, recover_stored_response_async, lookup)):
                with self.assertRaises(ResponseStreamProtocolError):
                    sync(client, body, **flags)
                with self.assertRaises(ResponseStreamProtocolError):
                    await asynchronous(client, body, **flags)
            saved = ResponseStreamCursor('resp_a', 2)
            for method in (resume_stored_response, resume_stored_response_async):
                with self.assertRaises(ResponseStreamProtocolError):
                    value = method(client, dict(body, stream=True), cursor=saved)
                    if method is resume_stored_response_async:
                        await value
            self.assertEqual((saved.sequence_number, saved.terminal), (2, False))
            cursor = ResponseStreamCursor()
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(iter([None]), request=body, cursor=cursor)
            self.assertIsNone(cursor.sequence_number)
        self.assertEqual(client.mock_calls, [])
        response = dict(id='resp_a', object='response', status='completed', background=True, output=[])
        for choice in (group, dict(group, tools=[dict(fn, name='docs.read'), title]),
                       dict(group, tools=[dict(mcp, name=None)])):
            self.assertIs(read_response_resource(response, request=dict(request, tool_choice=choice)), response)
        # Absent history cannot prove that the submitted selector is unknown.
        inherited = dict(request, previous_response_id='resp_p', tool_choice=dict(group, tools=[web]))
        prior = dict(response, previous_response_id='resp_p')
        self.assertIs(read_response_resource(prior, request=inherited), prior)
        history = dict(inherited=dict(previous_response_id='resp_p', items=[]))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(prior, request=inherited, tool_history=history)
        history['inherited']['items'].append(dict(id='d', role='developer', type='additional_tools', tools=[web]))
        self.assertIs(read_response_resource(prior, request=inherited, tool_history=history), prior)

    async def test_original_tool_choice_at_mcp_bounds_and_missing_history(self):
        from unittest.mock import Mock
        server = dict(type='mcp', server_label='docs', server_url='https://example.test/mcp')
        mcp = dict(type='mcp', server_label='docs')
        group = dict(type='allowed_tools', mode='auto', tools=[mcp])
        client = Mock()
        body = dict(input='go', tools=[server], background=True)
        cases = [dict(body, tools=[dict(server, allowed_tools=empty)], tool_choice=choice)
                 for empty in ([], dict(tool_names=[])) for choice in (mcp, group, 'required')]
        limit = 'é' * 128
        for edit in (dict(name=limit+'x'), dict(server_label=limit+'x')):
            cases.append(dict(body, previous_response_id='resp_p', tool_choice=dict(mcp, **edit)))
        for invalid in cases:
            with self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(client, invalid, response_id='resp_a')
            with self.assertRaises(ResponseStreamProtocolError):
                await cancel_background_response_async(client, invalid, response_id='resp_a')
        self.assertEqual(client.mock_calls, [])
        reply = dict(id='resp_a', object='response', background=True, status='completed', output=[])
        valid = dict(body, tools=[dict(server, server_label=limit)],
                     tool_choice=dict(group, tools=[dict(mcp, server_label=limit, name=limit)]))
        self.assertIs(read_response_resource(reply, request=valid), reply)
        web = dict(type='web_search')
        prior = dict(reply, previous_response_id='resp_p')
        for choice in ('required', web, dict(group, mode='required', tools=[web])):
            original = dict(body, tools=[web], previous_response_id='resp_p', tool_choice=choice)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required'):
                read_response_resource(prior, request=original)
            interrupted = dict(prior, status='incomplete')
            self.assertIs(read_response_resource(interrupted, request=original), interrupted)
            warm = dict(original, prompt_cache_options=dict(prewarm=True))
            self.assertIs(read_response_resource(prior, request=warm), prior)

    async def test_hosted_agent_names_check_the_effective_directory(self):
        from unittest.mock import Mock
        client = Mock()
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        response = dict(id='resp_a', object='response', status='completed', background=True, output=[])
        agent = dict(enabled=True, max_concurrent_subagents=0)
        for action in ('list_agents', 'spawn_agent', 'wait_agent', 'send_message', 'followup_task', 'interrupt_agent'):
            name = 'multi_agent_' + action
            tool = dict(type='function', name=name)
            request = dict(input='read', tools=[tool], multi_agent=agent, background=True, tool_choice='none')
            for sync, asynchronous, flags in (
                    (retrieve_stored_response, retrieve_stored_response_async, dict(response_id='resp_a')),
                    (cancel_background_response, cancel_background_response_async, dict(response_id='resp_a')),
                    (recover_stored_response, recover_stored_response_async, lookup)):
                for beta in (True, False):
                    opts = dict(multi_agent=True, beta=beta, **flags)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                        sync(client, request, **opts)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                        await asynchronous(client, request, **opts)
            saved = ResponseStreamCursor('resp_a', 2)
            stream = dict(request, stream=True)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                resume_stored_response(client, stream, cursor=saved, multi_agent=True)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                await resume_stored_response_async(client, stream, cursor=saved, multi_agent=True)
            self.assertEqual((saved.sequence_number, saved.terminal), (2, False))
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                read_response_terminal([], request=request, cursor=cursor)
            self.assertIsNone(cursor.sequence_number)
            self.assertFalse(cursor.terminal)
            call = dict(id='f', type='function_call', name=name, call_id='c', arguments='{}')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                response_client_calls(dict(response, output=[call]), request=dict(request, tool_choice='auto'))
            # A completed later replacement occupies the same public name.
            replace = dict(type='additional_tools', role='developer', id='old',
                           tools=[dict(type='custom', name=name)])
            inherited = dict(conversation='c', items=[replace])
            resource = dict(response, conversation=dict(id='c'))
            current = dict(request, conversation='c')
            self.assertIs(read_response_resource(resource, request=current,
                                                 tool_history=dict(inherited=inherited)), resource)
            replace['tools'] = [tool]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                retrieve_stored_response(client, dict(current, tools=[]), tool_history=dict(inherited=inherited),
                                         multi_agent=True, response_id='resp_a')
        self.assertEqual(client.mock_calls, [])
        custom = dict(type='custom', name='multi_agent_list_agents')
        base = dict(input='read', background=True, multi_agent=agent)
        for choice in ({}, dict(tool_choice='auto'), dict(tool_choice='required')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                read_response_resource(response, request=dict(base, tools=[custom], **choice))
        # "none" omits the hosted definitions, and a namespaced tool has a different model name.
        for update in (dict(tools=[custom], tool_choice='none'), dict(tools=[dict(
                type='namespace',name='docs',description='Docs',tools=[custom])])):
            self.assertIs(read_response_resource(response, request=dict(base, **update)), response)
        for extra, limit in (({},122), (dict(session='managed'),120)):
            tools = [dict(type='function', name=f't{i}') for i in range(limit)]
            request = dict(base, tools=tools, **extra)
            self.assertIs(read_response_resource(response, request=request), response)
            tools.append(dict(type='custom', name='end'))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
                read_response_resource(response, request=request)
            self.assertIs(read_response_resource(response, request=dict(request, tool_choice='none')), response)
        for name in ('multi_agent_resume_subagent', 'multi_agent_close_subagent'):
            request = dict(input='read', tools=[dict(type='function', name=name)], multi_agent=agent,
                           background=True)
            self.assertIs(read_response_resource(response, request=request), response)
            for key in ('agent', 'session'):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                    read_response_resource(response, request=dict(request, **{key:'managed'}))

    async def test_agent_configuration_checks_the_operation_before_access(self):
        from unittest.mock import Mock
        client = Mock()
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        ok = [None, dict(enabled=False), dict(enabled=True), dict(enabled=False, max_concurrent_subagents=0),
              dict(enabled=True, max_concurrent_subagents=1.0), dict(enabled=True, max_concurrent_subagents=2**54)]
        invalid = [True, [], {}, dict(enabled=1), dict(enabled=True, other=None)]
        invalid.extend(dict(enabled=False, max_concurrent_subagents=n)
                       for n in (None, True, '1', -1, 0.5, float('inf'), 10**400))
        response = dict(id='resp_a', object='response', output=[], status='completed', background=True)
        for index, config in enumerate(ok + invalid):
            request = dict(input='read', background=True, multi_agent=config)
            for sync, asynchronous, flags in (
                    (retrieve_stored_response, retrieve_stored_response_async, dict(response_id='resp_a')),
                    (cancel_background_response, cancel_background_response_async, dict(response_id='resp_a')),
                    (recover_stored_response, recover_stored_response_async, lookup)):
                opts = dict(beta=True, multi_agent=index >= len(ok), **flags)
                with self.subTest(method=sync.__name__, config=config):
                    with self.assertRaises(ResponseStreamProtocolError):
                        sync(client, request, **opts)
                    with self.assertRaises(ResponseStreamProtocolError):
                        await asynchronous(client, request, **opts)
            if index >= len(ok):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(response, request=request)
            else:
                self.assertIs(read_response_resource(response, request=request), response)
                echo = dict(response, multi_agent=config)
                self.assertIs(read_response_resource(echo, request=request), echo)
                for change in (dict(enabled=1), dict(enabled=True, max_concurrent_subagents=3)):
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(dict(response, multi_agent=change), request=request)
        self.assertEqual(client.mock_calls, [])

        # Pydantic may store an undeclared echo only in model_extra.
        request = dict(input='read', background=True, multi_agent=dict(enabled=True))
        for value in (None, dict(enabled=False), SimpleNamespace(
                enabled=True, model_fields_set={'enabled'}, model_extra={'other':True})):
            extra = dict(multi_agent=value)
            sdk = SimpleNamespace(**response, model_fields_set=set(response), model_extra=extra)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(sdk, request=request)
            literal = dict(response, model_extra=extra)
            self.assertIs(read_response_resource(literal, request=request), literal)
        sdk = SimpleNamespace(**response, model_fields_set=set(response),
                              model_extra=dict(multi_agent=dict(enabled=True)))
        self.assertIs(read_response_resource(sdk, request=request), sdk)

    async def test_recovery_rejects_implicit_selectors_before_transport(self):
        from unittest.mock import Mock
        request = dict(background=True, input='Q')
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        for base, sdk, http in [('?extra=1', {}, {}), ('#fragment', {}, {}),
                                ('', {'include[]': 'reasoning.encrypted_content'}, {}),
                                ('', {}, {'stream': 'true'})]:
            client = Mock()
            copy = client.with_options.return_value
            copy.base_url = 'https://q4t.invalid/gateway/v1' + base
            copy.default_query = sdk
            copy._client.params = http
            for sync, asynchronous, opts in [
                    (recover_stored_response, recover_stored_response_async, lookup),
                    (retrieve_stored_response, retrieve_stored_response_async,
                     dict(response_id='resp_a', retrieval_include=['web_search_call.results'])),
                    (cancel_background_response, cancel_background_response_async, dict(response_id='resp_a'))]:
                with self.subTest(base=base, defaults=sdk, params=http, method=sync.__name__):
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                        sync(client, request, **opts)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected SDK query'):
                        await asynchronous(client, request, **opts)
            self.assertFalse(copy.responses.mock_calls)

    async def test_cancel_rejects_unsafe_target_before_sdk(self):
        from unittest.mock import Mock
        client = Mock()
        for change in [dict(response_id=rid) for rid in (None, 'resp_', 'resp_x/other', 'x', 'resp_x\n')] + [
                dict(multi_agent='true'), dict(request={}), dict(request={'background': 1}),
                dict(request={'background': False}), dict(request={'background': True, 'store': False}),
                dict(request={'background': True, 'extra_headers': {}}),
                dict(request={'background': True, 'include': 'file_search_call.results'}),
                dict(request={'background': True, 'top_logprobs': 21}),
                dict(request={'background': True, 'model': ''}),
                dict(request={'background': True, 'previous_response_id': 'resp_b', 'conversation': 'conv_a'})]:
            args = dict(request={'background': True}, response_id='resp_a')
            args.update(change)
            with self.subTest(change=change):
                with self.assertRaises(ResponseStreamProtocolError):
                    cancel_background_response(client, **args)
                with self.assertRaises(ResponseStreamProtocolError):
                    await cancel_background_response_async(client, **args)
        self.assertFalse(client.mock_calls)

    async def test_cancel_binds_receipt_and_never_polls_or_retries(self):
        from unittest.mock import Mock, AsyncMock
        for asynchronous in (False, True):
            for change, failure in [({}, None), ({'id': 'resp_other'}, ResponseStreamProtocolError),
                                    ({'store': False}, ResponseStreamProtocolError),
                                    ({'metadata': {'job': 'wrong'}}, ResponseStreamProtocolError),
                                    ({'status': 'in_progress'}, ResponsePending),
                                    ({}, ConnectionError)]:
                request = dict(input='Q', background=True, stream=True, metadata={'job': 'one'},
                               multi_agent=None if asynchronous else dict(enabled=False))
                reply = dict(id='resp_a', object='response', background=True, store=True,
                             status='cancelled', output=[], metadata={'job': 'one'})
                reply.update(change)
                def send(*args, **kwargs):
                    request['metadata']['job'] = 'changed'
                    if failure is ConnectionError:
                        raise ConnectionError('disconnected')
                    return reply
                client = Mock()
                sdk = client.with_options.return_value.responses
                sdk.cancel = (AsyncMock if asynchronous else Mock)(side_effect=send)
                async def cancel():
                    args = dict(response_id='resp_a', multi_agent=True)
                    if asynchronous:
                        return await cancel_background_response_async(client, request, **args)
                    return cancel_background_response(client, request, **args)
                if failure:
                    with self.assertRaises(failure):
                        await cancel()
                else:
                    self.assertIs(await cancel(), reply)
                client.with_options.assert_called_once_with(max_retries=0)
                sdk.cancel.assert_called_once_with('resp_a', extra_headers={'OpenAI-Beta': 'responses_multi_agent=v1'})
                sdk.create.assert_not_called()
                sdk.retrieve.assert_not_called()

    async def test_known_id_rejects_unsafe_requests_before_get(self):
        from unittest.mock import Mock
        client = Mock()
        for change in [dict(response_id=x) for x in (
                None, 'resp_', 'wrong', 'resp_a/extra', 'resp_a?stream=true', 'resp_X\n',
                'resp_' + 'r' * 124)] + [dict(multi_agent=1), dict(retrieval_include='url'),
                dict(retrieval_include=['bad']), dict(retrieval_include=[{}]),
                dict(request={'store': False}), dict(request={'extra_query': {}}),
                dict(request={'q4t_replay_only': True})]:
            args = dict(request={}, response_id='resp_valid')
            args.update(change)
            with self.subTest(change=change):
                with self.assertRaises(ResponseStreamProtocolError):
                    retrieve_stored_response(client, **args)
                with self.assertRaises(ResponseStreamProtocolError):
                    await retrieve_stored_response_async(client, **args)
        self.assertFalse(client.mock_calls)

    async def test_known_id_freezes_original_context_and_polls_only_once(self):
        from unittest.mock import AsyncMock, Mock
        for asynchronous in (False, True):
            request = dict(background=True, stream=True, metadata={'job': 'one'}, input='Q')
            snapshot = dict(id='resp_a', object='response', background=True, store=True,
                            status='in_progress', output=[], metadata={'job': 'one'})
            def once(*args, **kwargs):
                request['metadata']['job'] = 'changed'
                return snapshot
            client = Mock()
            stub = (AsyncMock if asynchronous else Mock)(side_effect=once)
            client.with_options.return_value.responses.retrieve = stub
            fields = ['file_search_call.results'] * 2
            opts = dict(response_id='resp_a', retrieval_include=fields, multi_agent=True)
            with self.assertRaises(ResponsePending) as pending:
                if asynchronous:
                    await retrieve_stored_response_async(client, request, **opts)
                else:
                    retrieve_stored_response(client, request, **opts)
            self.assertEqual((pending.exception.response_id, pending.exception.status),
                             ('resp_a', 'in_progress'))
            client.with_options.assert_called_once_with(max_retries=0)
            stub.assert_called_once_with('resp_a', include=fields[:1],
                                         extra_headers={'OpenAI-Beta': 'responses_multi_agent=v1'})
            client.with_options.return_value.responses.create.assert_not_called()

    async def test_pending_recovery_checks_frozen_history_before_handling_an_id(self):
        from unittest.mock import Mock, AsyncMock
        for by_key in (True, False):
            for sync in (True, False):
                for status in ('queued', 'in_progress'):
                    for conflict in (None, 'history', 'previous', 'approval'):
                        rid = 'resp_prior' if conflict == 'previous' else 'resp_found'
                        body = dict(input='Q', previous_response_id='resp_prior', background=True)
                        snap = dict(object='response', id=rid, previous_response_id='resp_prior', status=status,
                                    store=True, background=True, output=[], metadata={})
                        items = []
                        if conflict == 'approval':
                            decision = dict(type='mcp_approval_response', approval_request_id='ask', approve=True)
                            items.append(dict(decision, id='old', approve=False))
                            body['input'] = [decision]
                        prior = dict(previous_response_id='wrong' if conflict == 'history' else 'resp_prior', items=items)
                        options = dict(tool_history=dict(inherited=prior))
                        client = Mock()
                        def received(*args, **kwargs):
                            prior.update(previous_response_id='resp_prior' if conflict else 'changed', items=[])
                            return snap
                        send = (Mock if sync else AsyncMock)(side_effect=received)
                        sdk = client.with_options.return_value.responses
                        if by_key:
                            sdk.create = send
                            options.update(key='k', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
                            read = recover_stored_response if sync else recover_stored_response_async
                        else:
                            sdk.retrieve = send
                            options.update(response_id=rid)
                            read = retrieve_stored_response if sync else retrieve_stored_response_async
                        with self.subTest(by_key=by_key, sync=sync, status=status, conflict=conflict):
                            with self.assertRaises(ResponseStreamProtocolError if conflict else ResponsePending) as err:
                                if sync:
                                    read(client, body, **options)
                                else:
                                    await read(client, body, **options)
                            self.assertEqual(err.exception.response_id, None if by_key and conflict else rid)
                            # A first lookup by key cannot compare an unknown response ID.
                            if conflict in ('history', 'approval') or conflict == 'previous' and not by_key:
                                send.assert_not_called()
                            else:
                                send.assert_called_once()
                            sdk.cancel.assert_not_called()

    async def test_pending_work_binds_published_approvals_without_closing_open_items(self):
        from unittest.mock import Mock, AsyncMock
        decision = dict(type='mcp_approval_response', approval_request_id='ask', approve=True)
        proposal = dict(type='mcp_approval_request', id='ask', name='read', server_label='project', arguments='{}')
        body = dict(input=[decision], previous_response_id='resp_prior', background=True)
        call = dict(proposal, type='mcp_call', id='call', approval_request_id='ask', status='calling',
                    output=None, error=None)
        snap = dict(object='response', id='resp_found', previous_response_id='resp_prior',
                    status='in_progress', store=True, background=True, metadata={})
        for item, valid in ((call, True), (dict(call, name='other'), False),
                            (dict(call, status='in_progress', arguments='{'), True),
                            (dict(call, status='in_progress', arguments='['), False),
                            (dict(type='code_interpreter_call', id='ci', status='interpreting'), True)):
            for sync in (True, False):
                client = Mock()
                send = (Mock if sync else AsyncMock)(return_value=dict(snap, output=[item]))
                client.with_options.return_value.responses.create = send
                opts = dict(key='saved', capabilities=dict(responses=dict(creation_receipt=self.receipt)),
                            mcp_approval_requests=[proposal])
                with self.assertRaises(ResponsePending if valid else ResponseStreamProtocolError) as error:
                    if sync:
                        recover_stored_response(client, body, **opts)
                    else:
                        await recover_stored_response_async(client, body, **opts)
                self.assertEqual(error.exception.response_id, 'resp_found' if valid else None)
                send.assert_called_once()

    def test_open_search_checks_execution_and_reserves_a_visible_client_id(self):
        from unittest.mock import Mock
        prior = dict(type='function_call_output', id='out', call_id='prior', output='answer')
        for execution in ('server', 'client'):
            tool = dict(type='tool_search', execution=execution)
            request = dict(input=[prior], tools=[tool], background=True)
            start = dict(type='tool_search_call', id='ts', execution=execution, status='in_progress',
                         call_id='fresh' if execution == 'client' else None, arguments={})
            for change in ({}, {'call_id': 'prior'}, {'arguments': {'paths': ['x']}}):
                client = Mock()
                stub = client.with_options.return_value.responses.retrieve
                stub.return_value = dict(id='resp_live', object='response', status='in_progress', metadata={},
                                         tools=[tool], background=True, store=True, output=[dict(start, **change)])
                with self.assertRaises(ResponseStreamProtocolError if change else ResponsePending) as err:
                    retrieve_stored_response(client, request, response_id='resp_live')
                self.assertEqual(err.exception.response_id, 'resp_live')
                stub.assert_called_once()

    async def test_invalid_json_lookup_cannot_supply_a_new_id(self):
        from unittest.mock import Mock, AsyncMock
        body = dict(input='Q', previous_response_id='resp_prior')
        reply = dict(object='response', id='resp_found', previous_response_id='wrong', status='completed',
                     output=[], store=True, background=False, metadata={})
        for known in (None, 'resp_found'):
            opts = dict(key='k', capabilities=dict(responses=dict(creation_receipt=self.receipt)), response_id=known)
            for sync in (True, False):
                client = Mock()
                client.with_options.return_value.responses.create = (Mock if sync else AsyncMock)(return_value=reply)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'context differs') as error:
                    if sync:
                        recover_stored_response(client, body, **opts)
                    else:
                        await recover_stored_response_async(client, body, **opts)
                self.assertEqual(error.exception.response_id, known)

    async def test_self_parent_is_neither_a_polling_id_nor_a_completed_answer(self):
        from unittest.mock import Mock, AsyncMock
        body = dict(input='Q', previous_response_id='resp_prev', background=True)
        for status in ('queued', 'in_progress', 'completed'):
            reply = dict(object='response', id='resp_prev', previous_response_id='resp_prev', status=status,
                         output=[], store=True, background=True, metadata={})
            opts = dict(key='k', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
            for sync in (True, False):
                client = Mock()
                client.with_options.return_value.responses.create = (Mock if sync else AsyncMock)(return_value=reply)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'reuses its previous') as err:
                    if sync:
                        recover_stored_response(client, body, **opts)
                    else:
                        await recover_stored_response_async(client, body, **opts)
                self.assertIsNone(err.exception.response_id)

    async def test_recovery_checks_tool_defaults_before_returning_a_pending_id(self):
        from unittest.mock import Mock, AsyncMock
        options = dict(key='k', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        base = dict(id='resp_pending',object='response',status='queued',store=True,background=True,
                    metadata={},output=[],created_at=1,tools=[],tool_choice='auto',parallel_tool_calls=True,
                    max_tool_calls=None)
        for original in ({},dict(max_tool_calls=None,parallel_tool_calls=None)):
            body = dict(input='Q',background=True,**original)
            for change in ({},dict(tool_choice='none'),dict(max_tool_calls=1),dict(parallel_tool_calls=False)):
                for sync in (False,True):
                    client = Mock()
                    send = (Mock if sync else AsyncMock)(return_value=dict(base,**change))
                    client.with_options.return_value.responses.create = send
                    error = ResponseStreamProtocolError if change else ResponsePending
                    with self.subTest(sync=sync, original=original, change=change):
                        with self.assertRaises(error) as caught:
                            if sync:
                                recover_stored_response(client, body, **options)
                            else:
                                await recover_stored_response_async(client, body, **options)
                        self.assertEqual(caught.exception.response_id, None if change else base['id'])
                        self.assertEqual(send.call_count, 1)

    def test_resume_tool_default_conflict_preserves_the_last_confirmed_position(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        client = Mock()
        get = client.with_options.return_value.responses.retrieve
        body = dict(input='Q', stream=True)
        base = dict(id='resp_a', object='response', status='in_progress', background=False,
                    store=True, metadata={}, output=[])
        cursor = ResponseStreamCursor(base['id'])
        opening = dict(type='response.created', sequence_number=0, response=base)
        end = dict(type='response.completed', sequence_number=1,
                   response=dict(base, status='completed', tool_choice='auto'))
        bad = dict(end, response=dict(end['response'], tool_choice='none'))
        get.side_effect = [nullcontext([opening, bad]), nullcontext([end])]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool choice'):
            resume_stored_response(client, body, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        self.assertFalse(cursor.terminal)
        self.assertIs(resume_stored_response(client, body, cursor=cursor), end['response'])
        self.assertTrue(cursor.terminal)
        get.assert_called_with(base['id'], stream=True, starting_after=0)

    def test_full_replay_binds_the_observed_diagnostic(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        request = dict(input='Q', stream=True)
        base = dict(id='resp_a', object='response', status='in_progress', store=True,
                    background=False, metadata={}, output=[])
        created = dict(type='response.created', sequence_number=0, response=base)
        failure = dict(code='server_error', message='Execution stopped', type='provider_error')
        for status, key, diagnostic, changed in (
                ('failed', 'error', failure, dict(failure, code='invalid_prompt')),
                ('failed', 'error', failure, dict(failure, type='other')),
                ('failed', 'error', failure, dict(failure, message='Other')),
                ('incomplete', 'incomplete_details', dict(reason='max_output_tokens'),
                 dict(reason='content_filter')),
                ('incomplete', 'incomplete_details', {}, dict(reason=None))):
            def frames(info):
                return [created, dict(type='response.' + status, sequence_number=1,
                                      response=dict(base, status=status, **{key: info}))]

            cursor = ResponseStreamCursor(base['id'])
            observed = read_response_terminal(frames(diagnostic), cursor=cursor, request=request)
            saved = deepcopy(observed)
            client = Mock()
            get = client.with_options.return_value.responses.retrieve
            get.side_effect = [nullcontext(frames(changed)), nullcontext(frames(diagnostic))]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Replay differs'):
                replay_stored_response(client, request, cursor=cursor, observed=observed)
            get.assert_called_once_with(base['id'], stream=True)
            self.assertEqual(replay_stored_response(client, request, cursor=cursor, observed=observed), saved)
            self.assertEqual(observed, saved)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (1, True))

    def test_full_replay_compares_accounting_and_resolved_settings(self):
        from contextlib import nullcontext
        from unittest.mock import Mock

        request = dict(input='Q', stream=True)
        base = dict(id='resp_a', object='response', status='in_progress', store=True,
                    background=False, metadata={}, output=[], created_at=20, tools=[],
                    tool_choice='auto', parallel_tool_calls=True, max_tool_calls=None)
        usage = dict(input_tokens=10, output_tokens=2, total_tokens=12,
                     input_tokens_details=dict(cached_tokens=1, cache_write_tokens=2),
                     output_tokens_details=dict(reasoning_tokens=1))
        end = dict(base, status='completed', usage=usage, completed_at=21,
                   temperature=0, prompt_cache_retention='in_memory',
                   prompt_cache_options=dict(mode='implicit', ttl='30m'))

        def frames(reply):
            return [dict(type='response.created', sequence_number=0, response=base),
                    dict(type='response.completed', sequence_number=1, response=reply)]

        cursor = ResponseStreamCursor(base['id'])
        observed = read_response_terminal(frames(end), cursor=cursor, request=request)
        saved = deepcopy(observed)
        client = Mock()
        get = client.with_options.return_value.responses.retrieve

        def replay(**change):
            get.return_value = nullcontext(frames(dict(end, **change)))
            return replay_stored_response(client, request, cursor=cursor, observed=observed)

        for change in (dict(usage=dict(usage, input_tokens=9, output_tokens=3)),
                       dict(usage=dict(usage, input_tokens_details=dict(cached_tokens=2, cache_write_tokens=1))),
                       dict(completed_at=21.5), dict(temperature=0.1), dict(instructions='Other'),
                       dict(access_programs=['other'])):
            with self.subTest(change=change), self.assertRaisesRegex(ResponseStreamProtocolError, 'Replay differs'):
                replay(**change)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache retention differs'):
            replay(prompt_cache_retention='24h')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt cache'):
            replay(prompt_cache_options=None)
        reply = replay(completed_at=21.0, temperature=-0.0, prompt_cache_retention='in-memory')
        self.assertEqual(reply['usage'], usage)
        self.assertEqual(observed, saved)
        self.assertEqual((cursor.sequence_number, cursor.terminal), (1, True))

    async def test_saved_operation_must_match_before_full_replay(self):
        from contextlib import nullcontext
        from unittest.mock import AsyncMock, Mock
        base = dict(id='resp_a', object='response', status='in_progress', background=False,
                    store=True, metadata={}, output=[])
        end = dict(base, status='completed')
        full = [dict(type='response.created', sequence_number=0, response=base),
                dict(type='response.completed', sequence_number=1, response=end)]
        for flags in ({}, dict(store=None, background=None, metadata=None),
                      dict(store=True, background=False, metadata={})):
            request = dict(input='Q', stream=True, **flags)
            for sync in (True, False):
                cursor = ResponseStreamCursor(base['id'])
                observed = read_response_terminal(full, cursor=cursor, request=request)
                client = Mock()
                api = client.with_options.return_value.responses
                api.retrieve = Mock() if sync else AsyncMock()

                async def replay(saved):
                    if sync:
                        return replay_stored_response(client, request, cursor=cursor, observed=saved)
                    return await replay_stored_response_async(client, request, cursor=cursor, observed=saved)

                for key, wrong in [('background', True), ('store', False), ('metadata', {'job': 'other'})]:
                    missing = dict(observed)
                    del missing[key]
                    for saved in (missing, dict(observed, **{key: None}), dict(observed, **{key: wrong}),
                                  dict(observed, **{key: int(observed[key] is True)})):
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original operation'):
                            await replay(saved)
                        api.retrieve.assert_not_called()
                async def events():
                    for frame in full:
                        yield frame
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'multi-agent'):
                    await replay(dict(observed, multi_agent=dict(enabled=True)))
                api.retrieve.assert_not_called()
                api.retrieve.return_value = nullcontext(full if sync else events())
                self.assertEqual(await replay(deepcopy(observed)), end)
                api.retrieve.assert_called_once_with(base['id'], stream=True)
                self.assertEqual((cursor.sequence_number, cursor.terminal), (1, True))

    async def test_full_replay_uses_one_get_and_preserves_the_verified_cursor(self):
        from contextlib import nullcontext
        from unittest.mock import AsyncMock, Mock
        body = dict(input='Q', stream=True)
        base = dict(id='resp_a', object='response', status='in_progress', background=False,
                    store=True, metadata={}, output=[])
        created = dict(type='response.created', sequence_number=0, response=base)
        progress = dict(type='response.in_progress', sequence_number=1, response=base)
        end = dict(type='response.completed', sequence_number=2, response=dict(base, status='completed'))
        full = [created, progress, end]
        auth = dict(key=bytes(range(32)), scope='docs')
        for sync in (True, False):
            client = Mock()
            api = client.with_options.return_value.responses
            api.retrieve = Mock() if sync else AsyncMock()
            cursor = ResponseStreamCursor(base['id'])
            observed = read_response_terminal(full, cursor=cursor, request=body)
            token = cursor.checkpoint(**auth)
            saved = ResponseStreamCursor.from_checkpoint(token, response_id=base['id'], **auth)

            async def replay(events, *, position=saved, seen=observed, request=body):
                async def stream():
                    for event in events:
                        yield event
                api.retrieve.reset_mock()
                api.retrieve.return_value = nullcontext(events if sync else stream())
                kwargs = dict(cursor=position, observed=seen)
                if sync:
                    return replay_stored_response(client, request, **kwargs)
                return await replay_stored_response_async(client, request, **kwargs)

            for params in (dict(seen=None), dict(seen=dict(observed, id='resp_other')),
                           dict(request=dict(body, input='changed')), dict(position=None)):
                with self.assertRaises(ResponseStreamProtocolError):
                    await replay(full, **params)
                api.retrieve.assert_not_called()
            for events in ([end], [dict(end, sequence_number=0)], [created, end], full[:-1],
                           [created, dict(end, sequence_number=1)], [*full, progress],
                           [created, progress, dict(end, response=dict(observed, id='resp_other'))]):
                with self.assertRaises(ResponseStreamProtocolError):
                    await replay(events)
                api.retrieve.assert_called_once_with(base['id'], stream=True)
                self.assertEqual(saved.checkpoint(**auth), token)
            for position, seen in ((saved, dict(observed, output=[dict(id='changed')])),
                                   (ResponseStreamCursor(base['id'], 2), None),
                                   (ResponseStreamCursor(base['id'], 0, saw_output=True), None)):
                with self.assertRaises(ResponseStreamProtocolError):
                    await replay(full, position=position, seen=seen)
            self.assertIs(await replay(full), observed)
            api.retrieve.assert_called_once_with(base['id'], stream=True)
            self.assertEqual(saved.checkpoint(**auth), token)
            api.create.assert_not_called()

    def test_replay_keeps_live_prompt_defaults_and_phase(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        body = dict(prompt=dict(id='pmpt_a'), stream=True)
        base = dict(id='resp_a', object='response', status='in_progress', background=False,
                    store=True, metadata={}, output=[], prompt=dict(id='pmpt_a', version='1'),
                    parallel_tool_calls=False)
        cursor = ResponseStreamCursor(base['id'])
        start = dict(type='response.created', sequence_number=0, response=base)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([start], request=body, cursor=cursor)
        client = Mock()
        get = client.with_options.return_value.responses.retrieve
        for changes in (dict(status='queued'), dict(prompt=dict(id='pmpt_a', version='2')),
                        dict(parallel_tool_calls=True), {}):
            resource = dict(base, **changes)
            reply = dict(resource, status='completed')
            end = dict(type='response.completed', sequence_number=1, response=reply)
            get.return_value = nullcontext([dict(start, response=resource), end])
            if changes:
                with self.assertRaises(ResponseStreamProtocolError):
                    replay_stored_response(client, body, cursor=cursor)
            else:
                self.assertIs(replay_stored_response(client, body, cursor=cursor), reply)
            self.assertEqual((cursor.sequence_number, cursor.terminal, cursor.prompt_version), (0, False, '1'))

    def test_prompt_tool_defaults_cannot_change_across_a_live_cursor(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        client = Mock()
        get = client.with_options.return_value.responses.retrieve
        body = dict(prompt=dict(id='pmpt_a', version='1'), stream=True)
        base = dict(id='resp_a', object='response', status='in_progress', background=False,
                    store=True, metadata={}, output=[], prompt=body['prompt'], tool_choice='none',
                    parallel_tool_calls=False, max_tool_calls=2)
        cursor = ResponseStreamCursor(base['id'])
        opening = dict(type='response.created', sequence_number=0, response=base)
        get.return_value = nullcontext([opening])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            resume_stored_response(client, body, cursor=cursor)
        for change in (dict(tool_choice='auto'), dict(parallel_tool_calls=True), dict(max_tool_calls=None), {}):
            reply = dict(base, status='completed', **change)
            get.return_value = nullcontext([dict(type='response.completed', sequence_number=1, response=reply)])
            if change:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Prompt tool setting changed'):
                    resume_stored_response(client, body, cursor=cursor)
                self.assertEqual(cursor.sequence_number, 0)
            else:
                self.assertIs(resume_stored_response(client, body, cursor=cursor), reply)
        self.assertTrue(cursor.terminal)

    def test_tool_defaults_allow_inherited_prompt_settings_and_sparse_notifications(self):
        from unittest.mock import Mock
        base = dict(id='resp_a',object='response',status='in_progress',store=True,background=False,
                    metadata={},output=[])
        prompt = dict(id='pmpt_test',version='2')
        client = Mock()
        def check(request,snapshot,acceptable):
            client.with_options.return_value.responses.retrieve.return_value = snapshot
            with self.assertRaises(ResponsePending if acceptable else ResponseStreamProtocolError):
                retrieve_stored_response(client,request,response_id=base['id'])
        check(dict(input='Q'),base,True)
        check(dict(input='Q'),dict(base,parallel_tool_calls=False),False)
        inherited = dict(base,created_at=1,prompt=prompt,tool_choice='none',parallel_tool_calls=False,max_tool_calls=2)
        check(dict(prompt=prompt),inherited,True)
        check(dict(prompt=prompt,parallel_tool_calls=None),inherited,False)
        check(dict(prompt=prompt,max_tool_calls=None),inherited,False)
        full = dict(base,created_at=1,tools=[],tool_choice='auto',parallel_tool_calls=True,max_tool_calls=None)
        for field in ('tool_choice','parallel_tool_calls','max_tool_calls'):
            missing = full.copy()
            del missing[field]
            check(dict(input='Q'),missing,False)
        with self.assertRaises(ResponseStreamProtocolError):
            retrieve_stored_response(None,dict(input='Q',tool_choice=None),response_id=base['id'])

    async def test_pending_id_requires_original_operation(self):
        from unittest.mock import AsyncMock, Mock
        options = dict(key='k', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        request = dict(input='Q', background=True, metadata={'run': '02', 'key': '会话'},
                       user='subject', safety_identifier='client', personality='friendly',
                       prompt_cache_key='', prompt_cache_retention='in-memory',
                       prompt_cache_options=dict(mode='explicit', ttl='12h'),
                       instructions='Read only', max_output_tokens=32, temperature=0, top_p=0.7)
        resource = dict(request, id='resp_pending', object='response', status='queued', store=True,
                        output=[], metadata={'key': '会话', 'run': '02'})
        for fields in ({}, dict(background=1), dict(background=False), dict(metadata=None),
                       dict(user='other'), dict(safety_identifier='other'), dict(personality='pragmatic'),
                       dict(prompt_cache_key=None), dict(prompt_cache_retention='24h'),
                       dict(prompt_cache_options=dict(ttl='12h', mode='implicit')),
                       dict(metadata={'key': '会话', 'run': '01'}), dict(metadata=[]),
                       dict(instructions='Changed'), dict(temperature=False),
                       dict(top_p=0.5), dict(max_output_tokens=31)):
            with self.subTest(fields=fields):
                reply = dict(resource, **fields)
                expected = ResponseStreamProtocolError if fields else ResponsePending
                for asynchronous in (False, True):
                    create = (AsyncMock if asynchronous else Mock)(return_value=reply)
                    client = Mock()
                    client.with_options.return_value.responses.create = create
                    with self.assertRaises(expected) as caught:
                        if asynchronous:
                            await recover_stored_response_async(client, request, **options)
                        else:
                            recover_stored_response(client, request, **options)
                    client.with_options.assert_called_once_with(max_retries=0)
                    create.assert_called_once()
                    self.assertEqual(caught.exception.response_id, None if fields else 'resp_pending')
        for patch in (dict(user=1), dict(safety_identifier=[]), dict(personality=None)):
            client = Mock()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'original Response field'):
                recover_stored_response(client, dict(request, **patch), **options)
            client.with_options.assert_not_called()

        for patch in (dict(prompt_cache_key=1), dict(prompt_cache_key='𐀀' * 513),
                      dict(prompt_cache_retention='30m'), dict(prompt_cache_options=None),
                      dict(prompt_cache_options=dict(prewarm=1))):
            client = Mock()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache'):
                recover_stored_response(client, dict(request, **patch), **options)
            client.with_options.assert_not_called()

    async def test_lookup_checks_inference_options_before_returning_a_pending_id(self):
        from unittest.mock import AsyncMock, Mock
        options = dict(key='k', capabilities=dict(responses=dict(creation_receipt=self.receipt)))
        request = dict(input='Q', background=True, truncation='auto', reasoning=dict(effort='high'))
        pending = dict(request, id='resp_pending', object='response', status='queued',
                       store=True, output=[], metadata={})
        for change in (dict(reasoning=dict(effort='low')), dict(truncation='disabled')):
            for asynchronous in (False, True):
                client = Mock()
                create = (AsyncMock if asynchronous else Mock)(return_value=dict(pending, **change))
                client.with_options.return_value.responses.create = create
                with self.assertRaises(ResponseStreamProtocolError):
                    if asynchronous:
                        await recover_stored_response_async(client, request, **options)
                    else:
                        recover_stored_response(client, request, **options)
                create.assert_called_once()
        for invalid in (dict(reasoning=[]), dict(reasoning=dict(mode=None)),
                        dict(reasoning=dict(summary='auto', generate_summary='concise')),
                        dict(reasoning=dict(effort='wrong')), dict(truncation=True)):
            with self.assertRaises(ResponseStreamProtocolError):
                recover_stored_response(None, dict(request, **invalid), **options)

    async def test_unavailable_or_invalid_lookup_never_contacts_sdk(self):
        receipt = self.receipt
        caps = dict(responses=dict(creation_receipt=receipt))
        cases = [({}, 'key', {}), ({}, 'key', dict(responses={}))]
        for field in receipt:
            edited = dict(receipt, **{field: None})
            cases.append(({}, 'key', dict(responses=dict(creation_receipt=edited))))
        cases.extend(({}, key, caps) for key in ('', 1, 'a,b', 'a b', 'k\n', 'x'*256, '键'))
        cases.extend((bad, 'key', caps) for bad in (
            None, [], dict(store=False), dict(store=1), dict(stream=0), dict(q4t_replay_only=False),
            dict(extra_headers={}), dict(extra_body={}), dict(extra_query={})))
        for request, key, capabilities in cases:
            with self.subTest(key=key, request=request, capabilities=capabilities):
                with self.assertRaises(ResponseStreamProtocolError):
                    recover_stored_response(None, request, capabilities=capabilities, key=key)
                with self.assertRaises(ResponseStreamProtocolError):
                    await recover_stored_response_async(None, request, capabilities=capabilities, key=key)


class StandaloneReaderTests(unittest.TestCase):
    def test_shared_string_checks_stay_identical(self):
        # Both readers also ship on their own. No import of a sibling client.
        from pathlib import Path
        tools = Path(__file__).resolve().parents[1]

        def shared(path):
            text = path.read_text()
            start = text.index('BEGIN shared receipt strings')
            return text[start:text.index('END shared receipt strings', start)]

        for chat, response in [('chat_client.py', 'stream_client.py'),
                               ('js/chat_client.mjs', 'stream_client.mjs')]:
            self.assertEqual(shared(tools/'examples'/chat), shared(tools/'serve_responses'/response))


class PromptBindingTests(unittest.TestCase):
    @staticmethod
    def frames():
        from pathlib import Path
        import json
        folder = Path(__file__).resolve().parents[2]/'docs/evidence/serve-prompts-business-20261110'
        return [json.loads(line[5:]) for line in (folder/'background-replay.wire').read_bytes().splitlines()
                if line.startswith(b'data:')]

    def test_replay_requires_prompt_call_events_and_the_same_progress_identity(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        body = dict(prompt=dict(id=reply['prompt']['id']), stream=True, store=True, background=True)
        for event in frames:
            if 'response' in event:
                event['response']['tool_choice'] = 'auto'
        client = Mock()
        get = client.with_options.return_value.responses.retrieve
        pos = ResponseStreamCursor(reply['id'])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=body, cursor=pos)

        def replay(events, seen=None):
            get.return_value = nullcontext(events)
            return replay_stored_response(client, body, cursor=pos, observed=seen)

        self.assertIs(replay(frames), reply)
        skipped = [dict(e, sequence_number=i) for i, e in enumerate(frames[:1] + frames[2:])]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'saved progress'):
            replay(skipped)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing tool event'):
            replay([*frames[:3], dict(frames[-1], sequence_number=3)])
        for patch in (dict(created_at=0), dict(model='other'), dict(previous_response_id='resp_other'),
                      dict(conversation=dict(id='conv_other'))):
            changed = deepcopy(frames)
            for event in changed:
                if 'response' in event:
                    event['response'].update(patch)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'response identity'):
                replay(changed, reply)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'response identity'):
                replay([changed[0], *frames[1:]])
        self.assertEqual((pos.sequence_number, pos.terminal), (2, False))
        pos = ResponseStreamCursor(reply['id'], 29)
        observed = read_response_terminal(frames[-1:], request=body, cursor=pos)
        fake = [dict(type='response.aux', sequence_number=i) for i in range(3, 30)]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing tool event'):
            replay([*frames[:3], *fake, frames[-1]], observed)
        self.assertIs(replay(frames, observed), reply)
        self.assertEqual((pos.sequence_number, pos.terminal), (30, True))

    def test_check_inference_settings_before_handing_out_a_tool(self):
        resource = self.frames()[-1]['response']
        request = dict(prompt=resource['prompt'], truncation='disabled',
                       reasoning=dict(effort='none', mode='standard', context='auto'))
        self.assertEqual(response_client_calls(resource, request=request), resource['output'])
        for change in (dict(effort=None), dict(mode='pro'), dict(context='auto')):
            bad = dict(resource, reasoning=dict(resource['reasoning'], **change))
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(bad, request=request)
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(dict(resource, truncation='auto'), request=request)

    def test_original_text_fields_before_tool_dispatch_or_stream_commit(self):
        frames = self.frames()
        reply = frames[-1]['response']
        body = {key: reply[key] for key in ('prompt', 'model', 'tools', 'tool_choice',
                                             'parallel_tool_calls', 'background')}
        body['stream'] = True
        fields = dict(user='', safety_identifier='𐀀' * 128, personality='pragmatic')
        request = dict(body, extra_body=fields)
        for event in frames:
            if 'response' in event:
                event['response'].update(fields)
        self.assertEqual(response_client_calls(reply, request=request), reply['output'])
        self.assertIs(read_response_terminal(frames, request=request), reply)
        for key in fields:
            unexpected = dict(body, **{k: v for k, v in fields.items() if k != key})
            with self.subTest(key=key), self.assertRaisesRegex(ResponseStreamProtocolError, key):
                response_client_calls(reply, request=unexpected)
            for value in (None, 'private-conflict', 'friendly', 1):
                with self.assertRaisesRegex(ResponseStreamProtocolError, key) as caught:
                    response_client_calls(dict(reply, **{key: value}), request=request)
                self.assertNotIn('private-conflict', str(caught.exception))
            for index, position in ((0, None), (1, 0), (2, 1), (-1, 2)):
                changed = deepcopy(frames)
                del changed[index]['response'][key]
                cursor = ResponseStreamCursor()
                with self.subTest(key=key, index=index), self.assertRaisesRegex(ResponseStreamProtocolError, key):
                    read_response_terminal(changed, request=request, cursor=cursor)
                self.assertEqual(cursor.sequence_number, position)
                self.assertFalse(cursor.terminal)
                if index == 0:
                    self.assertIsNone(cursor.response_id)

    def test_original_text_fields_preserve_omission_projection_and_accepted_old_work(self):
        resource = self.frames()[-1]['response']
        body = dict(prompt=resource['prompt'])
        for key in ('user', 'safety_identifier'):
            empty = dict(body, **{key: None})
            self.assertIs(read_response_resource(resource, request=empty), resource)
            for value in ('', '𐀀' * 4096):
                old = dict(resource, **{key: value})
                self.assertIs(read_response_resource(old, request=dict(body, **{key: value})), old)
                self.assertIs(read_response_resource(old, request=body), old)
                with self.assertRaisesRegex(ResponseStreamProtocolError, key):
                    response_client_calls(old, request=empty)
            for invalid in ('𐀀' * 4097, '\ud800', 1, False):
                with self.assertRaisesRegex(ResponseStreamProtocolError, key):
                    response_client_calls(resource, request=dict(body, **{key: invalid}))
        for invalid in (None, '', 'other', True):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'personality'):
                read_response_resource(resource, request=dict(body, personality=invalid))
        del resource['created_at']
        for key, value in [('user', 'x'), ('safety_identifier', 'x'), ('personality', 'friendly')]:
            request = dict(body, **{key: value})
            raw = dict(resource, model_extra={key: 'other'})
            with self.assertRaisesRegex(ResponseStreamProtocolError, key):
                read_response_resource(raw, request=request)
            matching = dict(raw, **{key: value})
            self.assertIs(read_response_resource(matching, request=request), matching)
            sdk = SimpleNamespace(**raw, model_fields_set=set(resource))
            with self.assertRaisesRegex(ResponseStreamProtocolError, key):
                read_response_resource(sdk, request=request)
            sdk.model_extra = {key: value}
            self.assertIs(read_response_resource(sdk, request=request), sdk)

    def test_text_conflict_before_binding_a_terminal_only_notification(self):
        frame = dict(type='response.completed', sequence_number=0,
                     response=dict(id='resp_bad', status='completed', user='other'))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'user'):
            read_response_terminal([frame], request=dict(user='local'), cursor=cursor)
        self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal), (None, None, False))

    def test_operation_settings_on_direct_tools(self):
        resource = self.frames()[-1]['response']
        request = dict(prompt=resource['prompt'], background=None, store=None, metadata=None)
        resource['background'] = False
        self.assertEqual(response_client_calls(resource, request=request), resource['output'])
        for key, value in [('background', True), ('store', False), ('store', 1),
                           ('metadata', None), ('metadata', {'job': 'elsewhere'})]:
            bad = {**resource, key: value}
            with self.subTest(key=key, value=value), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(bad, request=request)
            del bad[key]
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(bad, request=request)
            del bad['created_at']
            self.assertEqual(response_client_calls(bad, request=request), resource['output'])
        for patch in (dict(store=1), dict(background=0), dict(metadata=[]), dict(metadata=dict(job=1)),
                      dict(metadata={'a'*65: ''}), dict(metadata={'': 'a'*513}),
                      dict(metadata={str(n): '' for n in range(17)})):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(resource, **patch), request=dict(request, **patch))
        tags = {'job': 'one', '调'*64: '😀'*512}
        resource['metadata'] = dict(reversed(tags.items()))
        self.assertEqual(response_client_calls(resource, request=dict(request, metadata=tags)),
                         resource['output'])
        self.assertEqual(response_client_calls(resource, request=dict(prompt=request['prompt'])),
                         resource['output'])

    def test_operation_checks_sdk_extras_only_on_sdk_objects(self):
        resource = self.frames()[-1]['response']
        request = dict(prompt=resource['prompt'], store=True)
        del resource['created_at'], resource['store']
        for value in (False, None, 1):
            raw = dict(resource, model_extra={'store': value})
            self.assertEqual(response_client_calls(raw, request=request), resource['output'])
            sdk = SimpleNamespace(**raw, model_fields_set=set(resource), store=value)
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(sdk, request=request)
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(raw, store=value, model_extra={'store': True}), request=request)

    def test_terminal_only_operation_conflict_leaves_new_cursor_unbound(self):
        request = dict(metadata={'job': 'one'}, store=True, background=False)
        frame = dict(type='response.completed', sequence_number=0,
                     response=dict(request, id='resp_right', status='completed'))
        cursor = ResponseStreamCursor()
        for change in (dict(metadata={}), dict(store=False), dict(background=True)):
            def source():
                yield dict(frame, response=dict(frame['response'], id='resp_wrong', **change))
                self.fail('Advanced beyond a conflicting terminal')

            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(source(), request=request, cursor=cursor)
            self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal), (None, None, False))
        self.assertIs(read_response_terminal([frame], request=request, cursor=cursor), frame['response'])
        self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal), ('resp_right', 0, True))

    def test_terminal_mcp_policy_precedes_cursor_binding_even_on_disconnect(self):
        tool = dict(type='mcp', server_label='docs', tunnel_id='one')
        request = dict(tools=[tool])
        frame = dict(type='response.completed', sequence_number=0,
                     response=dict(id='resp_right', object='response', status='completed', output=[], tools=[tool]))
        cursor = ResponseStreamCursor()
        for patch in (dict(require_approval='never'), dict(tunnel_id='other')):
            def conflict():
                yield dict(frame, response=dict(frame['response'], id='resp_wrong', tools=[dict(tool, **patch)]))
                self.fail('Advanced past a conflicting MCP declaration')

            with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
                read_response_terminal(conflict(), request=request, cursor=cursor)
            self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal), (None, None, False))

        def interrupted():
            yield frame
            raise ConnectionError('offline')

        with self.assertRaises(ConnectionError):
            read_response_terminal(interrupted(), request=request, cursor=cursor)
        self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal), ('resp_right', None, False))
        self.assertIs(read_response_terminal([frame], request=request, cursor=cursor), frame['response'])
        self.assertTrue(cursor.terminal)

    def test_operation_tags_are_frozen_before_consuming_progress(self):
        frames = self.frames()
        cursor = ResponseStreamCursor()
        request = dict(prompt=frames[0]['response']['prompt'], metadata={'job': 'one'})

        def source():
            request['metadata']['job'] = 'two'
            frames[0]['response']['metadata'] = {'job': 'one'}
            yield frames[0]
            frames[1]['response']['metadata'] = {'job': 'two'}
            yield frames[1]
            self.fail('Advanced beyond a different operation')

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'metadata'):
            read_response_terminal(source(), request=request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        self.assertFalse(cursor.terminal)

    def test_explicit_generation_settings_on_direct_tools(self):
        resource = self.frames()[-1]['response']
        settings = dict(max_output_tokens=32, temperature=0, top_p=1, instructions='查表')
        resource.update(settings)
        request = dict(prompt=resource['prompt'], **settings)
        self.assertEqual(response_client_calls(resource, request=request), resource['output'])
        for key, value in [('temperature', False), ('top_p', 0.5), ('instructions', None),
                           ('max_output_tokens', 31)]:
            with self.subTest(key=key), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls({**resource, key: value}, request=request)
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls({k: v for k, v in resource.items() if k != key}, request=request)
            response_client_calls(resource, request={**request, key: None})
        for key, value in [('temperature', True), ('temperature', float('nan')), ('top_p', -1),
                           ('max_output_tokens', 1.5), ('max_output_tokens', 2**31), ('instructions', 1)]:
            with self.subTest(key=key, value=value), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls({**resource, key: value}, request={**request, key: value})

    def test_native_prompt_overrides_and_effective_generation_defaults(self):
        saved = self.frames()[-1]['response']
        body = dict(model=saved['model'], prompt=saved['prompt'], background=True)
        changed = dict(saved, top_p=0.5, truncation='auto',
                       text=dict(format=dict(type='text'), verbosity='low'),
                       reasoning=dict(saved['reasoning'], mode='pro', context='current_turn'))
        for tier in (None, 'auto', 'default', 'scale', 'fast', 'priority', 'ultrafast', 'flex'):
            request = dict(body, service_tier=tier)
            self.assertEqual(response_client_calls(changed, request=request), changed['output'])
        for override in (dict(temperature=None), dict(top_p=None), dict(truncation=None),
                         dict(text={}), dict(text=dict(verbosity=None)), dict(reasoning=None),
                         dict(reasoning=dict(effort='none'))):
            with self.subTest(override=override), self.assertRaisesRegex(ResponseStreamProtocolError, 'native default'):
                response_client_calls(changed, request=dict(body, **override))
        # A whole caller-supplied object replaces the prompt's nested options.
        request = dict(body, top_p=.5, truncation='auto', reasoning=dict(effort='none', mode='pro',
                       context='current_turn'), text=dict(verbosity='low'))
        self.assertEqual(response_client_calls(changed, request=request), changed['output'])
        for key in ('service_tier', 'text', 'reasoning'):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls({k:v for k,v in saved.items() if k!=key},
                                      request=dict(body, text={}, reasoning=dict(effort='none')))

    def test_generation_default_errors_precede_progress_and_lookup(self):
        from unittest.mock import Mock
        frames = self.frames()
        first = frames[0]['response']
        body = dict(model=first['model'], prompt=first['prompt'], background=True,
                    stream=True, top_p=None)
        frames[1]['response']['top_p'] = True
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'top_p'):
            read_response_terminal(frames, cursor=cursor, request=body)
        self.assertEqual(cursor.sequence_number, 0)
        sdk = Mock()
        for patch in (dict(service_tier='other'), dict(text=None), dict(text=dict(format=None)),
                      dict(reasoning=dict(mode=None))):
            with self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(sdk, dict(body, **patch), response_id=first['id'])
        sdk.with_options.assert_not_called()

    def test_native_defaults_reject_first_terminal_before_binding_id(self):
        last = self.frames()[-1]
        saved = last['response']
        saved['top_p'] = .5
        body = dict(model=saved['model'], prompt=saved['prompt'], background=True,
                    stream=True, top_p=None)
        cursor = ResponseStreamCursor()

        def cut():
            yield dict(last, sequence_number=0)
            raise AssertionError('advanced past the invalid terminal')

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'top_p'):
            read_response_terminal(cut(), request=body, cursor=cursor)
        self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal), (None, None, False))

    @staticmethod
    def replay_settings(**options):
        # Preserve the generation options of prompt_acceptance.definitions()['tool'].
        return dict(temperature=0, reasoning=dict(effort='none'), max_output_tokens=192, **options)

    def test_registered_search_split_targets(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto', tools=[])
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='tool_search_call', id='find', execution='client', status='completed',
                    call_id='query', arguments=dict(query='project'))
        found = dict(type='tool_search_output', call_id='query', tools=reply['tools'])
        result = dict(found, id='answer', execution='client', status='completed')
        ref = dict(type='item_reference', id='find')
        output_ref = dict(id='answer')
        server = dict(call, execution='server', call_id=None)
        options = self.replay_settings(tools=[])
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=options))
        another = dict(call, id='second', call_id='other')
        for prefix, tail, originals in (
                ([ref], [found], [call]),
                ([ref], [dict(found, status=None)], [call]),
                ([ref], [output_ref], [call, result]),
                ([ref], [dict(found, execution='server', call_id=None)], [server]),
                ([ref], [dict(type='tool_search_output', execution='server', tools=reply['tools'])], [server]),
                ([ref, dict(id='second')], [dict(found, call_id='other', tools=[]), found], [call, another]),
                ([ref], [dict(found, status='in_progress', tools=[]), found], [call])):
            options['input'], request['input'] = prefix, tail
            params = dict(request=request, prompt_version=version, tool_history=dict(referenced_items=originals))
            before = deepcopy(params)
            self.assertEqual(response_client_calls(saved, **params), reply['output'])
            self.assertEqual(params, before)
        client = Mock()
        collision = dict(type='function_call', name='old', call_id='query', arguments='{}')
        for prefix, tail, originals in (
                ([call], [found], []), ([ref, found], [], [call]), ([call], [output_ref], [result]),
                ([ref], [], [call]), ([ref], [found], []), ([ref], [found, found], [call]),
                ([ref], [found], [dict(call, status='incomplete')]),
                ([ref], [found], [server]), ([ref], [dict(found, execution=None)], [call]),
                ([ref], [dict(found, status='in_progress')], [call]),
                ([ref], [dict(found, call_id='other')], [call]),
                ([ref], [dict(found, id='find')], [call]), ([ref], [found, collision], [call]),
                ([ref], [dict(role='developer', content='more'), found], [call]),
                ([ref], [output_ref], [call, {k:v for k,v in result.items() if k != 'execution'}]),
                ([], [call, dict(found, status='done')], [])):
            options['input'], request['input'] = prefix, tail
            for lookup in (retrieve_stored_response, cancel_background_response):
                with self.subTest(prefix=prefix, tail=tail), self.assertRaises(ResponseStreamProtocolError):
                    lookup(client, request, response_id=reply['id'], prompt_version=version,
                           tool_history=dict(referenced_items=originals), beta=True)
        self.assertEqual(client.mock_calls, [])
        options['input'] = [ref]
        for tail in ([dict(found, status='incomplete')], [dict(found, status='in_progress'), dict(found, tools=[])]):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, request=dict(request, input=tail), prompt_version=version,
                                      tool_history=dict(referenced_items=[call]))

    def test_registered_search_inherited_activation_order(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto', tools=[], previous_response_id='resp_old')
        request = dict(prompt=dict(id=reply['prompt']['id']), previous_response_id='resp_old', input=[],
                       background=True, stream=True)
        call = dict(type='tool_search_call', id='find', execution='client', status='completed',
                    call_id='query', arguments=dict(query='project'))
        found = dict(type='tool_search_output', id='result', execution='client', status='completed',
                     call_id='query', tools=reply['tools'])
        history = dict(inherited=dict(previous_response_id='resp_old', items=[call]), referenced_items=[found])
        settings = self.replay_settings(tools=[], input=[dict(id='result')])
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        params = dict(request=request, prompt_version=version, tool_history=history)
        self.assertEqual(response_client_calls(saved, **params), reply['output'])
        replacement = dict(type='additional_tools', role='developer',
                           tools=[dict(type='custom', name=reply['tools'][0]['name'])])
        request['input'] = [replacement]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **params)
        request['input'] = [replacement, dict(replacement, tools=reply['tools'])]
        self.assertEqual(response_client_calls(saved, **params), reply['output'])
        request['input'] = []
        for prior in ([], [dict(call, call_id='other')], [dict(call, execution=None)], [call, call]):
            history['inherited']['items'] = prior
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **params)

    def test_registered_web_search_live_overrides_before_lookup(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        web = dict(type='web_search', filters=dict(allowed_domains=['docs.project.invalid']))
        settings = self.replay_settings(tools=reply['tools'], input=[dict(role='user', content='query')])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        sdk = Mock()
        for patch in (dict(tools=[dict(web, filters=dict(allowed_domains=['bad/path']))]),
                      dict(tools=[dict(type='file_search', vector_store_ids=['vs_a','vs_a'])]),
                      dict(tools=reply['tools'], tool_choice=dict(type='web_search')),
                      dict(tool_choice=dict(type='web_search_preview')),
                      dict(tool_choice=dict(type='web_search', name='docs'))):
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(sdk, dict(request, **patch), response_id=reply['id'], prompt_version=version)
        self.assertEqual(sdk.mock_calls, [])

    def test_registered_web_search_mixed_number_bytes(self):
        import json
        from decimal import Decimal
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=reply['tools'], tool_choice='auto')
        settings = self.replay_settings(tools=[dict(type='web_search')])
        definition = dict(variables={}, request=settings)
        version = dict(saved['prompt'], object='prompt.version', definition=definition)
        args = dict(request=request, prompt_version=version)
        base = dict(type='file_search', vector_store_ids=['vs_docs'])
        # Each member of an in-list, and the list itself, cost 64 plus the key.
        values = [0.75, 'x' * (65536 - 3 * 65 - 4)]
        mixed = dict(base, filters=dict(type='in', key='x', value=values))
        settings['tools'].append(mixed)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        values[1] += 'a'
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        settings['tools'].pop()
        settings['input'] = [dict(id='extra')]
        row = dict(type='additional_tools', id='extra', role='developer', tools=[mixed])
        history = dict(referenced_items=[row])
        for number in (0.75, Decimal('0.75'), Decimal('0.75000000000000001')):
            values[:] = [number, 'x' * (65536 - 3 * 65 - len(str(number)))]
            self.assertEqual(response_client_calls(saved, tool_history=history, **args), reply['output'])
            values[1] += 'a'
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, tool_history=history, **args)
        del settings['input']
        settings['tools'].append(dict(base, ranking_options=dict(score_threshold=0.75)))
        settings['input'] = ''
        size = len(json.dumps(definition, separators=(',', ':')).encode())
        settings['input'] = 'x' * (256 * 1024 - size)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        settings['input'] += 'a'
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)

    def test_registered_web_search_complete_history(self):
        base = dict(type='web_search')
        call = dict(id='ws', type='web_search_call', status='completed', action=dict(type='search', query='x', queries=['x']))
        for selector in ({'conversation':'conv_docs'}, {'previous_response_id':'previous'}):
            ref = dict(id='p', version='1')
            request = dict(selector, input='lookup', prompt=ref, tools=[], tool_choice='auto')
            reply = dict(selector, id='r', object='response', status='completed', tools=[], output=[call],
                         prompt=ref, tool_choice='auto')
            if 'conversation' in selector:
                reply['conversation'] = dict(id='conv_docs')
            version = dict(ref, object='prompt.version', definition=dict(variables={}, request=dict(tools=[base])))
            args = dict(request=request, prompt_version=version)
            self.assertIs(read_response_resource(reply, **args), reply)
            items = []
            args['tool_history'] = dict(inherited=dict(selector, items=items))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Undeclared web search'):
                read_response_resource(reply, **args)
            items.append(dict(type='additional_tools', id='prior', role='developer', tools=[base]))
            self.assertIs(read_response_resource(reply, **args), reply)

    def test_registered_web_search_selection_boundaries(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=reply['tools'], tool_choice='auto')
        web = dict(type='web_search')
        alias = dict(type='web_search_2025_08_26')
        preview = dict(type='web_search_preview')
        file = dict(type='file_search')
        docs = dict(file, vector_store_ids=['vs_docs'])
        choice = dict(type='allowed_tools', mode='auto', tools=[alias, file])
        settings = self.replay_settings(tools=[web]*63+[alias]+[docs]*64, tool_choice=choice)
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        settings['tools'][-1] = preview
        choice['tools'].append(preview)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        choice['tools'].append(web)
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        settings.update(tools=[web], tool_choice=alias)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        for tool in (preview, dict(web, filters=dict(allowed_domains=['bad/path'])),
                     dict(web, user_location=dict(country='cn')), dict(web, image_settings=dict(max_results=1)),
                     dict(web, return_token_budget='none'), dict(web, search_content_types=['text','text']),
                     dict(type='namespace', name='books', description='docs', tools=[web])):
            settings['tools'] = [tool]
            with self.subTest(tool=tool), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)

    def test_registered_interpreter_complete_history(self):
        base = dict(type='code_interpreter', container='cntr_docs')
        call = dict(id='ci', type='code_interpreter_call', status='completed', code='print(1)',
                    container_id='cntr_docs', outputs=None)
        for selector in ({'conversation':'conv_docs'}, {'previous_response_id':'previous'}):
            ref = dict(id='p', version='1')
            request = dict(selector, input='lookup', prompt=ref, tools=[], tool_choice='auto')
            reply = dict(selector, id='r', object='response', status='completed', tools=[], output=[call],
                         prompt=ref, tool_choice='auto')
            if 'conversation' in selector:
                reply['conversation'] = dict(id='conv_docs')
            version = dict(ref, object='prompt.version', definition=dict(variables={}, request=dict(tools=[base])))
            args = dict(request=request, prompt_version=version)
            self.assertIs(read_response_resource(reply, **args), reply)
            items = []
            args['tool_history'] = dict(inherited=dict(selector, items=items))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
            items.append(dict(type='additional_tools', id='prior', role='developer', tools=[base]))
            self.assertIs(read_response_resource(reply, **args), reply)

    def test_registered_schema_result_binding(self):
        ref = dict(id='p', version='1')
        schema = dict(type='object', properties={'id':False, 'name':True},
                      additionalProperties=dict(type='integer'))
        fn = dict(type='function', name='title', strict=False, parameters={}, output_schema=schema)
        settings = dict(tools=[fn])
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=dict(input='go', prompt=ref), response_id='r', prompt_version=version)
        call = dict(type='function_call', id='f', call_id='one', name='title', arguments='{}')
        reply = dict(id='r', object='response', status='completed', prompt=ref,
                     tools=[fn], tool_choice='auto', output=[call])
        before = deepcopy(version)
        good = ' {"name":"docs","revision":42} '
        self.assertEqual(response_tool_outputs(reply, dict(one=good), **args)[0]['output'], good)
        for bad in ('{"id":1}', '{"revision":"bad"}'):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Tool result'):
                response_tool_outputs(reply, dict(one=bad), **args)
        self.assertEqual(version, before)

    def test_registered_schema_dialects(self):
        ref = dict(id='p', version='1')
        settings = {}
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request=settings))
        req = dict(input='go', prompt=ref, tools=[], tool_choice='auto')
        reply = dict(id='resp_docs', object='response', status='completed', prompt=ref,
                     tools=[], tool_choice='auto', output=[])
        args = dict(request=req, prompt_version=version)
        fn = dict(type='function', name='title')
        obj = dict(type='object', additionalProperties=False)
        number = dict(type='number', minimum=-1)
        open_map = dict(type='object', additionalProperties=number)
        for schema in ({}, open_map, dict(anyOf=[False,True]), dict(enum=[1,True,'1']),
                       {'$ref':'#/properties/a~1b','properties':{'a/b':False}},
                       {'$defs':{'unused':{}},'items':{'$ref':'#'}}, dict(type='array')):
            settings.update(tools=[dict(fn, output_schema=schema)])
            self.assertIs(read_response_resource(reply, **args), reply)
            settings.update(tools=[dict(fn, strict=True, parameters=schema)])
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
        for schema in (dict(type=['integer','integer']), dict(multipleOf=0), dict(enum=[1,1.0]),
                       dict(type='array', minLength=1), dict(unknown=True), dict(required=['id','id']),
                       {'$ref':'#/additionalProperties','additionalProperties':True},
                       {'$defs':{'unused':dict(type='unknown')}}, dict(anyOf=[])):
            settings.update(tools=[dict(fn, output_schema=schema)])
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
            with self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(None, response_id=reply['id'], **args)
        settings.update(tools=[dict(fn, strict=True, parameters=dict(obj, properties={'n':number}, required=['n']))])
        self.assertIs(read_response_resource(reply, **args), reply)

        # Collect precedes Definition, and bounds precede the array items check.
        over = 2**31
        limit = dict(type='array', maxItems=over-1)
        long = dict(type='array', maxItems=over)
        child = dict(type='string', maxLength=over)
        for schema, passed in (
                (dict(type='object', properties={'x':limit}), True),
                (dict(type='object', properties={'x':long}), False),
                (dict(type='object', properties={'x':child}, **{'$defs':{'dead':{'anyOf':[]}}}), True),
                (dict(type='object', properties={'x':dict(type='array', extra=True, maxItems=over)}), True),
                (dict(type='object', properties={'x':dict(long, extra=True)}), False)):
            for option in ({}, dict(strict=None)):
                settings['tools'] = [dict(fn, parameters=schema, **option)]
                if passed:
                    self.assertIs(read_response_resource(reply, **args), reply)
                else:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
                        read_response_resource(reply, **args)

        # The graph visits properties and $defs before anyOf, then items.
        # Root + child + 19,998 empty subschemas exactly fill the graph.
        full = dict(anyOf=[{} for _ in range(19998)])
        large = dict(anyOf=full['anyOf']+[{}])
        root = dict(type='object', anyOf=[])
        for schema, passed in (
                (dict(root, properties={'x':full}), True),
                (dict(root, properties={'x':large}), False),
                (dict(root, **{'$defs':{'x':large}}), False),
                (dict(root, items=large), True),
                (dict(root, properties={'x':large}, items=dict(type='object', additionalProperties=True)), True)):
            settings['tools'] = [dict(fn, parameters=schema)]
            if passed:
                self.assertIs(read_response_resource(reply, **args), reply)
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
                    read_response_resource(reply, **args)

    def test_registered_schema_discovery(self):
        ref = dict(id='p', version='1')
        settings = {}
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request=settings))
        request = dict(input='go', prompt=ref, tools=[], tool_choice='auto')
        reply = dict(id='r', object='response', status='completed', prompt=ref,
                     tools=[], tool_choice='auto', output=[])
        args = dict(request=request, prompt_version=version)
        fn = dict(type='function', name='title', parameters={'$ref':'#/missing'})
        fresh = dict(fn, parameters=None, strict=None)
        for tool in (fn, dict(fn, strict=False)):
            settings.update(tools=[tool])
            self.assertIs(read_response_resource(reply, **args), reply)
            settings['input'] = [dict(type='additional_tools', id='a', role='developer', tools=[fresh])]
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
            settings.pop('input')
            settings['tools'].append(dict(type='custom', name='other', defer_loading=True))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
        settings.clear()
        request['tools'] = reply['tools'] = [dict(fn, parameters=dict(type='object', properties=[]))]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)

        request['tools'] = reply['tools'] = []
        for field in ('parameters', 'output_schema'):
            for flag in (True, False):
                settings['tools'] = [dict(type='function', name='title', **{field:flag})]
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(reply, **args)
        for count in (63, 64):
            definitions = {str(i):{'$ref':'#/$defs/'+str(i+1)} for i in range(count-1)}
            definitions[str(count-1)] = dict(type='object')
            settings['tools'] = [dict(fn, parameters={'$ref':'#/$defs/0','$defs':definitions})]
            if count == 63:
                self.assertIs(read_response_resource(reply, **args), reply)
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
                    read_response_resource(reply, **args)
        del request['tools']
        call = dict(type='tool_search_call', id='q', call_id='look', status='completed',
                    execution='client', arguments={'query':'docs'})
        for flag in (True, False):
            settings['tools'] = reply['tools'] = [dict(type='tool_search', execution='client', parameters=flag)]
            reply['output'] = []
            self.assertIs(read_response_resource(reply, **args), reply)
            reply['output'] = [call]
            if flag:
                self.assertIs(read_response_resource(reply, **args), reply)
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Search arguments'):
                    read_response_resource(reply, **args)

    def test_registered_client_names(self):
        ref = dict(id='p', version='1')
        request = dict(input='go', prompt=ref, tools=[], tool_choice='auto')
        reply = dict(id='r', object='response', status='completed', prompt=ref,
                     tools=[], tool_choice='auto', output=[])
        settings = {}
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        for kind in ('function', 'custom'):
            pick = dict(type=kind, name='界'*85+'X')
            tool = dict(pick)
            if kind == 'custom':
                tool.update(description=None, format=None)
            settings.update(tools=[tool])
            settings.pop('tool_choice', None)
            self.assertIs(read_response_resource(reply, **args), reply)
            settings['tool_choice'] = pick
            self.assertIs(read_response_resource(reply, **args), reply)
            self.assertEqual(settings['tools'][0], dict(pick) if kind == 'function' else
                             dict(pick, description=None, format=None))
            for bad in (None, False, {}, [], 'bad', dict(type='unknown'), dict(type='tool_search'),
                        dict(type='allowed_tools', mode='auto', tools=[pick, None]),
                        dict(pick, name=pick['name']+'X'), dict(pick, name='q4t_ns_missing'),
                        dict(pick, namespace='docs')):
                settings['tool_choice'] = bad
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(reply, **args)

    def test_registered_client_live_selection(self):
        ref = dict(id='p', version='1')
        pick = dict(type='function', name='title')
        named = dict(pick, name='docs.title')
        space = dict(type='namespace', name='docs', description='Records', tools=[pick])
        settings = dict(tools=[space], tool_choice=pick)
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request=settings))
        choice = dict(type='allowed_tools', mode='auto', tools=[named])
        request = dict(input='go', prompt=ref, tool_choice=choice)
        reply = dict(id='r', object='response', status='completed', prompt=ref,
                     tools=[space], tool_choice=choice, output=[])
        args = dict(request=request, prompt_version=version)
        self.assertIs(read_response_resource(reply, **args), reply)
        for choices in ([pick, named], [dict(named, type='custom')], [dict(pick, name='missing')]):
            choice['tools'] = choices
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
        choice['tools'] = [pick]
        request['tools'] = reply['tools'] = [space, dict(space, name='other')]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        request['tools'].append(dict(pick, allowed_callers=['programmatic']))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        request['tools'][-1] = pick
        self.assertIs(read_response_resource(reply, **args), reply)

        class NoNetwork:
            @staticmethod
            def with_options(**kwargs):
                raise RuntimeError('SDK lookup')
        reply['id'] = 'resp_docs'
        for bad in (dict(type='unknown'), dict(choice, tools=[]), dict(choice, tools=[pick, None]),
                    dict(choice, mode='bad'), None):
            request['tool_choice'] = reply['tool_choice'] = bad
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
            with self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(NoNetwork(), response_id=reply['id'], **args)
        request['tool_choice'] = reply['tool_choice'] = choice
        request['tools'] = reply['tools'] = []
        msg = dict(type='message', id='a', role='user', content='go')
        add = dict(type='additional_tools', id='a', role='developer',
                   tools=[dict(pick, parameters=None, strict=None)])
        for item in (dict(type='item_reference', id='a'),
                     dict(type='compaction', id='s', encrypted_content='q4tc1:s:q4t1:opaque'),
                     dict(type='reasoning', id='z', summary=[], encrypted_content='q4t1:opaque')):
            request['input'] = [item]
            for original in (None, msg, add):
                if original is None:
                    history = None
                elif 'encrypted_content' in item:
                    history = dict(sealed_prefix=dict(encrypted_content=item['encrypted_content'], items=[original]))
                else:
                    history = dict(referenced_items=[original])
                args['tool_history'] = history
                if original is msg:
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(reply, **args)
                    with self.assertRaises(ResponseStreamProtocolError):
                        retrieve_stored_response(NoNetwork(), response_id=reply['id'], **args)
                else:
                    self.assertIs(read_response_resource(reply, **args), reply)
                    with self.assertRaisesRegex(RuntimeError, '^SDK lookup$'):
                        retrieve_stored_response(NoNetwork(), response_id=reply['id'], **args)

    def test_registered_client_activation(self):
        ref = dict(id='p', version='1')
        pick = dict(type='custom', name='title')
        space = dict(type='namespace', name='docs', description='Records', tools=[pick])
        tools = [dict(space, tools=[dict(pick, defer_loading=True)]), dict(type='tool_search', execution='client')]
        settings = dict(tools=tools)
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request=settings))
        choice = dict(type='allowed_tools', mode='auto', tools=[pick])
        request = dict(input='go', prompt=ref, tool_choice=choice)
        reply = dict(id='r', object='response', status='completed', prompt=ref,
                     tools=tools, tool_choice=choice, output=[])
        args = dict(request=request, prompt_version=version)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        request['previous_response_id'] = reply['previous_response_id'] = 'prior'
        self.assertIs(read_response_resource(reply, **args), reply)
        items = []
        args['tool_history'] = dict(inherited=dict(previous_response_id='prior', items=items))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        items.append(dict(type='additional_tools', role='developer', id='add', tools=[space]))
        self.assertIs(read_response_resource(reply, **args), reply)
        items.append(dict(type='additional_tools', role='developer', id='change',
                          tools=[dict(space, tools=[dict(pick, type='function')])]))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)

    def test_registered_action_slots(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=reply['tools'], tool_choice='auto')
        settings = self.replay_settings()
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        skill = dict(name='doc', description='title', path='docs')
        local = dict(type='local', skills=[skill]*200)
        patch = dict(type='apply_patch')
        program = dict(type='programmatic_tool_calling')
        shell = dict(type='shell')
        screen = dict(type='computer')
        preview = dict(type='computer_use_preview', display_width=1, display_height=2**53-1, environment='linux')
        for tool in (patch, program, shell, screen, preview, dict(type='local_shell'),
                     dict(shell, environment=None), dict(shell, environment=local),
                     dict(shell, environment=dict(type='container_reference', container_id='cntr_docs')),
                     dict(shell, environment=dict(type='container_auto', memory_limit=None)),
                     dict(patch, allowed_callers=['direct','programmatic'])):
            settings.update(tools=[tool], tool_choice=dict(type=tool['type']))
            self.assertEqual(response_client_calls(saved, **args), reply['output'])
        settings['tool_choice'] = 'auto'
        for group in ([program, program], [screen, preview], [dict(screen, environment='mac')],
                      [dict(program, enabled=True)], [dict(type='local_shell', allowed_callers=None)],
                      [dict(shell, environment=dict(type='local', skills=None))],
                      [dict(shell, environment=dict(local, skills=local['skills']+[skill]))],
                      [dict(shell, environment=dict(type='container_reference', container_id='bad'))],
                      [dict(patch, allowed_callers=['direct','direct'])], [dict(preview, display_height=2**53)],
                      [dict(type='namespace', name='books', description='docs', tools=[program])]):
            settings['tools'] = group
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        # A live override cannot make conflicting template declarations valid.
        settings.update(tools=[screen], input=[dict(type='additional_tools',role='developer',tools=[preview])])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)

    def test_registered_action_private_shell(self):
        prompt = dict(id='p', version='1')
        policy = dict(type='allowlist', allowed_domains=['docs.invalid'])
        shell = dict(type='shell', environment=dict(type='container_auto', network_policy=policy))
        version = dict(prompt, object='prompt.version', definition=dict(variables={}, request=dict(tools=[shell])))
        private = deepcopy(shell)
        private['environment']['network_policy']['domain_secrets'] = [
            dict(domain='docs.invalid', name='example', value='synthetic')]
        request = dict(prompt=prompt, input='go', tools=[private], tool_choice='auto')
        reply = dict(id='r', object='response', status='completed', prompt=prompt,
                     tools=[shell], tool_choice='auto', output=[])
        args = dict(request=request, prompt_version=version)
        original = deepcopy(request)
        self.assertIs(read_response_resource(reply, **args), reply)
        self.assertEqual(request, original)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(reply, tools=[private]), **args)
        version['definition']['request']['tools'] = [private]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)

    def test_registered_action_container_lifetime(self):
        prompt = dict(id='p', version='1')
        shell = dict(type='shell', allowed_callers=['direct','programmatic'])
        tools = [shell, dict(type='programmatic_tool_calling')]
        direct = dict(type='shell_call', id='sh_a', call_id='a', status='completed',
                      action=dict(commands=['read_title']),
                      environment=dict(type='container_reference', container_id='cntr_a'))
        out = dict(type='shell_call_output', id='so_a', call_id='a', status='completed',
                   output=[dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])
        run = dict(type='program', id='p', call_id='run', code='run()', fingerprint='seal')
        caller = dict(type='program', caller_id='run')
        # ProgramShellEnvironment uses the program item ID, not its call ID.
        workspace = 'cntr_c067d923ad4093fc1010bc3d6d9ace3b'
        child = dict(direct, id='sh_b', call_id='b', caller=caller,
                     environment=dict(direct['environment'], container_id=workspace))
        child_out = dict(out, id='so_b', call_id='b', caller=caller)
        version = dict(prompt, object='prompt.version', definition=dict(variables={}, request=dict(tools=tools)))
        request = dict(prompt=prompt, input='go', tool_choice='auto', max_tool_calls=4)
        reply = dict(id='r', object='response', status='cancelled', prompt=prompt, tools=tools,
                     tool_choice='auto', max_tool_calls=4, output=[direct, out, run, child, child_out])
        args = dict(request=request, prompt_version=version)
        self.assertIs(read_response_resource(reply, **args), reply)
        for wrong in ('cntr_b', 'cntr_a', 'cntr_771d551334fdaa6c28c899c7591f4a4d'):
            child['environment']['container_id'] = wrong
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **args)
        child['environment']['container_id'] = workspace
        run['id'] = 'q'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        run['id'] = 'p'
        direct['environment']['container_id'] = workspace
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        direct['environment']['container_id'] = 'cntr_a'
        shell['environment'] = dict(direct['environment'])
        child['environment']['container_id'] = 'cntr_a'
        self.assertIs(read_response_resource(reply, **args), reply)
        del shell['environment']
        child['environment']['container_id'] = workspace
        shell['allowed_callers'] = ['direct']
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        reply.update(status='completed', output=[direct, out])
        self.assertIs(read_response_resource(reply, **args), reply)
        shell['environment'] = dict(type='container_reference', container_id='cntr_b')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)

    def test_registered_action_complete_history(self):
        prompt = dict(id='p', version='1')
        tool = dict(type='shell', environment=dict(type='local'))
        call = dict(type='shell_call', id='sh_a', call_id='a', status='completed',
                    action=dict(commands=['read_title']), environment=dict(type='local'))
        request = dict(prompt=prompt, previous_response_id='prior', input='go', tools=[], tool_choice='auto')
        reply = dict(id='r', object='response', status='completed', prompt=prompt, tools=[],
                     previous_response_id='prior', tool_choice='auto', output=[call])
        version = dict(prompt, object='prompt.version', definition=dict(variables={}, request=dict(tools=[tool])))
        args = dict(request=request, prompt_version=version)
        self.assertIs(read_response_resource(reply, **args), reply)
        items = []
        args['tool_history'] = dict(inherited=dict(previous_response_id='prior', items=items))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(reply, **args)
        items.append(dict(type='additional_tools', id='more', role='developer', tools=[tool]))
        self.assertIs(read_response_resource(reply, **args), reply)

    def test_registered_action_shell_limits(self):
        prompt = dict(id='p', version='1')
        shell = dict(type='shell', environment=dict(type='local'))
        call = dict(type='shell_call', id='sh_a', call_id='a', status='completed',
                    action=dict(commands=['read_title']), environment=dict(type='local'))
        other = dict(call, id='sh_b', call_id='b')
        version = dict(prompt, object='prompt.version', definition=dict(variables={}, request=dict(tools=[shell])))
        request = dict(prompt=prompt, input='go')
        reply = dict(id='r', object='response', status='completed', prompt=prompt, tools=[shell])
        args = dict(request=request, prompt_version=version)
        named = dict(type='shell')
        for choice, parallel, low, high in (('auto', False, 0, 1), ('auto', True, 0, 2),
                                            (named, True, 1, 1), ('required', False, 1, 1),
                                            (dict(type='allowed_tools', mode='required', tools=[named]), True, 1, 2)):
            request.update(tool_choice=choice, parallel_tool_calls=parallel)
            reply.update(tool_choice=choice, parallel_tool_calls=parallel)
            for count in range(3):
                reply['output'] = [call, other][:count]
                with self.subTest(choice=choice, count=count, parallel=parallel):
                    if low <= count <= high:
                        self.assertIs(read_response_resource(reply, **args), reply)
                    else:
                        with self.assertRaises(ResponseStreamProtocolError):
                            read_response_resource(reply, **args)
        # Successive hosted actions do not consume the client dispatch slot.
        shell['environment'] = dict(type='container_auto')
        request.update(tool_choice='auto', parallel_tool_calls=False)
        reply.update(tool_choice='auto', parallel_tool_calls=False, output=[])
        for row in (call, other):
            reply['output'].extend([
                dict(row, environment=dict(type='container_reference', container_id='cntr_docs')),
                dict(type='shell_call_output', id='so_'+row['id'], call_id=row['call_id'], status='completed',
                     output=[dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])])
        self.assertIs(read_response_resource(reply, **args), reply)

    def test_registered_interpreter_declarations(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=reply['tools'], tool_choice='auto')
        select = dict(type='code_interpreter')
        settings = self.replay_settings(tool_choice=select)
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        base = dict(select, container='cntr_'+'x'*123)
        auto = dict(type='auto', file_ids=['file_model'], network_policy=dict(type='disabled'))
        for box in (base['container'], auto, *(dict(auto, memory_limit=m) for m in (None, '1g', '4g', '16g', '64g'))):
            settings['tools'] = [dict(select, container=box, allowed_callers=['direct','programmatic'])]
            original = deepcopy(settings)
            self.assertEqual(response_client_calls(saved, **args), reply['output'])
            self.assertEqual(settings, original)
        for tools in ([], [base,base], [select], [dict(base, container='other')], [dict(base, container=None)],
                      [dict(base, container='cntr_'+'x'*124)], [dict(base, allowed_callers=['programmatic'])],
                      [dict(base, container=dict(auto, memory_limit='unknown'))], [dict(base, allowed_callers=[])],
                      [dict(base, allowed_callers=['direct','direct'])], [dict(base, allowed_callers=['other'])],
                      [dict(type='namespace', name='books', description='docs', tools=[base])]):
            settings['tools'] = tools
            with self.subTest(tools=tools), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        settings['tools'] = [base]
        settings['tool_choice'] = dict(type='allowed_tools', mode='auto', tools=[dict(type='shell')])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)

    def test_registered_interpreter_lookup(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        choice = dict(type='code_interpreter')
        base = dict(choice, container='cntr_docs')
        settings = self.replay_settings(tools=[base], tool_choice=choice)
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        body = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        sdk = Mock()
        for patch in (dict(tools=[]), dict(tools=[dict(base, container='wrong')]),
                      dict(tools=[dict(base, allowed_callers=['programmatic'])]),
                      dict(tool_choice=dict(choice, container='cntr_docs'))):
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(sdk, dict(body, **patch), response_id=reply['id'], prompt_version=version)
        self.assertEqual(sdk.mock_calls, [])

    def test_registered_interpreter_public_snapshot(self):
        reply = self.frames()[-1]['response']
        policy = dict(type='allowlist', allowed_domains=['docs.invalid'])
        box = dict(type='auto', network_policy=policy, memory_limit=None)
        tool = dict(type='code_interpreter', container=box)
        public = deepcopy(tool)
        policy['domain_secrets'] = [dict(domain='docs.invalid', name='demo', value='fixture')]
        settings = self.replay_settings(tools=[public])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=[*reply['tools'], tool], tool_choice='auto')
        original = deepcopy(request)
        saved = dict(reply, tool_choice='auto', tools=[*reply['tools'], public])
        args = dict(request=request, prompt_version=version)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        self.assertEqual(request, original)
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(dict(saved, tools=request['tools']), **args)
        settings['tools'] = [tool]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        settings['tools'] = [public]
        policy['domain_secrets'][0]['domain'] = 'other.invalid'
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)

    def test_registered_interpreter_container_lifetime(self):
        prompt = dict(id='p', version='1')
        program = dict(type='programmatic_tool_calling')
        auto = dict(type='code_interpreter', container=dict(type='auto'), allowed_callers=['direct','programmatic'])
        fixed = dict(auto, container='cntr_fixed')
        tools = [program, fixed]
        run = dict(type='program', id='p', call_id='run', code='run()', fingerprint='seal')
        direct = dict(type='code_interpreter_call', id='ci_a', status='completed', code='pass',
                      container_id='cntr_a', outputs=None)
        child = dict(direct, id='ci_p_'+'a'*56, container_id='cntr_child')
        old = dict(direct, id='ci_from_input', container_id='cntr_fixed')
        settings = dict(tools=tools, input=[old, dict(type='additional_tools', role='developer', tools=[auto])])
        version = dict(prompt, object='prompt.version', definition=dict(variables={}, request=settings))
        request = dict(prompt=prompt, input='go', tool_choice='auto', max_tool_calls=4)
        reply = dict(id='r', object='response', status='cancelled', prompt=prompt, tools=tools,
                     tool_choice='auto', max_tool_calls=4, output=[direct, run, child])
        args = dict(request=request, prompt_version=version)
        self.assertIs(read_response_resource(reply, **args), reply)
        reply.update(status='completed', output=[direct, dict(direct, id='ci_b')])
        self.assertIs(read_response_resource(reply, **args), reply)
        reply['output'][1]['container_id'] = 'cntr_b'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'container'):
            read_response_resource(reply, **args)
        reply['output'] = reply['output'][1:]
        self.assertIs(read_response_resource(reply, **args), reply)
        settings['input'].pop()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'container'):
            read_response_resource(reply, **args)

    def test_registered_file_search_effective_catalog(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        base = dict(type='file_search', vector_store_ids=['vs_docs'])
        select = dict(type='file_search')
        direct = dict(type='function', name=reply['tools'][0]['name'])
        allow = dict(type='allowed_tools', mode='auto', tools=[select, direct])
        settings = self.replay_settings(tools=[base, *reply['tools']], tool_choice=allow)
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True, tools=reply['tools'])
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        request['tool_choice'] = 'auto'
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        del request['tool_choice']
        saved['tool_choice'] = allow
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        request['tool_choice'] = saved['tool_choice'] = 'auto'
        request['input'] = [dict(type='additional_tools', role='developer',
                                 tools=[dict(base, vector_store_ids=['vs_a','vs_a'])])]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        del request['input'], request['tools'], request['tool_choice']
        saved['tool_choice'] = allow
        call = dict(type='tool_search_call', id='find', execution='client', status='completed',
                    call_id='query', arguments=dict(query='project'))
        found = dict(type='tool_search_output', call_id='query', tools=[base])
        settings.update(tools=reply['tools'], input=[call, found])
        for status in ({}, {'status': None}, {'status': 'completed'}):
            with self.subTest(status=status):
                found.update(status)
                self.assertEqual(response_client_calls(saved, **args), reply['output'])
        found['status'] = 'incomplete'
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        request['tool_choice'] = settings.pop('tool_choice')
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        found['status'] = None
        self.assertEqual(response_client_calls(saved, **args), reply['output'])

    def test_registered_file_search_complete_history(self):
        base = dict(type='file_search', vector_store_ids=['vs_docs'])
        call = dict(id='fs', type='file_search_call', status='completed', queries=['x'], results=None)
        for selector in ({'conversation':'conv_docs'}, {'previous_response_id':'previous'}):
            ref = dict(id='p', version='1')
            request = dict(selector, input='lookup', prompt=ref, tools=[], tool_choice='auto')
            reply = dict(selector, id='r', object='response', status='completed', tools=[], output=[call],
                         prompt=ref, tool_choice='auto')
            if 'conversation' in selector:
                reply['conversation'] = dict(id='conv_docs')
            version = dict(ref, object='prompt.version', definition=dict(variables={}, request=dict(tools=[base])))
            args = dict(request=request, prompt_version=version)
            self.assertIs(read_response_resource(reply, **args), reply)
            items = []
            args['tool_history'] = dict(inherited=dict(selector, items=items))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Undeclared file search'):
                read_response_resource(reply, **args)
            items.append(dict(type='additional_tools', id='prior', role='developer', tools=[base]))
            self.assertIs(read_response_resource(reply, **args), reply)

    def test_registered_file_search_declaration_boundaries(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=reply['tools'], tool_choice='auto')
        settings = self.replay_settings()
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        base = dict(type='file_search', vector_store_ids=['vs_docs'])
        choice = dict(type='file_search')
        options = dict(ranker='default-2024-11-15', score_threshold=1,
                       hybrid_search=dict(embedding_weight=0, text_weight=1))
        stores = [f'vs_{i}' for i in range(15)] + ['vs_' + 'x'*125]
        for tool in (base, dict(base, filters=None, vector_store_ids=[]),
                     dict(base, filters=dict(key='approved', value=True)),
                     dict(base, vector_store_ids=stores, max_num_results=50, ranking_options=options)):
            settings.update(tools=[tool], tool_choice=choice)
            original = deepcopy(settings)
            self.assertEqual(response_client_calls(saved, **args), reply['output'])
            self.assertEqual(settings, original)
        for tool in (choice, dict(base, vector_store_ids=None), dict(base, vector_store_ids=['vs_a','vs_a']),
                     dict(base, vector_store_ids=stores+['vs_next']), dict(base, vector_store_ids=['vs_'+ 'x'*126]),
                     dict(base, vector_store_ids=['vs_bad/path']), dict(base, vector_store_ids=['wrong']),
                     dict(base, max_num_results=0), dict(base, max_num_results=51),
                     dict(base, max_num_results=1.5), dict(base, max_num_results=True),
                     dict(base, defer_loading=False), dict(base, owner='other'),
                     dict(base, filters=dict(type='in', key='a', value=[True])),
                     dict(base, filters=dict(type='ne', key='a', value=None)),
                     dict(base, ranking_options=None), dict(base, ranking_options=dict(ranker='none')),
                     dict(base, ranking_options=dict(score_threshold=None)),
                     dict(base, ranking_options=dict(score_threshold=1.1)),
                     dict(base, ranking_options=dict(hybrid_search=dict(text_weight=1))),
                     dict(base, ranking_options=dict(hybrid_search=dict(text_weight=0, embedding_weight=0))),
                     dict(base, ranking_options=dict(hybrid_search=dict(text_weight=-1, embedding_weight=1)))):
            settings.update(tools=[tool])
            with self.subTest(tool=tool), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        # A live override cannot repair an invalid registered allowlist.
        allow = dict(type='allowed_tools', mode='auto', tools=[choice])
        for declarations, selected in (([], choice), ([base], dict(choice, name='other')),
                                       ([base], dict(allow, tools=[dict(choice, filters=None)])),
                                       ([dict(type='namespace', name='books', description='docs', tools=[base])], choice),
                                       ([base]*128, dict(allow, tools=[choice, choice]))):
            settings.update(tools=declarations, tool_choice=selected)
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        settings.update(tools=[base]*128, tool_choice=allow)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])

    def test_registered_mcp_declaration_boundaries(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True, tools=reply['tools'])
        settings = self.replay_settings()
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        base = dict(type='mcp', server_label='records')
        server = dict(base, server_url='HTTPS://[::1]:443/query?arg=1#part', server_description='',
                      require_approval={'always': {'read_only': True}, 'never': {'tool_names': ['find']}},
                      allowed_callers=['direct', 'programmatic'])
        # An explicit live override must not bypass validation of the original.
        for tool in (server, dict(base, connector_id='connector_gmail', allowed_tools=None),
                     dict(base, tunnel_id='local', allowed_callers=None, require_approval=None)):
            settings['tools'] = [tool]
            self.assertEqual(response_client_calls(saved, **args), reply['output'])
        for tool in (base, dict(server, tunnel_id='second'), dict(base, connector_id='unknown'),
                     dict(base, tunnel_id='界'*86), dict(server, server_label='界'*86),
                     dict(server, authorization='hidden'), dict(server, headers={'x-test':'hidden'}), dict(server, unknown=1),
                     dict(server, allowed_tools=['a']*257), dict(server, allowed_tools={'read_only': None}),
                     dict(server, require_approval={'always': {'tool_names': ['']}}),
                     dict(server, allowed_callers=[]), dict(server, server_description='界'*21846),
                     dict(server, defer_loading=None), dict(server, server_url='https://example.invalid:65536'),
                     dict(server, server_url='https://invalid host'), dict(server, server_url='https://bad@host'),
                     dict(server, server_url='ftp://example.invalid'), dict(server, server_url='https://[12]'),
                     dict(server, server_url='https://example.invalid/' + 'a'*8192)):
            for directories in (dict(tools=[tool]), dict(input=[dict(type='additional_tools',
                                                                     role='developer', tools=[tool])])):
                with self.subTest(keys=list(tool), placement=list(directories)):
                    version['definition']['request'] = self.replay_settings(**directories)
                    with self.assertRaises(ResponseStreamProtocolError) as error:
                        response_client_calls(saved, **args)
                    self.assertNotIn('hidden', str(error.exception))
        for tools in ([server, server], [dict(type='namespace', name='books', tools=[server])]):
            version['definition']['request'] = self.replay_settings(tools=tools)
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)

    def test_registered_mcp_original_selector_and_definition_budget(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True,
                       tools=reply['tools'], tool_choice='auto')
        settings = self.replay_settings()
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        server = dict(type='mcp', server_label='records', tunnel_id='local', allowed_tools={'tool_names':['find']})
        select = dict(type='mcp', server_label='records', name='find')
        settings['tools'] = [dict(server, authorization='', headers=None)]
        settings['tool_choice'] = dict(select, name=None)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        allow = dict(type='allowed_tools', mode='auto', tools=[select])
        for choice in (dict(select, name='other'), dict(select, name=''), dict(select, extra=True),
                       dict(select, server_label='absent'), dict(allow, mode='bad'), dict(allow, extra=True),
                       dict(allow, tools=[dict(select, name='other')])):
            settings['tool_choice'] = choice
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        settings['tool_choice'] = allow
        for tools in ([dict(server, defer_loading=True)], [dict(server, allowed_callers=['programmatic'])],
                      [dict(server, server_label=label, server_description='a'*65536)
                       for label in ('records','b','c','d')]):
            settings['tools'] = tools
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        settings['tools'] = [dict(server, allowed_tools=[])]
        settings['input'] = [dict(type='additional_tools', role='developer', tools=[server])]
        self.assertEqual(response_client_calls(saved, **args), reply['output'])

    def test_registered_mcp_fresh_directory_on_an_inherited_turn(self):
        server = dict(type='mcp', server_label='project', tunnel_id='local')
        listing = dict(id='list', type='mcp_list_tools', server_label='project',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        call = dict(id='call', type='mcp_call', name='read', server_label='project',
                    arguments='{}', status='completed', output='record')
        for selector in ({'conversation':'conv_docs'}, {'previous_response_id':'previous'}):
            request = dict(selector, input='lookup', tools=[server])
            reply = dict(selector, id='r', object='response', status='completed', output=[listing,call])
            if 'conversation' in selector:
                reply['conversation'] = dict(id='conv_docs')
            args = dict(request=request, tool_history=dict(inherited=dict(selector, items=[])))
            server['require_approval'] = 'never'
            self.assertIs(read_response_resource(reply, **args), reply)
            server['require_approval'] = 'always'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval mode'):
                read_response_resource(reply, **args)
            server['require_approval'] = 'never'
            for items in ([call], [listing, call]):
                reply['output'] = items
                server['defer_loading'] = True
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Undeclared MCP'):
                    read_response_resource(reply, **args)
                del server['defer_loading']
            reply['output'] = [call]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unlisted MCP'):
                read_response_resource(reply, **args)
            # The declared target is available after explicit activation.
            server['defer_loading'] = True
            request['input'] = [dict(type='additional_tools', role='developer',
                                     tools=[dict(server, defer_loading=False)])]
            reply['output'] = [listing, call]
            self.assertIs(read_response_resource(reply, **args), reply)
            del server['defer_loading']
            request['input'] = 'lookup'
            args['tool_history']['inherited']['items'] = [listing]
            reply['output'] = [call]
            self.assertIs(read_response_resource(reply, **args), reply)
            server['require_approval'] = 'always'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval mode'):
                read_response_resource(reply, **args)
            # A stricter sealed policy can require approval even under 'never'.
            server['require_approval'] = 'never'
            reply['output'] = [dict(type='mcp_approval_request', name='read', arguments='{}',
                                    id='proposal', server_label='project')]
            self.assertIs(read_response_resource(reply, **args), reply)

    def test_registered_mcp_activation_limits(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True, tools=reply['tools'])
        settings = self.replay_settings()
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        args = dict(request=request, prompt_version=version)
        tools = [dict(type='mcp', server_label=str(i), tunnel_id='local') for i in range(129)]

        def add(group):
            return dict(type='additional_tools', role='developer', tools=group)

        # The live function occupies one slot, each replacement still consumes
        # an activation. The registration defaults are checked independently.
        for rows in ([add(tools[:1])]*128, [add(tools[:65]), add(tools[65:127])]):
            settings['input'] = rows
            self.assertEqual(response_client_calls(saved, **args), reply['output'])
        for rows in ([add(tools[:1])]*129, [add(tools[:65]), add(tools[65:])],
                     [add(tools[:65]), add(tools[65:128])]):
            settings['input'] = rows
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
        # Top-level search occupies an active slot but is removed before
        # the independent 128-callable declaration check.
        namespace = dict(type='namespace', name='ns', description='ok',
                         tools=[dict(type='function', name=f'f{i}') for i in range(127)])
        settings.update(input=[], tools=[dict(type='tool_search'), namespace, dict(tools[0], defer_loading=True)])
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        for deferred in (False, True):
            namespace['tools'].append(dict(type='function', name='overflow', defer_loading=deferred))
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **args)
            namespace['tools'].pop()
        settings['tools'][-1]['defer_loading'] = False
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        settings['tools'] = tools[:128]
        settings['input'] = [add(tools[-1:])]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)
        settings['tools'] = []
        settings['input'] = [dict(id='first'), dict(id='last')]
        originals = [dict(add(tools[:65]), id='first'), dict(add(tools[65:127]), id='last')]
        args['tool_history'] = dict(referenced_items=originals)
        self.assertEqual(response_client_calls(saved, **args), reply['output'])
        originals[1]['tools'].append(tools[127])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **args)

    def test_registered_mcp_reference_byte_limits(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True, tools=reply['tools'])
        settings = self.replay_settings(tools=[])
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))

        def check(groups):
            rows = [dict(id=f'set_{i}', type='additional_tools', role='developer', tools=group)
                    for i, group in enumerate(groups)]
            settings['input'] = [dict(id=row['id']) for row in rows]
            return response_client_calls(saved, request=request, prompt_version=version,
                                         tool_history=dict(referenced_items=rows))

        tools = [dict(type='mcp', server_label=f's{i}', tunnel_id='local', server_description='界a'*16384)
                 for i in range(32)]
        first, second = tools[:16], tools[16:]
        self.assertEqual(check([first, second[:-1]]), reply['output'])
        self.assertEqual(check([first]*7), reply['output'])
        for groups in ([tools], [first, second], [first]*8):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
                check(groups)

        def trim(group, catalog, target):
            size = len(json.dumps(catalog, ensure_ascii=False, separators=(',', ':')).encode())
            assert 0 < size - target < 65536
            group[-1]['server_description'] = 'a'*(65536 - (size - target))

        trim(second, reply['tools'] + tools, 2 << 20)
        self.assertEqual(check([first, second]), reply['output'])
        second[-1]['server_description'] += 'a'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
            check([first, second])
        trim(first, first, 1 << 20)
        self.assertEqual(check([first]*8), reply['output'])
        more = first[:-1] + [dict(first[-1], server_description=first[-1]['server_description'] + 'a')]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
            check([first]*7 + [more])

        # Only the initial active search gains an implicit execution field.
        # Keep both the submitted catalog and returned echo untouched.
        search = dict(type='tool_search')
        for initial in (True, False):
            head = reply['tools'] + ([search] if initial else [])
            saved['tools'] = request['tools'] = head
            prefix = first if initial else [search, *first]
            actual = dict(search, execution='server') if initial else search
            second[-1]['server_description'] = 'a'*65536
            trim(second, reply['tools'] + [actual] + tools, 2 << 20)
            self.assertEqual(check([prefix, second]), reply['output'])
            second[-1]['server_description'] += 'a'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
                check([prefix, second])
            self.assertEqual(search, dict(type='tool_search'))

        # Live credentials are removed before the group budget. Retain the
        # public original and leave its placeholder in the actual request.
        deferred = [dict(t, defer_loading=True, server_description='a'*65536) for t in tools]
        saved['tools'] = reply['tools'] + deferred
        trim(deferred, saved['tools'], 2 << 20)
        request['tools'] = deepcopy(saved['tools'])
        request['tools'][1]['headers'] = {}
        self.assertEqual(check([[dict(type='custom', name='helper')]]), reply['output'])
        self.assertEqual(request['tools'][1]['headers'], {})
        for catalog in (saved['tools'], request['tools']):
            catalog[-1]['server_description'] += 'a'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
            check([[dict(type='custom', name='helper')]])

    def test_registered_search_catalog_boundaries(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto', tools=[])
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='tool_search_call', id='find', execution='client', status='completed',
                    call_id='query', arguments=dict(query='project'))
        found = dict(type='tool_search_output', call_id='query', tools=reply['tools'])
        settings = self.replay_settings(tools=[], input=[dict(id='find')])
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        history = dict(referenced_items=[call])
        params = dict(request=request, prompt_version=version, tool_history=history)
        tool = reply['tools'][0]
        custom = dict(type='custom', name=tool['name'])
        group = dict(type='namespace', name='books', description='docs', tools=[tool])
        mcp = dict(type='mcp', server_label='records', server_url='https://project.invalid/mcp')
        client = Mock()
        sibling = dict(type='function_call', name='old', call_id='sibling', arguments='{}')
        complete = dict(type='function_call_output', call_id='sibling', output='done')
        for rows in ([sibling, found, complete], [dict(sibling, **{'async': True}), found]):
            request['input'] = rows
            self.assertEqual(response_client_calls(saved, **params), reply['output'])
        request['input'] = [sibling, found]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **params)
        empty = dict(found, tools=[])
        config = dict(type='tool_search')
        update = dict(type='additional_tools', role='developer', tools=[tool])
        # Incomplete results never activate but still undergo catalog planning.
        children = [dict(type='custom', name=f'f{i}') for i in range(128)]
        partial = dict(found, status='incomplete', tools=[dict(group, tools=children[:127]), mcp])
        request['input'] = [partial, update]
        self.assertEqual(response_client_calls(saved, **params), reply['output'])
        partial['tools'][0]['tools'] = children
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'capacity'):
            response_client_calls(saved, **params)
        for tail in ([empty, update], [sibling, found, dict(complete, name='old')],
                     [dict(sibling, namespace='books'), found, dict(complete, namespace='books')]):
            request['input'] = tail
            self.assertEqual(response_client_calls(saved, **params), reply['output'])
        for tail in ([empty, dict(update, role='user')], [empty, dict(update, role='system')],
                     [empty, dict(update, role=None)], [empty, dict(update, unknown=1)],
                     [dict(found, tools=[tool, config, config])], [dict(found, tools=[tool, dict(config, execution=None)])],
                     [sibling, found, dict(complete, type='custom_tool_call_output')],
                     [sibling, found, complete, complete], [sibling, found, dict(complete, name='other')],
                     [sibling, found, dict(complete, namespace='books')], [sibling, found, dict(complete, output=None)],
                     [sibling, found, complete, sibling, complete], [complete, found],
                     [dict(sibling, **{'async': True}), found, complete, complete]):
            request['input'] = tail
            with self.subTest(tail=tail), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **params)
            with self.subTest(cancel=tail), self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=version,
                                           tool_history=history)
        request['input'] = [dict(found, tools=[tool, group])]
        self.assertEqual(response_client_calls(saved, **params), reply['output'])
        for tools in ([tool, custom], [tool, tool], [dict(group, tools=[tool, custom])],
                      [group, dict(group, tools=[dict(custom, name='other')])], [mcp, mcp]):
            for status in ('completed', 'in_progress', 'incomplete'):
                request['input'] = [dict(found, tools=tools, status=status)]
                if status == 'in_progress':
                    request['input'].append(found)
                with self.subTest(tools=tools, status=status), self.assertRaises(ResponseStreamProtocolError):
                    cancel_background_response(client, request, response_id=reply['id'], prompt_version=version,
                                               tool_history=history)
        self.assertEqual(client.mock_calls, [])
        request['input'] = [dict(found, tools=[tool, custom])]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, **params)

    def test_registered_search_inherited_batch(self):
        reply = self.frames()[-1]['response']
        saved = dict(reply, tool_choice='auto', tools=[], previous_response_id='resp_old')
        request = dict(prompt=dict(id=reply['prompt']['id']), previous_response_id='resp_old', stream=True,
                       background=True, input=[])
        call = dict(type='tool_search_call', id='find', execution='client', status='completed',
                    call_id='query', arguments=dict(query='project'))
        found = dict(type='tool_search_output', id='result', execution='client', status='completed',
                     call_id='query', tools=reply['tools'])
        message = dict(type='message', id='m', status='completed', role='user',
                       content=[dict(type='input_text', text='more')])
        history = dict(inherited=dict(previous_response_id='resp_old', items=[call, message]), referenced_items=[found])
        settings = self.replay_settings(tools=[], input=[dict(id='result')])
        version = dict(saved['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        params = dict(request=request, prompt_version=version, tool_history=history)
        self.assertEqual(response_client_calls(saved, **params), reply['output'])
        for role in ('developer', 'system'):
            message['role'] = role
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, **params)

    def test_only_paired_completed_template_searches_supply_a_client_tool(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        saved = dict(reply, tool_choice='auto', tools=[])
        call = dict(type='tool_search_call', call_id='query', arguments={'query': 'project'})
        found = dict(type='tool_search_output', call_id='query', tools=reply['tools'])
        definition = dict(variables={}, request=self.replay_settings(input=[call, found]))
        version = dict(saved['prompt'], object='prompt.version', definition=definition)
        self.assertEqual(response_client_calls(saved, request=request, prompt_version=version),
                         reply['output'])
        search = dict(type='tool_search')
        for tools in ([search, search], [dict(search, execution=None)], [dict(search, headers={})],
                      [dict(search, description=False)], [dict(search, parameters=[])]):
            with self.subTest(tools=tools), self.assertRaises(ResponseStreamProtocolError):
                definition['request']['tools'] = tools
                response_client_calls(dict(saved, tools=tools), request=request, prompt_version=version)
        del definition['request']['tools']
        for items in ([found], [call], [call, dict(found, status='incomplete')],
                      [call, dict(found, status='in_progress'), dict(found, tools=[])],
                      [call, dict(found, status='incomplete'), found],
                      [call, dict(found, call_id='other')], [call, dict(found, execution=None)]):
            definition['request']['input'] = items
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(saved, request=request, prompt_version=version)

    def test_registered_references_require_independent_originals(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        declaration = dict(type='additional_tools', role='developer', tools=reply['tools'], id='tools')
        settings = self.replay_settings(tools=[])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        saved = dict(reply, tool_choice='auto', tools=[])
        for ref in (dict(id='tools'), dict(type=None, id='tools'), dict(type='item_reference', id='tools')):
            settings['input'] = [ref]
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(reply, request=request, prompt_version=version)
            history = dict(referenced_items=[declaration])
            self.assertEqual(response_client_calls(saved, request=request, prompt_version=version,
                                                   tool_history=history), saved['output'])
            for originals in ([], [declaration, declaration], [dict(declaration, tools=[])],
                              [dict(declaration, id='other')], [dict(declaration, role='user')]):
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(saved, request=request, prompt_version=version,
                                          tool_history=dict(referenced_items=originals))
            settings['input'] = [ref, dict(type='reasoning')]
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(reply, request=request, prompt_version=version)

    def test_registered_reference_pins_lossless_page_numbers(self):
        frames = self.frames()
        reply = frames[-1]['response']
        tool = dict(reply['tools'][0], output_schema=dict(type='number', minimum=Decimal('0.25')))
        for event in frames:
            if 'response' in event:
                event['response'].update(tool_choice='auto', tools=[])
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        declaration = dict(type='additional_tools', role='developer', id='d', tools=[tool])
        query = dict(type='tool_search_call', id='q', call_id='found', status='completed',
                     execution='client', arguments=dict(minimum=Decimal('0.25')))
        result = dict(type='tool_search_output', id='r', call_id='found', status='completed',
                      execution='client', tools=[tool])
        for rows in ([declaration], [query, result]):
            settings = self.replay_settings(input=[dict(id=t['id']) for t in rows], tools=[])
            version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
            cursor = ResponseStreamCursor()
            options = dict(request=request, cursor=cursor, prompt_version=version)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal(frames[:3], tool_history=dict(referenced_items=rows), **options)
            for number in ('0.25000000000000001', 'Infinity', 'NaN'):
                changed = deepcopy(rows)
                bound = changed[0]['arguments'] if len(rows) == 2 else changed[0]['tools'][0]['output_schema']
                bound['minimum'] = Decimal(number)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(frames[3:], tool_history=dict(referenced_items=changed), **options)
                self.assertEqual(cursor.sequence_number, 2)
            self.assertIs(read_response_terminal(frames[3:], tool_history=dict(referenced_items=rows), **options), reply)
        # The exception is local to stored pages, never literal template input.
        settings['input'] = [query, result]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, request=request, prompt_version=version)

    def test_registered_reference_preflight_precedes_lookup_and_cancel(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True)
        settings = self.replay_settings(input=[dict(id='missing')], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        for read in (retrieve_stored_response, cancel_background_response):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'local tool history'):
                read(None, request, response_id='resp_original', prompt_version=version)
        for key in ('followup_prompt_items', 'followupPromptItems', 'referenced_items', 'referencedItems',
                    'parent_prompt_version', 'parentPromptVersion', 'prompt_version', 'promptVersion'):
            with self.assertRaises(ResponseStreamProtocolError):
                retrieve_stored_response(None, dict(request, **{key: []}), response_id='resp_original')

    def test_registered_program_projects_children_only_as_history(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        program = dict(type='program', id='p', code='text(42)', call_id='run', fingerprint='opaque_fingerprint')
        caller = dict(type='program', caller_id='run')
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='42')
        patch = dict(type='apply_patch_call', id='pa', call_id='patch', caller=caller, status='completed',
                     operation=dict(type='delete_file', path='example'))
        failed = dict(type='apply_patch_call_output', call_id='patch', status='failed', caller=caller)
        shell = dict(type='shell_call', id='s', call_id='shell', caller=caller, status='completed',
                     environment=dict(type='local'), action=dict(commands=['read_record']))
        output = dict(type='shell_call_output', call_id='shell', caller=caller, output=[
            dict(stdout='old', stderr='', outcome=dict(type='exit',exit_code=0))])
        rows = [program, patch, failed, shell, output, end]
        settings = self.replay_settings(tools=reply['tools'], input=rows)
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        opts = dict(request=request, prompt_version=version)
        original = deepcopy(opts)
        self.assertEqual(response_client_calls(reply, **opts), reply['output'])
        self.assertEqual(opts, original)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, **opts)
        auth = dict(scope='program-history', key=b'7'*32)
        token = cursor.checkpoint(**auth)
        self.assertNotIn('opaque_fingerprint', token)
        client = Mock()
        for change in (dict(fingerprint='other'), dict(code='text(43)')):
            settings['input'] = [dict(program, **change), *rows[1:]]
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                resume_stored_response(client, request, cursor=restored, prompt_version=version)
            self.assertEqual(restored.checkpoint(**auth), token)
        for invalid in ([program,patch,end], [program,patch,dict(failed,caller=None),end],
                        [program,shell,dict(output,caller=dict(type='program',caller_id='other')),end],
                        [program,dict(patch,call_id='run'),dict(failed,call_id='run'),end],
                        [program,end,shell,output], [program,dict(end,status='failed')]):
            settings['input'] = invalid
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=version)
        client.with_options.assert_not_called()

    def test_registered_agent_and_program_batch_order(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        direct = dict(type='function_call', call_id='lookup', name='read', arguments='{}')
        output = dict(type='function_call_output', call_id='lookup', output='794')
        call = dict(type='multi_agent_call', id='a', call_id='wait', action='wait_agent',
                    arguments='{"target":"root/reader"}')
        parts = [dict(type='output_text', text='794', annotations=[])]
        child = dict(type='message', id='child', role='assistant', status='completed',
                     content=[dict(parts[0], logprobs=[])],
                     agent=dict(agent_name='root/reader'))
        result = dict(type='multi_agent_call_output', id='b', call_id='wait', action='wait_agent', output=parts)
        program = dict(type='program', id='p', code='text(42)', call_id='run', fingerprint='opaque_fingerprint')
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='42')
        reasoning = dict(type='reasoning', id='why', summary=[])
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        client = Mock()

        def options(rows):
            saved = [r for r in rows if 'agent' in r or r.get('type', '').startswith('multi_agent_')]
            settings['input'] = [dict(type='item_reference', id=r['id']) if r in saved else r for r in rows]
            return dict(prompt_version=version, tool_history=dict(referenced_items=saved) if saved else None)

        scored = dict(parts[0], logprobs=[dict(token='7', bytes=[55], logprob=Decimal('-0.1'), top_logprobs=[])])
        for rows in ([direct, call, child, result, output],
                     [call, dict(child, content=parts), result],
                     [call, dict(child, content=[scored]), result],
                     [direct, call, dict(role='user', content='go'), dict(child, status='incomplete'), result, output],
                     [direct, program, end, output]):
            self.assertEqual(response_client_calls(reply, request=request, **options(rows)), reply['output'])
        for rows in ([call, dict(role='developer', content='interrupt'), result],
                     [direct, call, dict(child, agent=dict(agent_name='root/other')), result, output],
                     [call, child, dict(child, id='extra'), result],
                     [direct, call, result, child, output],
                     [direct, program, end, reasoning, output],
                     [direct, call, result, program, end, output]):
            with self.subTest(items=[r.get('type') for r in rows]), self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], multi_agent=True, **options(rows))
        client.with_options.assert_not_called()

        # A resolved batch keeps the same wait targets even without a template.
        plain = dict(id='resp_docs', object='response', status='completed', background=True, tools=[], output=[])
        for prior in (False, True):
            for rows, valid in (([call, child, result], True), ([child], True),
                                ([call, dict(child, agent=dict(agent_name='root/other')), result], False),
                                ([call, child, dict(child, id='extra'), result], False)):
                body = dict(background=True, tools=[], input=[dict(id=t['id']) for t in rows])
                history = dict(referenced_items=rows)
                if prior:
                    body.update(previous_response_id='old', input=[])
                    history = dict(inherited=dict(previous_response_id='old', items=rows))
                opts = dict(request=body, tool_history=history)
                response = dict(plain, previous_response_id='old') if prior else plain
                if valid:
                    self.assertEqual(response_client_calls(response, **opts), [])
                else:
                    with self.subTest(prior=prior, rows=len(rows)), self.assertRaises(ResponseStreamProtocolError):
                        response_client_calls(response, **opts)
                    with self.assertRaises(ResponseStreamProtocolError):
                        cancel_background_response(client, response_id=plain['id'], multi_agent=True, **opts)
        self.assertEqual(client.mock_calls, [])

    def test_registered_program_projected_child_result(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        parent = dict(type='program', id='p', code='text(42)', call_id='run', fingerprint='opaque_fingerprint')
        caller = dict(type='program', caller_id='run')
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='42')
        call = dict(type='function_call', id='f', call_id='lookup', caller=caller, name='read',
                    arguments='{}', status='completed')
        submitted = dict(type='function_call_output', id='r', caller=caller, output='794')
        saved = dict(submitted, status='completed', call_id='lookup')
        settings = self.replay_settings(tools=reply['tools'], input=[
            parent, dict(type='item_reference', id='f'), submitted, end])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        opts = dict(request=request, prompt_version=version, tool_history=dict(referenced_items=[call, saved]))
        for value in (submitted, dict(submitted, call_id=None)):
            settings['input'][2] = value
            self.assertEqual(response_client_calls(reply, **opts), reply['output'])
        for originals in ([call], [call, dict(saved, caller=dict(caller, caller_id='other'))]):
            opts['tool_history']['referenced_items'] = originals
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(reply, **opts)

    def test_registered_agent_split_targets(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        pair = dict(call_id='wait', action='wait_agent')
        call = dict(pair, type='multi_agent_call', arguments='{"target":"root/reader"}')
        parts = [dict(type='output_text', text='794', annotations=[])]
        child = dict(type='message', id='child', role='assistant', agent=dict(agent_name='root/reader'),
                     status='completed', content=parts)
        result = dict(pair, type='multi_agent_call_output', output=parts)
        second = dict(call, call_id='next')
        end = dict(result, call_id='next')
        ref = dict(type='item_reference', id='receipt')
        saved = dict(referenced_items=[dict(result, id='receipt')])
        empty = dict(agent_name='')
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        client = Mock()
        for prefix, tail, history in (
                ([call], [child, result], None), ([call, child], [result], None),
                ([call], [dict(role='user', content='go'), child, ref], saved),
                ([call, second], [result, child, end], None),
                ([dict(call, agent=empty)], [dict(result, agent=empty)], None),
                ([dict(call, action='list_agents', arguments='{}')], [dict(result, action='list_agents')], None)):
            settings['input'] = prefix
            request['input'] = tail
            before = deepcopy((version, request, history))
            self.assertEqual(response_client_calls(reply, request=request, prompt_version=version,
                                                   tool_history=history), reply['output'])
            self.assertEqual((version, request, history), before)
        for prefix, tail, history in (
                ([call], [], None), ([call], [ref], None), ([call], [ref, ref], saved),
                ([call], [dict(result, action='list_agents')], None),
                ([call], [dict(result, call_id='other')], None),
                ([call], [dict(child, agent=dict(agent_name='root/other')), result], None),
                ([dict(call, agent=empty)], [child, result], None),
                ([call], [dict(role='developer', content='go'), result], None),
                ([call], [child, dict(child, id='other'), result], None),
                ([call, child], [dict(result, id='child')], None),
                ([call], [result, result], None), ([call, result], [result], None),
                ([call], [result, call, result], None),
                ([call], [dict(type='function_call', name='read', arguments='{}', call_id='wait'), result], None),
                ([call], [dict(role='user', content='go'), second, result, end], None),
                ([call], [ref], dict(referenced_items=[dict(result, id='receipt', action='list_agents')]))):
            settings['input'] = prefix
            request['input'] = tail
            with self.subTest(tail=tail), self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=version,
                                           multi_agent=True, tool_history=history)
        client.with_options.assert_not_called()

    def test_split_agent_history_pins_the_original_boundary(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        call = dict(type='multi_agent_call', action='list_agents', call_id='list', arguments='{}')
        result = dict(type='multi_agent_call_output', action='list_agents', call_id='list', output=[])
        settings = self.replay_settings(tools=reply['tools'], input=[call])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        request = dict(prompt=dict(id=reply['prompt']['id']), input=[result], stream=True, background=True)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor, prompt_version=version)
        auth = dict(scope='split-agent', key=b's'*32)
        token = cursor.checkpoint(**auth)
        client = Mock()
        for prefix, tail in (([call, result], []), ([call], [dict(result, agent=dict(agent_name='root'))])):
            settings['input'] = prefix
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                resume_stored_response(client, dict(request, input=tail), cursor=restored,
                                       prompt_version=version, multi_agent=True)
            self.assertEqual(restored.checkpoint(**auth), token)
        settings['input'] = [call, result]
        self.assertEqual(response_client_calls(reply, request=dict(request, input=None),
                                               prompt_version=version), reply['output'])
        prior = dict(inherited=dict(previous_response_id='resp_old', items=[dict(call, id='prior')]))
        settings['input'] = [dict(role='user', content='continue')]
        owner = dict(request, previous_response_id='resp_old')
        self.assertEqual(response_client_calls(dict(reply, previous_response_id='resp_old'), request=owner,
                                               tool_history=prior, prompt_version=version), reply['output'])
        for selected, old in ((False, call), (True, dict(call, action='wait_agent')),
                              (True, dict(call, call_id='different'))):
            prior['inherited']['items'] = [dict(old, id='prior')]
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, owner, response_id=reply['id'], prompt_version=version,
                                           multi_agent=selected, tool_history=prior)
        client.with_options.assert_not_called()

    def test_registered_agent_shared_ids_and_inherited_waits(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        body = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='multi_agent_call', action='wait_agent', call_id='op', arguments='{"target":"root/reader"}')
        result = dict(type='multi_agent_call_output', action='wait_agent', call_id='op', output=[])
        mcp = dict(type='mcp_call', id='op', name='read', server_label='project',
                   arguments='{}', status='completed', output='title')
        child = dict(type='message', id='message', status='completed', role='assistant',
                     content=[dict(type='output_text', text='794', annotations=[])], agent=dict(agent_name='root/reader'))
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        client = Mock()
        for prefix, tail in (([mcp], [call, result]), ([call, result], [mcp])):
            settings['input'] = prefix
            with self.subTest(prefix=prefix), self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, dict(body, input=tail), response_id=reply['id'],
                                           multi_agent=True, prompt_version=version)
        body.update(input=[result], previous_response_id='resp_old')
        settings['input'] = [dict(role='user', content='go')]
        prior = dict(inherited=dict(previous_response_id='resp_old', items=[dict(call, id='prior'), child]))
        self.assertEqual(response_client_calls(dict(reply, previous_response_id='resp_old'), request=body,
                                               prompt_version=version, tool_history=prior), reply['output'])
        for children in ([dict(child, agent=dict(agent_name='root/other'))], [child, dict(child, id='extra')]):
            prior['inherited']['items'][1:] = children
            with self.subTest(children=children), self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, body, response_id=reply['id'], multi_agent=True,
                                           prompt_version=version, tool_history=prior)
        client.with_options.assert_not_called()

    def test_registered_agent_local_shell_result_alias(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        call = dict(type='multi_agent_call', call_id='list', action='list_agents', arguments='{}')
        result = dict(type='multi_agent_call_output', call_id='list', action='list_agents', output=[])
        local = dict(type='local_shell_call', call_id='local', id='l', status='completed',
                     action=dict(type='exec', command=['read_record'], env={}))
        legacy = dict(type='local_shell_call_output', id='local', output='history only')
        body = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        settings = self.replay_settings(tools=reply['tools'], input=[call])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        for entry in (legacy, dict(legacy, id='item', call_id='local')):
            request = dict(body, input=[result, local, entry])
            self.assertEqual(response_client_calls(reply, request=request, prompt_version=version), reply['output'])
        self.assertNotIn('call_id', legacy)
        client = Mock()
        for rows in ([legacy, local], [local, dict(legacy, call_id=None)],
                     [local, dict(local, id='other', call_id='l'), legacy],
                     [local, dict(legacy, call_id='l')], [local, legacy, dict(legacy, id='again', call_id='local')]):
            with self.subTest(rows=rows), self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, dict(body, input=[result, *rows]), response_id=reply['id'],
                                           multi_agent=True, prompt_version=version)
        client.with_options.assert_not_called()

    def test_registered_agent_literal_requires_named_view_before_io(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        pair = dict(call_id='agent', action='wait_agent')
        call = dict(pair, type='multi_agent_call', id=None, arguments='{"target":"root/reader"}')
        parts = [dict(type='output_text', text='794', annotations=[])]
        child = dict(type='message', id='child', role='assistant', agent=dict(agent_name='root/reader'),
                     status='completed', content=parts)
        result = dict(pair, type='multi_agent_call_output', output=parts)
        settings = self.replay_settings(tools=reply['tools'], input=[call, child, result])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        before = deepcopy(version)
        self.assertEqual(response_client_calls(reply, request=request, prompt_version=version), reply['output'])
        self.assertEqual(version, before)
        client = Mock()
        for view, items in ((False, [call, child, result]), (False, [child]),
                            (True, [call, dict(child, id=None), result]),
                            (True, [call, child, dict(result, id='child')]),
                            (True, [call, child, dict(result, action='list_agents')]),
                            (True, [dict(call, id='bad id'), result])):
            settings['input'] = items
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=version,
                                           multi_agent=view, beta=True)
        client.with_options.assert_not_called()

    def test_registered_agent_reference_requires_selector_before_io(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        ident = dict(call_id='agent', agent=dict(agent_name='root'), action='wait_agent')
        call = dict(ident, type='multi_agent_call', id='a', arguments='{"target":"root/reader"}')
        result = dict(ident, type='multi_agent_call_output', id='b', output=[dict(type='output_text', text='ok')])
        history = dict(referenced_items=[call, result])
        settings = self.replay_settings(tools=reply['tools'],input=[dict(type='item_reference',id=k) for k in ('a','b')])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={},request=settings))
        self.assertEqual(response_client_calls(reply, request=request, prompt_version=version, tool_history=history),
                         reply['output'])
        history['referenced_items'][1] = {k: v for k, v in result.items() if k != 'agent'}
        self.assertEqual(response_client_calls(reply, request=request, prompt_version=version, tool_history=history),
                         reply['output'])
        client = Mock()
        for selected, changes in ((False,{}),(True,dict(action='send_message')),(True,dict(call_id='other')),
                                  (True,dict(agent=dict(agent_name='')))):
            history['referenced_items'][1] = dict(result, **changes)
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=version,
                                           tool_history=history, multi_agent=selected)
        client.with_options.assert_not_called()

    def test_registered_mcp_requires_current_approval_across_history(self):
        prompt = dict(id='pmpt_project', version='1')
        proposal = dict(type='mcp_approval_request', id='a', name='read', server_label='project', arguments='{"line":1}')
        decision = dict(type='mcp_approval_response', id='decision', request_id='a', approval_request_id='a', approve=True)
        call = dict(proposal, type='mcp_call', id='m', status='completed', approval_request_id='a', output='record')
        seal = dict(type='compaction', id='c', encrypted_content='q4tc1:c:q4t1:opaque')
        request = dict(input='read', prompt=prompt, previous_response_id='prev',
                       tools=[dict(type='mcp', server_label='project')], tool_choice='none')
        response = dict(object='response', id='r', status='completed', prompt=prompt,
                        previous_response_id='prev', output=[call])
        for ref in (False, True):
            for live in (False, True):
                rows = [proposal, seal, decision] if live else [proposal, decision, seal]
                options = dict(request=request)
                if ref:
                    options['tool_history'] = dict(referenced_items=rows)
                    rows = [dict(type='item_reference', id=r['id']) for r in rows]
                definition = dict(variables={}, request=dict(input=rows))
                options['prompt_version'] = dict(prompt, object='prompt.version', definition=definition)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(response, **options)
                if not live:
                    self.assertEqual(read_response_resource(dict(response, output=[]), **options)['output'], [])
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(response, **options, mcp_approval_requests=[proposal])
                    continue
                options['mcp_approval_requests'] = [proposal]
                self.assertIs(read_response_resource(response, **options), response)
                for change in (dict(output=[]), dict(output=[dict(call, arguments='{}')])):
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(dict(response, **change), **options)

    def test_registered_mcp_checks_fragments_and_partial_errors(self):
        prompt = dict(id='pmpt_project', version='1')
        proposal = dict(type='mcp_approval_request', id='a', name='read', server_label='project', arguments='{"line":1}')
        deny = dict(type='mcp_approval_response', id='decision', request_id='a', approval_request_id='a', approve=False)
        seal = dict(type='compaction', id='c', encrypted_content='q4tc1:c:q4t1:opaque')
        request = dict(input='read', prompt=prompt, previous_response_id='prev',
                       tools=[dict(type='mcp', server_label='project')], tool_choice='none')
        response = dict(object='response', id='r', status='completed', prompt=prompt,
                        previous_response_id='prev', output=[])
        call = dict(proposal, type='mcp_call', id='m', status='calling', approval_request_id='a')

        def read(settings, history=None, output=None):
            version = dict(prompt, object='prompt.version', definition=dict(variables={}, request=settings))
            reply = dict(response, output=output or [])
            return read_response_resource(reply, request=request, prompt_version=version, tool_history=history)

        old = dict(inherited=dict(previous_response_id='prev', items=[proposal, dict(deny, approve=True)]))
        for settings in ({}, dict(input=[]), dict(input='text'), dict(input=[dict(role='user', content='text')])):
            with self.subTest(settings=settings), self.assertRaises(ResponseStreamProtocolError):
                read(settings, old, [dict(call, status='completed', output='title')])
        saved = dict(sealed_prefix=dict(items=[proposal], encrypted_content=seal['encrypted_content']))
        read(dict(input=[seal, call]), saved)
        with self.assertRaises(ResponseStreamProtocolError):
            read(dict(input=[seal, dict(call, name='other')]), saved)
        partial = dict(call, status='incomplete', arguments='{"line"')
        for item in (call, partial):
            read(dict(input=[proposal, item]))
            for changed in (dict(item, name='other'), dict(item, server_label='other'), dict(item, arguments='{}')):
                rows = [proposal, changed]
                with self.subTest(changed=changed), self.assertRaises(ResponseStreamProtocolError):
                    read(dict(input=rows))
                with self.assertRaises(ResponseStreamProtocolError):
                    read(dict(input=[dict(type='item_reference', id=t['id']) for t in rows]), dict(referenced_items=rows))
        no_status = dict(call, output='title')
        del no_status['status']
        for item in (call, no_status):
            with self.subTest(item=item), self.assertRaises(ResponseStreamProtocolError):
                read(dict(input=[proposal, deny, item, seal]))
        error = dict(type='mcp_tool_execution_error', content=[dict(type='text', text='offline')])
        failed = dict(call, status='failed', error=error,
                      output='{"isError":true,"content":[{"type":"text","text":"offline"}]}')
        for key in ('error', 'output'):
            row = failed.copy()
            del row[key]
            with self.subTest(omitted=key):
                read(dict(input=[proposal, row]))
                with self.assertRaises(ResponseStreamProtocolError):
                    read(dict(input=[proposal, dict(row, **{key: None})]))
        http = dict(call, status='failed', error='{"type":"http_error","code":503,"message":"offline"}')
        with self.assertRaises(ResponseStreamProtocolError):
            read(dict(input=[proposal, http, seal]))
        read(dict(input=[proposal, dict(type='item_reference', id='m')]), dict(referenced_items=[http]))

    def test_registered_mcp_binds_cursor_and_call_ids_before_io(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        proposal = dict(type='mcp_approval_request', id='ask', name='read', server_label='project', arguments='{}')
        call = dict(proposal, type='mcp_call', id='op', status='completed', output='old title')
        settings = self.replay_settings(tools=reply['tools'], input=[call])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor, prompt_version=version)
        auth = dict(scope='registered-mcp', key=b'3'*32)
        token = cursor.checkpoint(**auth)
        self.assertNotIn('old title', token)
        client = Mock()
        settings['input'] = [dict(call, output='new title')]
        restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
            resume_stored_response(client, request, cursor=restored, prompt_version=version)
        self.assertEqual(restored.checkpoint(**auth), token)
        fn = dict(type='function_call', arguments='{}', name='read', call_id='op')
        result = dict(type='function_call_output', call_id='op', output='old')
        decision = dict(type='mcp_approval_response', approval_request_id='ask', approve=True)
        success = {k: v for k, v in call.items() if k != 'status'}
        failure = dict(success, output=None, error=dict(type='http_error', code=503, message='offline'))
        for rows in ([call, fn, result], [fn, result, call], [proposal, decision],
                     [success, fn, result], [fn, result, success], [failure, fn, result], [fn, result, failure],
                     [dict(call, status='incomplete')], [dict(call, arguments='[]')]):
            settings['input'] = rows
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=version)
        settings['input'] = [fn, result]
        for old in (call, success, failure, dict(failure, status='failed')):
            prior = dict(inherited=dict(previous_response_id='resp_old', items=[old]))
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, dict(request, previous_response_id='resp_old'), tool_history=prior,
                                           response_id=reply['id'], prompt_version=version)
        client.with_options.assert_not_called()

    def test_registered_actions_only_publish_current_calls(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        check = dict(id='safe', code='entry', message='confirm')
        computer = dict(type='computer_call', call_id='click', id='cu', status='completed',
                        actions=[dict(type='screenshot')], pending_safety_checks=[check])
        screen = dict(type='computer_call_output', call_id='click', acknowledged_safety_checks=[dict(id='safe')],
                      output=dict(type='computer_screenshot', file_id='file_image'))
        patch = dict(type='apply_patch_call', call_id='patch', id=None, status='completed',
                     operation=dict(type='delete_file', path='{{literal}}'))
        failed = dict(type='apply_patch_call_output', call_id='patch', status='failed', output=None)
        local = dict(type='local_shell_call', call_id='local', id='l', status='completed',
                     action=dict(type='exec', command=['read_record'], env={}))
        legacy = dict(type='local_shell_call_output', id='local', output='history only')
        shell = dict(type='shell_call', call_id='s', action=dict(commands=['read_record']))
        output = dict(type='shell_call_output', call_id='s', output=[
            dict(stdout='old', stderr='', outcome=dict(type='exit',exit_code=0))])
        settings = self.replay_settings(tools=reply['tools'], input=[computer,patch,screen,failed,local,legacy,shell,output])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={},request=settings))
        original = deepcopy(version)
        self.assertEqual(response_client_calls(reply,request=request,prompt_version=version),reply['output'])
        self.assertEqual(version,original)
        for rows in ([computer,dict(screen,acknowledged_safety_checks=[])],
                     [computer,dict(screen,acknowledged_safety_checks=[dict(check,code='other')])],
                     [computer,dict(screen,output=dict(type='computer_screenshot'))],
                     [computer,dict(screen,status='incomplete')], [dict(computer,actions=[]),screen],
                     [patch,dict(output,call_id='patch')], [dict(patch,status='in_progress'),failed],
                     [shell,dict(output,caller=dict(type='program',caller_id='p'))],
                     [patch,failed,dict(shell,call_id='patch'),dict(output,call_id='patch')],
                     [local,dict(legacy,id='other')], [local,legacy,dict(local,id='local2',call_id='l'),
                                                      dict(legacy,id='other',call_id='l')]):
            settings['input'] = rows
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(reply,request=request,prompt_version=version)

    def test_registered_actions_use_original_local_result_and_submitted_shell_shape(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        local = dict(type='local_shell_call', id='l', call_id='c', status='completed',
                     action=dict(type='exec', command=['read_record'], env={}))
        result = dict(type='local_shell_call_output', id='out', output='ok')
        saved = dict(result, call_id='c')
        shell = dict(type='shell_call', call_id='s', action=dict(commands=['read_record']),
                     environment=dict(type='local', skills=[dict(description='read', name='r', path='/r')]))
        output = dict(type='shell_call_output', call_id='s', output=[
            dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])
        settings = self.replay_settings(tools=reply['tools'], input=[local, result, shell, output])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        original = deepcopy(version)

        def read(*records):
            return response_client_calls(reply, request=request, prompt_version=version,
                                         tool_history=dict(referenced_items=list(records)))

        self.assertEqual(read(saved), reply['output'])
        self.assertEqual(version, original)
        for records in ([], [saved, saved], [dict(saved, call_id='other')], [dict(saved, output='changed')]):
            with self.assertRaises(ResponseStreamProtocolError):
                read(*records)
        for changed in (dict(result, call_id=None), dict(result, id='l'), dict(result, call_id='other')):
            settings['input'] = [local, changed]
            with self.assertRaises(ResponseStreamProtocolError):
                read(saved)
        settings['input'] = [shell, dict(output, output=[dict(output['output'][0], created_by='x')])]
        with self.assertRaises(ResponseStreamProtocolError):
            read()

    def test_registered_actions_pin_changes_before_cancel_or_resume(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='shell_call', call_id='s', action=dict(commands=['read_record']))
        out = dict(type='shell_call_output', call_id='s', output=[
            dict(stdout='saved record', stderr='', outcome=dict(type='exit',exit_code=0))])
        settings = self.replay_settings(tools=reply['tools'], input=[call,out])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={},request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError,'before a terminal'):
            read_response_terminal(frames[:3],request=request,cursor=cursor,prompt_version=version)
        auth = dict(scope='actions',key=b'2'*32)
        token = cursor.checkpoint(**auth)
        self.assertNotIn('saved record',token)
        client = Mock()
        out['output'][0]['stdout'] = 'changed'
        restored = ResponseStreamCursor.from_checkpoint(token,response_id=reply['id'],**auth)
        with self.assertRaisesRegex(ResponseStreamProtocolError,'changed on resume'):
            resume_stored_response(client,request,cursor=restored,prompt_version=version)
        self.assertEqual(restored.checkpoint(**auth),token)
        for rows in ([out,call],[call],[call,out,out],[call,dict(out,call_id='other')]):
            settings['input'] = rows
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client,request,response_id=reply['id'],prompt_version=version)
        client.with_options.assert_not_called()

    def test_registered_history_leading_compaction_needs_original(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        seal = dict(type='compaction', id='cmp1', encrypted_content='q4tc1:cmp1:q4t1:opaque')
        source = dict(id='m', type='message', role='user', status='completed',
                      content=[dict(type='input_text', text='query')])
        settings = self.replay_settings(tools=reply['tools'], input=[seal])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        for reference in (False, True):
            settings['input'] = [dict(id=seal['id']) if reference else seal]
            history = dict(referenced_items=[seal]) if reference else None
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, request=request, prompt_version=version, tool_history=history)
            bound = dict(history or {}, sealed_prefix=dict(encrypted_content=seal['encrypted_content'], items=[source]))
            self.assertIs(read_response_resource(reply, request=request, prompt_version=version, tool_history=bound), reply)
            previous = dict(previous_response_id='resp_old')
            prior = dict(inherited=dict(previous, items=[]))
            def check(local):
                return read_response_resource(dict(reply, **previous), request=dict(request, **previous),
                                              prompt_version=version, tool_history=dict(history or {}, **local))
            self.assertTrue(check(dict(bound, **prior)))
            prior['inherited']['items'] = [dict(source, id='earlier')]
            self.assertTrue(check(prior))
            with self.assertRaises(ResponseStreamProtocolError):
                check(dict(bound, **prior))
            bound['sealed_prefix']['encrypted_content'] = 'other'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, request=request, prompt_version=version, tool_history=bound)

    def test_registered_history_keeps_call_constraints(self):
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        literal = dict(type='reasoning', id='rs1', summary=[dict(type='summary_text', text='{{literal}}')])
        seal = dict(type='compaction', encrypted_content='q4tc1:cmp1:q4t1:opaque')
        hosted = [dict(type='file_search_call', id='fs_old', status='completed', queries=['q']),
                  dict(type='web_search_call', id='ws_old', status='failed'),
                  dict(type='code_interpreter_call', id='ci_old', status='completed', container_id='c',
                       code='{{literal}}', outputs=[])]
        for item, extra in ((literal, []), (seal, []), (literal, hosted), (seal, hosted)):
            settings = self.replay_settings(tools=deepcopy(reply['tools']), tool_choice='required',
                                            input=[dict(role='user', content='earlier'), item, *extra])
            version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
            self.assertIs(read_response_resource(reply, request=request, prompt_version=version), reply)
            read_response_terminal(frames, request=request, prompt_version=version)
            self.assertIs(settings['input'][1], item)
            settings['tool_choice'] = 'none'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, request=request, prompt_version=version)
            settings['tool_choice'] = 'required'
            settings['tools'][0]['name'] = 'other'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(frames, request=request, prompt_version=version)
            override = dict(request, tools=reply['tools'])
            self.assertIs(read_response_resource(reply, request=override, prompt_version=version), reply)
        self.assertNotIn('id', seal)

    def test_registered_history_reasoning_cannot_split_parallel_results(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        reason = dict(type='reasoning', id='rs1', summary=[])
        calls = [dict(type='function_call', name='old', call_id=k, arguments='{}') for k in 'ab']
        results = [dict(type='function_call_output', call_id=k, output='done') for k in 'ab']
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        for reference in (False, True):
            opts = dict(request=request, prompt_version=version)
            if reference:
                opts['tool_history'] = dict(referenced_items=[reason])
            for index in (2, 4, 3):
                settings['input'] = calls + results
                settings['input'].insert(index, dict(id=reason['id']) if reference else reason)
                if index == 3:
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(reply, **opts)
                else:
                    self.assertIs(read_response_resource(reply, **opts), reply)

        hosted = dict(type='file_search_call', id='fs_old', status='completed', queries=['q'])
        for separate in (hosted, dict(role='user', content='steering')):
            settings['input'] = [*calls, separate, reason, *results]
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, request=request, prompt_version=version)
        settings['input'] = [*calls, hosted, *results, reason]
        self.assertIs(read_response_resource(reply, request=request, prompt_version=version), reply)
        discovery = [dict(type='tool_search_call', call_id='s', arguments={}), hosted,
                     dict(type='tool_search_output', call_id='s', tools=[])]
        fresh = [calls[1], reason, results[1]]
        previous = dict(previous_response_id='resp_old')
        for batch in (discovery, [hosted, calls[0], results[0]]):
            with self.subTest(batch=batch[0]['type'], source='template'):
                settings['input'] = batch + fresh
                self.assertIs(read_response_resource(reply, request=request, prompt_version=version), reply)
            with self.subTest(batch=batch[0]['type'], source='previous'):
                settings['input'] = fresh
                saved = [dict(row, id=f'item_{i}', status='completed') for i, row in enumerate(batch)]
                history = dict(inherited=dict(previous, items=saved))
                resource = dict(reply, **previous)
                self.assertIs(read_response_resource(resource, request=dict(request, **previous),
                                                     prompt_version=version, tool_history=history), resource)
        # A discovery result only flushes if every synchronous sibling is settled.
        saved = [dict(row, id=f'item_{i}', status='completed') for i, row in
                 enumerate([discovery[0], calls[0], discovery[2]])]
        settings['input'] = [reason]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(resource, request=dict(request, **previous, input=[results[0]]),
                                   prompt_version=version, tool_history=dict(inherited=dict(previous, items=saved)))

    def test_registered_history_before_lookup_and_cancel(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        reason = dict(type='reasoning', id='rs1', summary=[dict(type='summary_text', text='retained')])
        seal = dict(type='compaction', encrypted_content='q4tc1:cmp1:q4t1:opaque')
        search = dict(type='file_search_call', id='fs1', status='completed', queries=['q'])
        settings = self.replay_settings(tools=reply['tools'], input=[dict(role='user', content='query'), reason, seal, search])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor, prompt_version=version)
        auth = dict(scope='history', key=b'2'*32)
        token = cursor.checkpoint(**auth)
        self.assertNotIn('retained', token)
        client = Mock()
        for change in ([seal, reason, search], [dict(reason, summary=[]), seal, search],
                       [reason, seal, dict(search, queries=['other'])],
                       [reason, dict(seal, encrypted_content='q4tc1:cmp1:q4t1:other'), search]):
            edited = deepcopy(version)
            edited['definition']['request']['input'][1:] = change
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                resume_stored_response(client, request, cursor=restored, prompt_version=edited)
            self.assertEqual(restored.checkpoint(**auth), token)
        for malformed in (dict(type='unknown'), dict(search, id='extra', queries=0),
                          dict(reason, tools=[]), dict(reason, id='cmp1'), dict(seal, id='wrong'),
                          dict(reason, summary=[dict(type='input_text', text='wrong')]),
                          dict(type='item_reference', id='unresolved')):
            edited = deepcopy(version)
            edited['definition']['request']['input'][1] = malformed
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=edited)
        client.with_options.assert_not_called()

    def test_registered_selection_retained_responses(self):
        import json
        from pathlib import Path
        evidence = Path(__file__).resolve().parents[2]/'docs/evidence'
        samples = {'access-program-business-20261110': ('explicit', 'implicit', 'standard', 'fallback'),
                   'prompt-cache-business-20261110': ('hit', 'target'),
                   'compaction-business-20261109': ('automatic',)}
        for kind, names in samples.items():
            folder = evidence/('serve-'+kind)
            for name in names:
                with self.subTest(name=name):
                    body = json.loads((folder/(name+'.request.json')).read_bytes())['request']
                    wire = (folder/(name+'.wire')).read_bytes()
                    frames = [json.loads(r[5:]) for r in wire.splitlines() if r.startswith(b'data: {')]
                    result = frames[-1]['response'] if frames else json.loads(wire)
                    self.assertIs(read_response_resource(result, request=body), result)
                    fields = ('prompt_cache_key', 'prompt_cache_retention', 'prompt_cache_options',
                              'context_management', 'access_programs')
                    settings = {k: body.pop(k) for k in fields if k in body}
                    version = dict(id='pmpt_selection', object='prompt.version', version='1',
                                   definition=dict(variables={}, request=settings))
                    body['prompt'] = dict(id=version['id'])
                    for snapshot in [e['response'] for e in frames if 'response' in e] or [result]:
                        snapshot['prompt'] = dict(body['prompt'], version='1')
                    self.assertIs(read_response_resource(result, request=body, prompt_version=version), result)
                    if frames:
                        read_response_terminal(frames, request=body, prompt_version=version)
                    if name in ('explicit', 'hit'):
                        fields = (('access_programs', 'q4t_access_program'),) if name == 'explicit' else (
                            ('prompt_cache_key',), ('prompt_cache_retention',), ('prompt_cache_options',))
                        for omitted in fields:
                            other = {k: v for k, v in result.items() if k != 'created_at' and k not in omitted}
                            with self.assertRaises(ResponseStreamProtocolError):
                                read_response_resource(other, request=body, prompt_version=version)
                    if name == 'implicit':
                        settings['access_programs'] = dict(cyber='standard')
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'access selection'):
                            read_response_resource(result, request=body, prompt_version=version)
                        override = dict(body, access_programs={})
                        self.assertIs(read_response_resource(result, request=override, prompt_version=version), result)
                        missing = dict(result, model_extra=dict(q4t_access_program=result['q4t_access_program']))
                        del missing['q4t_access_program']
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'access selection'):
                            read_response_resource(missing, request=override, prompt_version=version)
                    if name == 'standard':
                        # No operator policy is required for an explicit standard selection.
                        del result['q4t_access_program']
                        self.assertIs(read_response_resource(result, request=body, prompt_version=version), result)

    def test_registered_selection_partial_progress(self):
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        first = frames[0]
        resource = first['response']
        cursor = ResponseStreamCursor()
        minimal = {k: resource[k] for k in ('id', 'status')}
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([dict(first, response=minimal)], request=request, cursor=cursor,
                                   prompt_version=version)
        self.assertEqual(cursor.response_id, reply['id'])
        cursor = ResponseStreamCursor()
        projected = dict(minimal, access_programs=dict(cyber='daybreak_blue'),
                         q4t_access_program=dict(authority='q4t-local', treatment='operator_system_instructions',
                                                 backend_model=reply['model'], policy_sha256='a'*64))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'access selection'):
            read_response_terminal([dict(first, response=projected)], request=request, cursor=cursor,
                                   prompt_version=version)
        self.assertIsNone(cursor.response_id)

    def test_registered_selection_resume_and_cancel(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        for frame in frames:
            if 'response' in frame:
                frame['response'].update(prompt_cache_key='my-key', prompt_cache_retention='in-memory',
                                         prompt_cache_options=dict(mode='implicit', ttl='30m'),
                                         access_programs=dict(cyber='standard'))
        settings = self.replay_settings(tools=reply['tools'], prompt_cache_key='my-key',
                                        prompt_cache_retention='in_memory', access_programs=dict(cyber='standard'),
                                        context_management=[dict(type='compaction', compact_threshold=128)])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor, prompt_version=version)
        auth = dict(scope='test', key=b'y'*32)
        token = cursor.checkpoint(**auth)
        self.assertNotIn('my-key', token)
        client = Mock()
        for change in (dict(prompt_cache_key='new'), dict(prompt_cache_retention='24h'),
                       dict(access_programs={}), dict(context_management=[dict(type='compaction')])):
            edited = deepcopy(version)
            edited['definition']['request'].update(change)
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                resume_stored_response(client, request, cursor=restored, prompt_version=edited)
            self.assertEqual(restored.checkpoint(**auth), token)
        for invalid in (dict(prompt_cache_key=2), dict(prompt_cache_retention='30m'), dict(access_programs=None),
                        dict(access_programs=dict(cyber=None)), dict(context_management={}),
                        dict(context_management=[dict(type='compaction', compact_threshold=2147483648)])):
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, dict(request, **invalid), response_id=reply['id'], prompt_version=version)
        client.with_options.assert_not_called()

        def cancel(*args, **kwargs):
            settings['prompt_cache_key'] = 'other'
            return dict(reply, prompt_cache_key='other')

        get = client.with_options.return_value.responses.cancel
        get.side_effect = cancel
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache key'):
            cancel_background_response(client, request, response_id=reply['id'], prompt_version=version)
        get.assert_called_once_with(reply['id'])

    def test_registered_moderation_prewarm_with_reasoning(self):
        frames = self.frames()
        reply = frames[-1]['response']
        for frame in frames:
            if 'response' in frame:
                frame['response']['prompt_cache_options'] = dict(mode='implicit', ttl='30m')
                frame['response']['prompt_cache_retention'] = 'in_memory'
        request = dict(prompt=dict(id=reply['prompt']['id']), tools=reply['tools'],
                       background=True, stream=True, moderation=None)
        history = [dict(role='user', content='query'),
                   dict(type='reasoning', id='rs_a', summary=[],
                        content=[dict(type='reasoning_text', text='read')]),
                   dict(role='assistant', content='ok')]
        settings = self.replay_settings(input=history, prompt_cache_options=dict(prewarm=True))
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        override = dict(request, prompt_cache_options={})
        self.assertIs(read_response_resource(reply, request=override, prompt_version=version), reply)
        read_response_terminal(frames, request=override, prompt_version=version)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prewarm'):
            read_response_resource(reply, request=request, prompt_version=version)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prewarm'):
            read_response_terminal(frames, request=request, prompt_version=version)

    def test_registered_moderation_retained_receipts(self):
        import json
        from pathlib import Path
        folder = Path(__file__).resolve().parents[2]/'docs/evidence/serve-moderation-business-20261110'
        for name in ('tool', 'input_block', 'output_block', 'score', 'score-failure', 'prewarm'):
            body = json.loads((folder/(name+'.request.json')).read_bytes())['request']
            wire = (folder/(name+'.wire')).read_bytes()
            result = (json.loads(wire) if wire.startswith(b'{') else
                      [event['response'] for r in wire.splitlines()
                       if r.startswith(b'data: {') and 'response' in (event := json.loads(r[5:]))][-1])
            self.assertIs(read_response_resource(result, request=body), result)
            # Keep the recorded reports and cost. Move only the request policy.
            settings = {k: body.pop(k) for k in ('moderation', 'prompt_cache_options') if k in body}
            version = dict(id='pmpt_review', object='prompt.version', version='1',
                           definition=dict(variables={}, request=settings))
            body['prompt'] = dict(id=version['id'])
            result['prompt'] = dict(body['prompt'], version=version['version'])
            self.assertIs(read_response_resource(result, request=body, prompt_version=version), result)
            for key in ('moderation', 'q4t_moderation_usage'):
                other = result.copy()
                del other[key]
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(other, request=body, prompt_version=version)
            if name == 'score':
                other = dict(result, prompt_cache_options=dict(mode='explicit', ttl='12h'))
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(other, request=body, prompt_version=version)
                del other['prompt_cache_options']
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(other, request=body, prompt_version=version)
            if name == 'prewarm':
                for cache in ({}, dict(mode='explicit', ttl='12h', prewarm=True)):
                    other = dict(result, prompt_cache_options=cache)
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(other, request=body, prompt_version=version)
                bare = dict(result)
                del bare['moderation'], bare['q4t_moderation_usage']
                disabled = dict(body, moderation=None)
                self.assertIs(read_response_resource(bare, request=disabled, prompt_version=version), bare)
                usage = bare['usage']
                bare['usage'] = dict(usage, output_tokens=1, total_tokens=usage['total_tokens']+1)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'prewarm'):
                    read_response_resource(bare, request=disabled, prompt_version=version)
                bare.update(status='incomplete', completed_at=None,
                            incomplete_details=dict(reason='max_output_tokens'))
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'prewarm'):
                    read_response_resource(bare, request=disabled, prompt_version=version)

    def test_registered_moderation_binds_before_resume_and_cancel(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        settings = self.replay_settings(tools=reply['tools'], moderation=dict(model='local'))
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor, prompt_version=version)
        auth = dict(scope='fixture', key=bytes(32))
        token = cursor.checkpoint(**auth)
        client = Mock()
        for change in (dict(moderation=None), dict(moderation=dict(model='other')),
                       dict(moderation=dict(model='local', policy=dict(output=dict(mode='block')))),
                       dict(prompt_cache_options=dict(prewarm=True))):
            edited = deepcopy(version)
            edited['definition']['request'].update(change)
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                resume_stored_response(client, request, cursor=restored, prompt_version=edited)
            self.assertEqual(restored.checkpoint(**auth), token)
        for change in (dict(moderation={}), dict(moderation=dict(model='local', policy=dict(input={}))),
                       dict(prompt_cache_options=dict(prewarm=None))):
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, dict(request, **change), response_id=reply['id'], prompt_version=version)
        client.with_options.assert_not_called()

        def cancel(*args, **kwargs):
            settings['moderation'] = None
            return reply

        send = client.with_options.return_value.responses.cancel
        send.side_effect = cancel
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing requested moderation'):
            cancel_background_response(client, request, response_id=reply['id'], prompt_version=version)
        send.assert_called_once_with(reply['id'])

    def test_registered_generation_binds_cursor_before_lookup(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        settings = self.replay_settings(model=reply['model'], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, prompt_version=version, cursor=cursor)
        secret = dict(scope='test', key=b'x'*32)
        token = cursor.checkpoint(**secret)
        self.assertNotIn(reply['model'], token)
        original = deepcopy(version)
        client = Mock()
        for change in (dict(max_output_tokens=193), dict(temperature=1), dict(model='other'),
                       dict(instructions='other'), dict(top_p=.5), dict(reasoning=dict(effort='max')),
                       dict(truncation='auto'), dict(input='other')):
            edited = deepcopy(version)
            edited['definition']['request'].update(change)
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **secret)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                resume_stored_response(client, request, cursor=restored, prompt_version=edited)
            self.assertEqual(restored.checkpoint(**secret), token)
        client.with_options.assert_not_called()
        self.assertIs(read_response_terminal(frames[3:], request=request, cursor=cursor, prompt_version=version), reply)
        self.assertEqual(version, original)
        self.assertNotIn('model', request)

    def test_registered_generation_template_binding(self):
        from unittest.mock import Mock
        prompt = dict(id='p', version='1')
        request = dict(prompt=prompt, input='ok', tools=[], background=True, instructions=None)
        reply = dict(prompt=prompt, id='resp_docs', object='response', status='completed',
                     background=True, tools=[], instructions=None, output=[])
        version = dict(prompt, object='prompt.version')
        client = Mock()

        def check(source, ok=False, **variables):
            prompt['variables'] = variables
            version['definition'] = source
            before = deepcopy([request, reply, version])
            if ok:
                self.assertIs(read_response_resource(reply, request=request, prompt_version=version), reply)
            else:
                with self.subTest(case=str(source)[:160]):
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(reply, request=request, prompt_version=version)
                    for method in (retrieve_stored_response, cancel_background_response):
                        with self.assertRaises(ResponseStreamProtocolError):
                            method(client, request, response_id=reply['id'], prompt_version=version)
                    self.assertEqual(client.mock_calls, [])
            self.assertEqual([request, reply, version], before)

        for source in (dict(request={}, variables={}, extra=1), dict(request={}, variables=None),
                       dict(api=None, request={}, variables={})):
            check(source)
        for settings in (dict(stream=False), dict(store=None), dict(previous_response_id='r'),
                         dict(input='{{bad}}'), dict(instructions='{{bad}}'), dict(input='{{bad')):
            check(dict(request=settings, variables={}))
        check(dict(request=dict(input=None, instructions=None), variables={}), True)
        check(dict(request=dict(top_logprobs=0)), True, x='historical')
        part = dict(type='input_text', text='{{a}}')
        boundary = dict(mode='explicit', ttl='30m')
        values = dict(a=dict(part, text='{{literal}}'), b='你好',
                      image=dict(type='input_image', detail='auto', file_id='file_123'),
                      file=dict(type='input_file', file_id='file_456'))
        kinds = dict(a='input_text', b='string', image='input_image', file='input_file')
        row = dict(role='user', content=[dict(part, prompt_cache_breakpoint=boundary),
                                         dict(part, text='{{ b }}{{image}}{{file}}')])
        source = dict(request=dict(input=[row], instructions='{{ b }}'), variables=kinds)
        check(source, True, **values)
        for key, change in [('image', dict(image_url='https://example.org/a')),
                            ('file', dict(file_id=None)), ('a', dict(extra=None)),
                            ('a', dict(prompt_cache_breakpoint=dict(boundary, ttl='12h')))]:
            check(source, **{**values, key:dict(values[key], **change)})
        check(dict(source, request=dict(source['request'], instructions='{{image}}')), **values)
        check(dict(source, request=dict(input='{{ a }}{{ b }}{{image}}')), **values)
        check(dict(request=dict(input='{{\tb}}'), variables=dict(b='string')), b='ok')
        check(dict(request=dict(input='{{b}}'*1024), variables=dict(b='string')), True, b='')
        check(dict(request=dict(input='{{b}}'*1025), variables=dict(b='string')), b='')
        out = dict(type='output_text', text='你{{literal}}', annotations=[])
        assistant = dict(id='msg_1', type='message', status='completed', role='assistant', content=[out])
        check(dict(request=dict(input=[assistant]), variables={}), True)
        check(dict(request=dict(input=[assistant]), variables={'literal':'string'}), literal='unscanned')
        link = dict(type='url_citation', title='', url='https://example.org', start_index=0.0, end_index=1.0)
        path = dict(type='file_path', file_id='file_1', index=1.0)
        for annotation, valid in ((path, True), (link, True), (dict(path, index=True), False),
                                  (dict(path, index=0.5), False), (dict(link, start_index=1.0), False),
                                  (dict(link, end_index=2.0), False)):
            item = dict(assistant, content=[dict(out, text='你', annotations=[annotation])])
            check(dict(request=dict(input=[item]), variables={}), valid)
        self.assertIs(type(path['index']), float)
        ref = dict(type='file_path', file_id='file_1', index=len(out['text']) + 1)
        for invalid in (dict(role='user', phase='final_answer', content='text'),
                        dict(role='assistant', content=None), dict(role='system', type=None, content='x'),
                        dict(role='tool', content='x'), dict(role='user', content=[dict(part, text='x', extra=1)]),
                        dict(role='user', content=[dict(part, text='x', prompt_cache_breakpoint=None)]),
                        dict(assistant, content=[out, dict(part, text='x')]),
                        dict(assistant, content=[dict(out, annotations=[ref])])):
            check(dict(request=dict(input=[invalid]), variables={}))

    def test_registered_generation_override_checks_original_limits(self):
        ref = dict(id='p', version='1')
        request = dict(prompt=ref, input='ok', tools=[], top_logprobs=None, include=None,
                       parallel_tool_calls=True, max_tool_calls=None)
        reply = dict(prompt=ref, id='resp_docs', object='response', status='completed',
                     tools=[], output=[], top_logprobs=0, parallel_tool_calls=True, max_tool_calls=None)
        version = dict(ref, object='prompt.version', definition=dict(variables={}, request={}))
        for name, bad, good in [('include', ['unregistered'], ['web_search_call.results']),
                                ('top_logprobs', 21, 20), ('parallel_tool_calls', 1, False),
                                ('max_tool_calls', 0, 2147483647)]:
            with self.subTest(option=name):
                settings = version['definition']['request'] = {name: good}
                self.assertIs(read_response_resource(reply, request=request, prompt_version=version), reply)
                settings[name] = bad
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(reply, request=request, prompt_version=version)

    def test_retained_message_history(self):
        from unittest.mock import Mock
        reply = dict(id='resp_docs', object='response', status='completed', background=True, tools=[], output=[])
        image = dict(type='input_image', detail='auto', image_url='https://example.org/pic')
        text = dict(type='input_text', text='read')
        file = dict(type='input_file', file_id='file_1')
        ref = dict(type='file_path', file_id='file_2', index=1)
        output = dict(type='output_text', text='你', annotations=[ref])
        source = dict(type='message', id='msg', status='completed', role='user', content=[text])
        agent = dict(agent_name='root/reader')
        assistant = dict(source, role='assistant', content=[output])
        score = dict(bytes=[1], token='x', logprob=Decimal('-0.250000000000000000000000000001'),
                     top_logprobs=[])
        row = dict(assistant, content=[dict(output, logprobs=[score])])
        seal = dict(type='compaction', id='c', encrypted_content='q4tc1:c:q4t1:opaque')
        accepted = [source, assistant, dict(source, content=[image, file]), row,
                    dict(assistant, phase='final_answer'), dict(assistant, agent=agent)]
        bad = [dict(source, content=None), dict(source, role=None), dict(source, role='tool'),
               dict(source, type=None), dict(source, phase='final_answer'), dict(source, extra='x'),
               dict(source, status=None), dict(source, content=[dict(image, file_id='file_x')]),
               dict(source, content=[dict(file, file_id=None)]), dict(source, content=[output]),
               dict(assistant, content=[dict(output, annotations=[dict(ref, index=2)])]),
               dict(assistant, content=[text, output]), dict(assistant, agent=dict(other=True)),
               dict(assistant, content=[dict(type='output_text', text='x', logprobs=[dict(logprob=-0.25)])]),
               dict(assistant, content=[dict(output, logprobs=[dict(logprob=-0.25)])]),
               dict(assistant, content=[dict(output, annotations=[dict(ref, index=Decimal('1.000000000001'))])]),
               dict(assistant, content=[dict(output, logprobs=[dict(score, logprob=Decimal('1e-500'))])])]
        for value in (Decimal('-0e-400'), Decimal('-5e-324'), Decimal('-1e-400'), -(10**400)):
            dest = accepted if value == 0 or value == Decimal('-5e-324') else bad
            candidate = dict(bytes=[1], token='x', logprob=value)
            for entry in (dict(score, logprob=value), dict(score, top_logprobs=[candidate])):
                dest.append(dict(assistant, content=[dict(output, logprobs=[entry])]))
        for name in ('role', 'content', 'status', 'type'):
            bad.append({k:v for k,v in source.items() if k != name})
        masked = dict(source, content=[dict(image, image_url=None)])
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=ReceiptLookupTests.receipt)))
        for path in ('reference', 'previous_response_id', 'conversation', 'seal'):
            items = []
            request = dict(background=True, tools=[], input='read')
            response = dict(reply)
            if path == 'reference':
                request['input'] = [dict(id='msg')]
                history = dict(referenced_items=items)
            elif path == 'seal':
                request['input'] = [seal]
                history = dict(sealed_prefix=dict(encrypted_content=seal['encrypted_content'], items=items))
            else:
                request[path] = 'old'
                response[path] = dict(id='old') if path == 'conversation' else 'old'
                history = dict(inherited={path:'old', 'items':items})
            opts = dict(request=request, tool_history=history)
            if path in ('previous_response_id', 'conversation'):
                sealed = dict(history, sealed_prefix=dict(encrypted_content=seal['encrypted_content'],
                                                           items=[source]))
                items[:] = [seal]
                self.assertIs(read_response_resource(response, request=request, tool_history=sealed), response)
                for wrong in (dict(seal, id=None), dict(seal, id='other'),
                              dict(seal, encrypted_content='other')):
                    items[:] = [wrong]
                    sealed['sealed_prefix']['encrypted_content'] = wrong['encrypted_content']
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(response, request=request, tool_history=sealed)
                    items[:] = [source, wrong]
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(response, **opts)
                items[:] = [source, seal]
                self.assertIs(read_response_resource(response, **opts), response)
                items[:] = [dict(type='reasoning', summary=[], encrypted_content='q4t1:next')]
                sealed['sealed_prefix']['encrypted_content'] = 'q4t1:next'
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(response, request=request, tool_history=sealed)
                items[0]['id'] = 'next'
                self.assertIs(read_response_resource(response, request=request, tool_history=sealed), response)
                items.clear()
            for malformed in ([source, []] if path == 'reference' else [source]):
                broken = deepcopy(history)
                if path == 'reference':
                    broken['referenced_items'] = malformed
                else:
                    broken['sealed_prefix' if path == 'seal' else 'inherited']['items'] = malformed
                client = Mock()
                for method, flags in ((retrieve_stored_response, dict(response_id=reply['id'])),
                                      (recover_stored_response, lookup)):
                    with self.assertRaises(ResponseStreamProtocolError):
                        method(client, request, tool_history=broken, **flags)
                self.assertEqual(client.mock_calls, [])
            for item in accepted + ([masked] if path != 'reference' else []):
                items[:] = [item]
                original = deepcopy(opts)
                with self.subTest(path=path, item=item):
                    self.assertIs(read_response_resource(response, **opts), response)
                    self.assertEqual(opts, original)
            for item in bad + ([masked] if path == 'reference' else []):
                items[:] = [item]
                original = deepcopy(opts)
                with self.subTest(path=path, item=item):
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(response, **opts)
                    client = Mock()
                    for method, flags in ((retrieve_stored_response, dict(response_id=reply['id'])),
                                          (cancel_background_response, dict(response_id=reply['id'])),
                                          (recover_stored_response, lookup)):
                        with self.assertRaises(ResponseStreamProtocolError):
                            method(client, beta=True, multi_agent=True, **flags, **opts)
                    self.assertEqual(client.mock_calls, [])
                    self.assertEqual(opts, original)

        for inherited in (False, True):
            seal = dict(type='compaction', encrypted_content='q4tc1:msg:q4t1:opaque')
            request = dict(background=True, tools=[], input=[dict(id='msg'), seal])
            history = dict(referenced_items=[source])
            response = dict(reply)
            if inherited:
                request.update(input=[seal], previous_response_id='resp_prior')
                response['previous_response_id'] = 'resp_prior'
                history = dict(inherited=dict(previous_response_id='resp_prior', items=[source]))
            opts = dict(request=request, tool_history=history)
            with self.subTest(inherited=inherited):
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(response, **opts)
                client = Mock()
                with self.assertRaises(ResponseStreamProtocolError):
                    retrieve_stored_response(client, response_id=reply['id'], **opts)
                self.assertEqual(client.mock_calls, [])
                seal['encrypted_content'] = 'q4tc1:other:q4t1:opaque'
                self.assertIs(read_response_resource(response, **opts), response)

    def test_retained_message_tool_and_resume(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        original = dict(type='message', id='msg', role='user', status='completed',
                        content=[dict(type='input_image', detail='auto', image_url='https://example.org/docs')])
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True, input='go')
        settings = self.replay_settings(tools=reply['tools'], input=[dict(id='msg')])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        opts = dict(request=request, prompt_version=version, tool_history=dict(referenced_items=[original]))
        self.assertEqual(response_client_calls(reply, **opts), reply['output'])
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, **opts)
        auth = dict(scope='retained', key=b'x'*32)
        token = cursor.checkpoint(**auth)
        part = original['content'][0]
        url, part['image_url'] = part['image_url'], None
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, **opts)
        client = Mock()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
            resume_stored_response(client, cursor=cursor, **opts)
        self.assertEqual(client.mock_calls, [])
        self.assertEqual(cursor.checkpoint(**auth), token)
        part['image_url'] = url
        self.assertIs(read_response_terminal(frames[3:], cursor=cursor, **opts), reply)

    def test_retained_tool_media_before_delivery_and_recovery(self):
        from unittest.mock import Mock

        reply = dict(object='response', id='resp_a', status='completed', output=[], background=True)
        image = dict(type='input_image', detail='auto', file_id='file_a')
        file = dict(type='input_file', file_data='YQ==')
        shot = dict(type='computer_screenshot')
        for where in ('reference', 'previous_response_id', 'conversation', 'sealed'):
            body = dict(input='query', tools=[], background=True)
            result = dict(id='out_a', call_id='old', status='completed')
            response = dict(reply)
            if where == 'reference':
                body['input'] = [dict(type='item_reference', id=result['id'])]
                history = dict(referenced_items=[result])
            elif where == 'sealed':
                seal = 'q4tc1:cmp_a:q4t1:fixture'
                body['input'] = [dict(type='compaction', id='cmp_a', encrypted_content=seal)]
                history = dict(sealed_prefix=dict(encrypted_content=seal, items=[result]))
            else:
                body[where] = 'prior'
                response[where] = dict(id='prior') if where == 'conversation' else 'prior'
                history = dict(inherited={where:'prior', 'items':[result]})
            opts = dict(tool_history=history)
            for kind in ('function_call_output', 'custom_tool_call_output', 'computer_call_output'):
                result['type'] = kind
                if where == 'conversation' and kind == 'custom_tool_call_output':
                    result.pop('status')
                else:
                    result['status'] = 'completed'
                if kind == 'computer_call_output':
                    valid = [shot, dict(shot, file_id='file_a'), dict(shot, image_url='AQ==')]
                    broken = [dict(shot, file_id='file_a', image_url='AQ=='), dict(shot, image_url=None),
                              dict(shot, image_url='AB=='), dict(shot, file_id='a/b')]
                else:
                    valid = [[image, file], [], '{"type":"input_image","image_url":null}']
                    broken = [[dict(image, image_url='AQ==')], [dict(image, file_id=None, image_url=None)],
                              [image, dict(file, file_id='file_a')], [dict(image, detail=None)], [None], None]
                    optional = [dict(type='input_image', file_id='file_a'), dict(file, filename=None)]
                    (valid if kind == 'function_call_output' else broken).append(optional)
                for value in valid:
                    result['output'] = value
                    self.assertIs(read_response_resource(response, request=body, **opts), response)
                for value in broken:
                    result['output'] = value
                    original = deepcopy((body, opts))
                    with self.subTest(where=where, kind=kind, value=value):
                        with self.assertRaises(ResponseStreamProtocolError):
                            response_client_calls(response, request=body, **opts)
                        for beta in (False, True):
                            client = Mock()
                            for fn in (retrieve_stored_response, cancel_background_response):
                                with self.assertRaises(ResponseStreamProtocolError):
                                    fn(client, body, response_id=reply['id'], beta=beta, **opts)
                            cursor = ResponseStreamCursor(reply['id'], 2)
                            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool result'):
                                resume_stored_response(client, dict(body, stream=True), cursor=cursor,
                                                       beta=beta, **opts)
                            self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
                            self.assertEqual(client.mock_calls, [])
                        self.assertEqual((body, opts), original)
        for value in (shot, dict(shot, image_url='AB=='), dict(shot, file_id='a', image_url='AQ==')):
            client = Mock()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'screenshot'):
                retrieve_stored_response(client, dict(input=[dict(result, output=value)]), response_id=reply['id'])
            self.assertEqual(client.mock_calls, [])

    def test_result_event_media_before_eof_lookup(self):
        from unittest.mock import Mock

        image = dict(type='input_image', detail='low', image_url='AQ==', file_id='a')
        shot = dict(type='computer_screenshot')
        field = 'computer_call_output.output.image_url'
        for kind, value, include in (
                ('function_call_output', [image], []),
                ('custom_tool_call_output', [image], []),
                ('computer_call_output', dict(shot, file_id='a', image_url='AQ=='), [field]),
                ('computer_call_output', dict(shot, image_url='AQ=='), []),
                ('computer_call_output', shot, [field])):
            row = dict(type=kind, call_id='old', id='out', status='completed', output=value)
            for suffix in ('added', 'done'):
                event = dict(type='response.output_item.'+suffix, output_index=0, item=row, sequence_number=3)
                cursor, lookup = ResponseStreamCursor('resp_a', 2), Mock()
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool result'):
                    read_response_terminal([event], cursor=cursor, request=dict(input='go', stream=True),
                                           retrieval_include=include, retrieve_stored=lookup)
                self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
                lookup.assert_not_called()

    def test_final_result_event_requires_output_before_eof_lookup(self):
        from unittest.mock import Mock

        for kind in ('function_call_output', 'custom_tool_call_output', 'computer_call_output'):
            for suffix, status in [('added', 'completed'), ('done', 'completed'), ('done', None)]:
                with self.subTest(kind=kind, event=suffix, status=status):
                    row = dict(type=kind, call_id='old', id='out')
                    if status:
                        row['status'] = status
                    event = dict(type='response.output_item.'+suffix, output_index=0,
                                 item=row, sequence_number=3)
                    cursor = ResponseStreamCursor('resp_a', 2)
                    lookup = Mock(side_effect=AssertionError('Unexpected fallback lookup'))
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing tool result output'):
                        read_response_terminal([event], cursor=cursor, request=dict(input='go', stream=True),
                                               retrieve_stored=lookup)
                    self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
                    lookup.assert_not_called()
            row = dict(type=kind, call_id='old', id='out', status='in_progress')
            pending = dict(type='response.output_item.added', output_index=0, item=row, sequence_number=3)
            cursor = ResponseStreamCursor('resp_a', 2)
            lookup = Mock(side_effect=TimeoutError('pending lookup'))
            with self.assertRaisesRegex(TimeoutError, 'pending lookup'):
                read_response_terminal([pending], cursor=cursor, request=dict(input='go', stream=True),
                                       retrieve_stored=lookup)
            lookup.assert_called_once()
            self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_terminal_tool_media_before_dispatch(self):
        tool = dict(type='function_call', id='fc_a', call_id='new', name='read', arguments='{}', status='completed')
        body = dict(input='q', tools=[dict(type='function', name='read')], previous_response_id='prev')
        for kind in ('function_call_output', 'custom_tool_call_output'):
            for status in ('completed', 'failed', 'incomplete', 'cancelled'):
                row = dict(type=kind, id='out_a', call_id='old', status='completed')
                reply = dict(object='response', id='resp_a', status=status, previous_response_id='prev',
                             output=[row, tool] if status == 'completed' else [row])
                image = dict(type='input_image', detail='auto', file_id='file_a')
                row['output'] = [image]
                if status == 'completed':
                    self.assertEqual(response_client_calls(reply, request=body), [tool])
                else:
                    self.assertIs(read_response_resource(reply, request=body), reply)
                for bad in (dict(image, image_url='AQ=='), dict(image, file_id=None, image_url=None),
                            dict(type='input_file', file_id='file_a', file_data='YQ==')):
                    row['output'] = [bad]
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool result'):
                        read_response_resource(reply, request=body)
                    if status == 'completed':
                        cursor = ResponseStreamCursor('resp_a', 2)
                        event = dict(type='response.completed', response=reply, sequence_number=3)
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool result'):
                            read_response_terminal([event], request=dict(body, stream=True), cursor=cursor)
                        self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_submitted_tool_media_before_delivery_or_sdk(self):
        from unittest.mock import Mock

        reply = dict(id='resp_a', object='response', status='completed', output=[],
                     previous_response_id='resp_prev', background=True, tools=[])
        image = dict(type='input_image', detail='low', file_id='file_a')
        file = dict(type='input_file', file_data='YQ==')
        for kind in ('function_call_output', 'custom_tool_call_output'):
            item = dict(type=kind, call_id='c')
            body = dict(previous_response_id='resp_prev', tools=[], background=True, input=[item])
            for output in ('{"type":"input_image","image_url":null}', [image, file], []):
                item['output'] = output
                self.assertIs(read_response_resource(reply, request=body), reply)
            optional = [dict(type='input_image', file_id='file_a'),
                        dict(file, filename=None, file_url=None),
                        dict(type='input_text', text='ok', prompt_cache_breakpoint=None)]
            invalid = [[dict(image, detail=None)], [dict(image, file_id=None)],
                       [dict(image, image_url='AQ==')], [dict(file, file_id='f')],
                       [dict(file, file_data=None)], [dict(file, detail=None)],
                       [image, dict(image, file_id=None, image_url='AB==')], None]
            if kind == 'function_call_output':
                item['output'] = tuple(optional)
                self.assertIs(read_response_resource(reply, request=body), reply)
            else:
                invalid.extend([[part] for part in optional])
            for output in invalid:
                item['output'] = output
                before = deepcopy(body)
                with self.subTest(kind=kind, output=output):
                    for read in (read_response_resource, response_client_calls):
                        with self.assertRaises(ResponseStreamProtocolError):
                            read(reply, request=body)
                    for beta in (False, True):
                        client = Mock()
                        for fn in (retrieve_stored_response, cancel_background_response):
                            with self.assertRaises(ResponseStreamProtocolError):
                                fn(client, body, response_id=reply['id'], beta=beta)
                        cursor = ResponseStreamCursor(reply['id'], 2)
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid tool result content'):
                            resume_stored_response(client, dict(body, stream=True), cursor=cursor, beta=beta)
                        self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
                        self.assertEqual(client.mock_calls, [])
                    self.assertEqual(body, before)

    def test_submitted_message_sources(self):
        from unittest.mock import Mock
        request = dict(background=True, tools=[])
        reply = dict(id='resp_docs', object='response', status='completed', background=True, tools=[], output=[])
        image = dict(type='input_image', detail='auto', image_url='https://example.org/img')
        file = dict(type='input_file', file_id='file_1')
        marker = dict(mode='explicit', ttl='30m')
        text = dict(type='input_text', text='{{literal}}', prompt_cache_breakpoint=marker)
        ref = dict(type='file_path', file_id='file_1', index=1.0)
        output = dict(type='output_text', text='你', annotations=[ref])
        assistant = dict(type='message', role='assistant', status='completed', id='a', content=[output])
        user = dict(role='user', content='ok')
        accepted = [user, dict(user, content=[]), dict(role='developer', content=(text, image, file)),
                    dict(type='message', role='user', content=[text], status='completed'),
                    dict(role='system', content='literal {{raw}}', phase=None),
                    dict(role='assistant', content=[dict(image, image_url=None, file_id='file_2')]),
                    dict(assistant, content=[file]), dict(assistant, phase='commentary')]
        rejected = [dict(user, content=None), dict(user, phase='commentary'), dict(user, id=None),
                    dict(user, status=None), dict(user, type=None), dict(user, type='not_message'),
                    dict(user, other='ignored'),
                    dict(role='system'), dict(role='tool', content='not a result'),
                    dict(type='message', id='a', role='user', content='hello'),
                    dict(type='message', id='a', role='user', status='completed',
                         content=[dict(type='input_image', file_id='file_A')]),
                    dict(assistant, content=[output, text]), dict(assistant, id=''),
                    dict(assistant, content=[dict(output, annotations=[dict(ref, index=2)])])]
        for part in (dict(text, extra=False), dict(text, prompt_cache_breakpoint=None),
                     dict(image, file_id='file_1'), dict(image, image_url=None),
                     dict(file, file_id=None), dict(file, file_data='YQ=='), output):
            rejected.append(dict(user, content=[part]))
        for items in (None, user, [None], [{}], [assistant, assistant], [dict(assistant, id='bad id')], [user]*4097):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, request=dict(request, input=items))
        ref = dict(id='p', version='1')
        version = dict(ref, object='prompt.version', definition=dict(request=dict(input='prefix'), variables={}))
        self.assertIsNotNone(read_response_resource(dict(reply, prompt=ref),
            request=dict(request, input=None, prompt=ref), prompt_version=version))
        for row in accepted:
            request['input'] = [row]
            original = deepcopy(request)
            self.assertIs(read_response_resource(reply, request=request), reply)
            self.assertEqual(request, original)
        for row in rejected:
            with self.subTest(row=row):
                request['input'] = [row]
                original = deepcopy(request)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(reply, request=request)
                for method in (retrieve_stored_response, cancel_background_response):
                    client = Mock()
                    with self.assertRaises(ResponseStreamProtocolError):
                        method(client, request, response_id=reply['id'])
                    self.assertEqual(client.mock_calls, [])
                self.assertEqual(request, original)

        reasoning = dict(type='reasoning', id='a', summary=[])
        seal = dict(type='compaction', encrypted_content='q4tc1:a:q4t1:opaque')
        distinct = dict(seal, encrypted_content='q4tc1:c:q4t1:opaque')
        original = dict(request, input=[assistant, dict(reasoning, id='b'), distinct])
        self.assertIs(read_response_resource(reply, request=original), reply)
        version['definition']['request']['input'] = [assistant]
        for items, options in (([assistant, reasoning], {}), ([reasoning, assistant], {}),
                               ([assistant, dict(id='a')], {}), ([assistant], dict(prompt_version=version)),
                               ([assistant, seal], {}), ([seal, assistant], {}),
                               ([seal], dict(prompt_version=version))):
            original = dict(request, input=items)
            if options:
                original['prompt'] = ref
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'message'):
                read_response_resource(dict(reply, prompt=original.get('prompt')), request=original, **options)
            client = Mock()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'message'):
                retrieve_stored_response(client, original, response_id=reply['id'], **options)
            self.assertEqual(client.mock_calls, [])

    def test_submitted_message_selector(self):
        from unittest.mock import Mock
        parts = [dict(type='output_text', text='794', annotations=[])]
        child = dict(type='message', id='child', role='assistant', agent=dict(agent_name='root/reader'),
                     status='completed', content=parts)
        request = dict(background=True, stream=True, input=[child])
        cursor = ResponseStreamCursor('resp_docs')
        lookup = dict(key='key', capabilities=dict(responses=dict(creation_receipt=ReceiptLookupTests.receipt)))
        for method, opts in ((retrieve_stored_response, dict(response_id='resp_docs')),
                             (recover_stored_response, lookup), (resume_stored_response, dict(cursor=cursor)),
                             (cancel_background_response, dict(response_id='resp_docs'))):
            client = Mock()
            client.with_options.side_effect = RuntimeError('reached SDK')
            for beta in (False, True):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'selector'):
                    method(client, request, beta=beta, **opts)
            self.assertEqual(client.mock_calls, [])
            with self.assertRaisesRegex(RuntimeError, 'reached SDK'):
                method(client, request, multi_agent=True, **opts)
            client.with_options.assert_called_once()
        self.assertIsNone(cursor.sequence_number)

    def test_submitted_message_tool_and_resume(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        row = dict(role='user', content='{{literal}}')
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True, input=[row])
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        options = dict(request=request, prompt_version=version)
        self.assertEqual(response_client_calls(reply, **options), reply['output'])
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, **options)
        auth = dict(scope='submission', key=b'x'*32)
        token = cursor.checkpoint(**auth)
        row['content'] = None
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, **options)
        client = Mock()
        with self.assertRaises(ResponseStreamProtocolError):
            resume_stored_response(client, request, cursor=cursor, prompt_version=version)
        self.assertEqual(client.mock_calls, [])
        self.assertEqual(cursor.checkpoint(**auth), token)
        row['content'] = '{{literal}}'
        self.assertIs(read_response_terminal(frames[3:], cursor=cursor, **options), reply)

    def test_registered_generation_definition_bytes(self):
        from unittest.mock import Mock
        ref = dict(id='p', version='1')
        request = dict(input='go', prompt=ref, background=True, tools=[], instructions='short')
        reply = dict(id='resp_docs', object='response', status='completed', background=True,
                     prompt=ref, tools=[], temperature=0.25, instructions='short', output=[])
        for original in ({}, dict(tools=[]), dict(tools=[dict(type='function', name='title')])):
            settings = dict(original, temperature=0.25, instructions='读原件\n"标题"\\\u001f')
            definition = dict(variables={}, request=settings)
            version = dict(ref, object='prompt.version', definition=definition)
            used = len(json.dumps(definition, ensure_ascii=False, separators=(',', ':')).encode())
            settings['instructions'] += 'a' * (256 * 1024 - used)
            local = dict(request=request, prompt_version=version)
            self.assertIs(read_response_resource(reply, **local), reply)
            settings['instructions'] += '!'
            snapshot = settings['instructions']
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt definition'):
                read_response_resource(reply, **local)
            for check in (retrieve_stored_response, cancel_background_response):
                client = Mock()
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt definition'):
                    check(client, request, response_id=reply['id'], prompt_version=version)
                self.assertEqual(client.mock_calls, [])
            self.assertEqual(settings['instructions'], snapshot)

        # Frozen lookup evidence cannot acquire synthetic text/tools/input.
        from contextlib import nullcontext
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), tools=reply['tools'], tool_choice='required',
                       background=True, stream=True, instructions=None)
        settings = self.replay_settings(instructions='')
        definition = dict(variables={}, request=settings)
        settings['instructions'] = 'a' * (262144 - len(json.dumps(definition, separators=(',', ':'))))
        version = dict(reply['prompt'], object='prompt.version', definition=definition)
        local = dict(response_id=reply['id'], prompt_version=version)
        for op in (retrieve_stored_response, cancel_background_response):
            with self.subTest(operation=op.__name__):
                client = Mock()
                api = client.with_options.return_value.responses
                api.retrieve.return_value = api.cancel.return_value = reply
                self.assertIs(op(client, request, **local), reply)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, prompt_version=version, cursor=cursor)
        client = Mock()
        get = client.with_options.return_value.responses.retrieve
        settings['instructions'] += '!'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt definition'):
            resume_stored_response(client, request, cursor=cursor, prompt_version=version)
        client.with_options.assert_not_called()
        settings['instructions'] = settings['instructions'][:-1]
        get.return_value = nullcontext(frames[3:])
        self.assertIs(resume_stored_response(client, request, cursor=cursor, prompt_version=version), reply)
        self.assertEqual(get.call_args.kwargs['starting_after'], frames[2]['sequence_number'])

    def test_registered_generation_overridden_instruction_budget(self):
        reply = self.frames()[-1]['response']
        variables = dict(x='a' * 32769)
        reply['prompt']['variables'] = variables
        request = dict(prompt=dict(id=reply['prompt']['id'], variables=variables), input='keep', background=True)
        settings = self.replay_settings(tools=reply['tools'], instructions='{{x}}' * 512)
        version = dict(id=reply['prompt']['id'], version=reply['prompt']['version'], object='prompt.version',
                       definition=dict(variables=dict(x='string'), request=settings))
        for override in ('short', None):
            reply['instructions'] = override
            self.assertIs(read_response_resource(reply, request=dict(request, instructions=override),
                                                 prompt_version=version), reply)
        with self.assertRaises(ResponseStreamProtocolError):
            cancel_background_response(None, request, response_id=reply['id'], prompt_version=version)
        for count, value in ((1025, ''), (1024, 'b' * (192 << 10))):
            settings['instructions'] = '{{x}}' * count
            variables['x'] = value
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(None, dict(request, instructions=None),
                                           response_id=reply['id'], prompt_version=version)

    def test_registered_generation_explicit_invalid_before_cancel(self):
        from unittest.mock import Mock
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id'], variables=dict(x='ok')), background=True)
        settings = self.replay_settings(tools=reply['tools'], instructions='{{x}}')
        version = dict(reply['prompt'], object='prompt.version',
                       definition=dict(variables=dict(x='string'), request=settings))
        for change in (dict(model='bad model'), dict(reasoning=dict(other=True)),
                       dict(instructions='a' * ((16 << 20) + 1)),
                       dict(prompt=dict(request['prompt'], variables=dict(x='ok', extra='v'))),
                       dict(prompt=dict(request['prompt'], variables={}), instructions='short')):
            with self.subTest(field=next(iter(change))):
                client = Mock()
                client.with_options.return_value.responses.cancel.return_value = reply
                with self.assertRaises(ResponseStreamProtocolError):
                    cancel_background_response(client, dict(request, **change),
                                               response_id=reply['id'], prompt_version=version)
                client.with_options.assert_not_called()

    def test_registered_generation_cancel_freezes_template(self):
        from unittest.mock import Mock
        # The job may finish before cancellation arrives.
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), background=True, stream=True)
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        client = Mock()
        send = client.with_options.return_value.responses.cancel
        for invalid in (dict(temperature=True), dict(model='bad model'), dict(max_output_tokens=0),
                        dict(reasoning=dict(mode=None)), dict(reasoning=dict(other=True)),
                        dict(instructions='{{missing}}'), dict(instructions='{{unknown')):
            damaged = deepcopy(version)
            damaged['definition']['request'].update(invalid)
            with self.assertRaises(ResponseStreamProtocolError):
                cancel_background_response(client, request, response_id=reply['id'], prompt_version=damaged)
        client.with_options.assert_not_called()

        def cancel(*args, **kwargs):
            settings['reasoning']['effort'] = 'high'
            return reply

        send.side_effect = cancel
        self.assertIs(cancel_background_response(client, request, response_id=reply['id'], prompt_version=version), reply)
        send.assert_called_once_with(reply['id'])
        with self.assertRaises(ResponseStreamProtocolError):
            cancel_background_response(client, request, response_id=reply['id'], prompt_version=version)
        self.assertEqual(send.call_count, 2)

    def test_registered_text_format_binds_before_the_first_echo(self):
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        fmt = dict(type='json_schema', name='read_title', schema=dict(type='object'), strict=True)
        for event in frames:
            if 'response' in event:
                event['response']['text'] = dict(format=deepcopy(fmt), verbosity='medium')
        settings = self.replay_settings(text=dict(format=fmt), tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor, prompt_version=version)
        auth = dict(key=b'x'*32, scope='test')
        token = cursor.checkpoint(**auth)
        self.assertNotIn('read_title', token)
        for change in (dict(format=dict(fmt, name='other')), dict(format=fmt, verbosity='high'),
                       dict(format=dict(fmt, schema=dict(type='object', required=['x']))), {}):
            other = deepcopy(version)
            other['definition']['request']['text'] = change
            restored = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(frames[3:], request=request, cursor=restored, prompt_version=other)
            self.assertEqual(restored.checkpoint(**auth), token)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(frames[3:], request=dict(request, text=settings['text']),
                                   cursor=cursor, prompt_version=version)
        self.assertIs(read_response_terminal(frames[3:], request=request, cursor=cursor,
                                            prompt_version=version), reply)
        self.assertNotIn('text', request)

    def test_registered_text_replaces_inactive_schema(self):
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        fmt = dict(type='json_schema', name='unused', schema={'$ref': '#/missing'})
        settings = self.replay_settings(text=dict(format=fmt), tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        for text, kind in ((dict(format=dict(type='json_object')), 'json_object'), (dict(verbosity='high'), 'text')):
            for event in frames:
                if 'response' in event:
                    event['response']['text'] = dict(format=dict(type=kind), verbosity=text.get('verbosity', 'medium'))
            self.assertIs(read_response_terminal(frames, request=dict(request, text=text), prompt_version=version), reply)
        for read in (retrieve_stored_response, cancel_background_response):
            for text in (False, [], 'text'):
                with self.assertRaises(ResponseStreamProtocolError):
                    read(None, dict(request, text=text), response_id=reply['id'], prompt_version=version)
            fmt['schema'] = []
            with self.assertRaises(ResponseStreamProtocolError):
                read(None, dict(request, text={}), response_id=reply['id'], prompt_version=version)
            fmt['schema'] = {'$ref': '#/missing'}

    def test_registered_text_invalid_before_io(self):
        request = dict(prompt=dict(id='pmpt_test'), background=True)
        for text in (None, False, dict(format=None), dict(unexpected=True), dict(verbosity='invalid'),
                     dict(format=dict(type='json_object', strict=True)),
                     dict(format=dict(type='json_schema', name='n', schema={}, description=None)),
                     dict(format=dict(type='json_schema', name='n', schema={'$ref':'#/missing'}))):
            version = dict(id='pmpt_test', object='prompt.version', version='1',
                           definition=dict(variables={}, request=self.replay_settings(text=text)))
            for read in (retrieve_stored_response, cancel_background_response):
                with self.assertRaises(ResponseStreamProtocolError):
                    read(None, request, response_id='resp_original', prompt_version=version)

    def test_registered_original_result_precedes_direct_submission(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='function_call', name='old', arguments='{}', call_id='prior')
        parts = [dict(type='input_image', file_id='file_x')]
        result = dict(type='function_call_output', id='past', output=parts, call_id=None)
        settings = self.replay_settings(input=[call, result], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        item = dict(result, call_id='prior', status='completed')
        key = reply['output'][0]['call_id']
        proof = dict(call_ids=[key])
        options = dict(request=request, response_id=reply['id'], prompt_version=version,
                       tool_history=dict(referenced_items=[item]), submission_targets=proof)
        answer = dict(type='function_call_output', output='answer')
        body = dict(previous_response_id=reply['id'], input=[answer])
        for payload in ('prior answer', parts):
            result['output'] = item['output'] = payload
            for row in (result, dict(id='past')):
                settings['input'] = [call, row]
                self.assertEqual(verified_response_tool_submission(reply, {key:'answer'}, body, **options), body)
                proof['resolved_items'] = [dict(answer, id='past', call_id=key, status='completed')]
                with self.assertRaises(ResponseStreamProtocolError):
                    verified_response_tool_submission(reply, {key:'answer'}, body, **options)
                del proof['resolved_items']
        self.assertIsNone(result['call_id'])
        self.assertNotIn('call_id', answer)

    def test_registered_original_result_is_bound_before_io_and_resume(self):
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='function_call', name='old', arguments='{}', call_id='prior')
        result = dict(type='function_call_output', id='saved', output='done', status=None, name=None)
        settings = self.replay_settings(input=[call, result], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        item = dict(type='function_call_output', id='saved', call_id='prior', output='done', status='completed')
        for modified in ([], [dict(item, status='incomplete')], [dict(item, call_id='wrong')],
                         [dict(item, output='other')], [dict(item, caller=dict(type='direct'))]):
            for read in (retrieve_stored_response, cancel_background_response):
                with self.assertRaises(ResponseStreamProtocolError):
                    read(None, request, response_id='resp_original', prompt_version=version,
                         tool_history=dict(referenced_items=modified))
        for source in (result, dict(result, call_id=None)):
            settings['input'] = [call, source]
            cursor = ResponseStreamCursor()
            options = dict(request=request, cursor=cursor, prompt_version=version,
                           tool_history=dict(referenced_items=[item]))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal(frames[:3], **options)
            self.assertIsNone(source.get('call_id'))
            for modified in (dict(item, call_id='other'), dict(item, output='different')):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(frames[3:], **dict(options, tool_history=dict(referenced_items=[modified])))
                self.assertEqual(cursor.sequence_number, 2)
            self.assertIs(read_response_terminal(frames[3:], **options), reply)
        self.assertNotIn('call_id', result)

    def test_registered_reference_cursor_pins_literal_and_identity(self):
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        settings = self.replay_settings(input=[dict(id='m')], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        item = dict(type='message', status='completed', role='user', id='m',
                    content=[dict(type='input_text', text='{{ literal }}')])
        history = dict(referenced_items=[item])
        cursor = ResponseStreamCursor()
        options = dict(request=request, cursor=cursor, prompt_version=version, tool_history=history)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], **options)
        for modified in (dict(item, id='x'), dict(item, content=[dict(type='input_text', text='other')])):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                read_response_terminal(frames[3:], **dict(options, tool_history=dict(referenced_items=[modified])))
            self.assertEqual(cursor.sequence_number, 2)
        self.assertIs(read_response_terminal(frames[3:], **options), reply)

    def test_registered_results_reserve_both_identifiers(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='custom_tool_call', name='old', input='{{ literal }}', id='past', call_id='settled')
        output = dict(type='custom_tool_call_output', call_id='settled', output='done')
        settings = self.replay_settings(input=[call, output], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        self.assertEqual(response_client_calls(reply, request=request, prompt_version=version), reply['output'])
        for key in ('id', 'call_id'):
            with self.assertRaises(ResponseStreamProtocolError):
                changed = dict(reply['output'][0], **{key: call[key]})
                response_client_calls(dict(reply, output=[changed]), request=request, prompt_version=version)
        self.assertNotIn('status', output)

    def test_registered_search_and_client_calls_share_identifiers(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        settings = self.replay_settings(tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        search = [dict(type='tool_search_call', call_id='settled', arguments={}),
                  dict(type='tool_search_output', call_id='settled', tools=[])]
        for kind, payload in (('function_call', dict(arguments='{}')), ('custom_tool_call', dict(input='literal'))):
            call = dict(type=kind, name='old', call_id='settled', **payload)
            result = dict(type=kind + '_output', call_id='settled', output='done')
            for items in ([call, result, *search], [*search, call, result],
                          [call, dict(role='developer', content='more'), result]):
                settings['input'] = items
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(reply, request=request, prompt_version=version)
            server = [dict(row, call_id=None, execution='server') for row in search]
            settings['input'] = [*server, call, dict(role='user', content='wait'), result]
            self.assertEqual(response_client_calls(reply, request=request, prompt_version=version), reply['output'])

    def test_registered_result_target_is_pinned_before_resume(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        call = dict(type='function_call', name='old', call_id='stored', arguments='rejected text')
        output = dict(type='function_call_output', name='old', output='rejected')
        settings = self.replay_settings(input=[call, output], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, request=request, prompt_version=version)
        for change in (dict(call_id='stored'), dict(output='other')):
            client = Mock()
            changed = deepcopy(version)
            changed['definition']['request']['input'][1].update(change)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                resume_stored_response(client, request, cursor=cursor, prompt_version=changed)
            client.with_options.assert_not_called()
            self.assertEqual(cursor.sequence_number, 2)
        self.assertNotIn('call_id', output)
        self.assertEqual(read_response_terminal(frames[3:], cursor=cursor, request=request,
                                                prompt_version=version), reply)

    def test_registered_search_query_is_pinned_before_resume(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        query = dict(type='tool_search_call', execution='server', arguments={'paths': ['project']})
        found = dict(type='tool_search_output', execution='server', tools=[])
        settings = self.replay_settings(input=[query, found], tools=reply['tools'])
        version = dict(reply['prompt'], object='prompt.version', definition=dict(variables={}, request=settings))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, request=request, prompt_version=version)
        client = Mock()
        changed = deepcopy(version)
        changed['definition']['request']['input'][0]['arguments']['paths'][0] = 'different'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
            resume_stored_response(client, request, cursor=cursor, prompt_version=changed)
        client.with_options.assert_not_called()
        self.assertEqual(cursor.sequence_number, 2)
        self.assertEqual(read_response_terminal(frames[3:], cursor=cursor, request=request,
                                                prompt_version=version), reply)

    def test_registered_catalog_pins_new_calls_before_resume(self):
        from unittest.mock import Mock
        frames = self.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        tools = deepcopy(reply['tools'])
        definition = dict(variables={}, request=self.replay_settings(tools=tools))
        version = dict(reply['prompt'], object='prompt.version', definition=definition)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, request=request, prompt_version=version)
        auth = dict(scope='fixture', key=bytes(32))
        token = cursor.checkpoint(**auth)
        self.assertNotIn('read_project_record', token)
        cursor = ResponseStreamCursor.from_checkpoint(token, response_id=reply['id'], **auth)
        client = Mock()
        for settings in ({}, dict(tools=[]), dict(tools=[dict(type='custom', name=tools[0]['name'])]),
                         dict(input=[dict(type='additional_tools', role='developer', tools=tools)])):
            changed = dict(version, definition=dict(variables={}, request=self.replay_settings(**settings)))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                resume_stored_response(client, request, cursor=cursor, prompt_version=changed)
            self.assertEqual(cursor.checkpoint(**auth), token)
        client.with_options.assert_not_called()
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, request=request,
                                  prompt_version=dict(version, definition=dict(variables={}, request=self.replay_settings())))
        self.assertEqual(read_response_terminal(frames[3:], cursor=cursor, request=request,
                                                prompt_version=version), reply)

    def test_prompt_echo_cannot_relax_local_tool_controls(self):
        reply = self.frames()[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True, background=True)
        saved = dict(reply, tool_choice='auto', parallel_tool_calls=True, max_tool_calls=None)
        limits = dict(tool_choice='none', parallel_tool_calls=False, max_tool_calls=1)
        for key, value in limits.items():
            for fields in ({key: value}, {key: value, 'tools': reply['tools']}):
                version = dict(saved['prompt'], object='prompt.version', definition=dict(request=fields))
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'differs|differ'):
                    response_client_calls(saved, request=request, prompt_version=version)
                posted = dict(request, **{key: saved[key]})
                self.assertEqual(response_client_calls(saved, request=posted, prompt_version=version),
                                 reply['output'])

    def test_prompt_version_inherits_score_count_and_binds_tool_delivery(self):
        from unittest.mock import Mock
        frames = self.frames()
        for event in frames:
            if 'response' in event:
                event['response']['top_logprobs'] = 1
        first, saved = frames[0]['response'], frames[-1]['response']
        ref = saved['prompt']
        version = dict(ref, object='prompt.version', definition=dict(request=dict(top_logprobs=1)))
        request = dict(prompt=dict(id=ref['id']), stream=True, background=True)
        options = dict(request=request, response_id=first['id'], prompt_version=version)
        self.assertEqual(response_client_calls(saved, **options), saved['output'])
        call, = saved['output']
        results = {call['call_id']:'ok'}
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing original tool declaration'):
            response_tool_outputs(saved, results, **options)
        added = dict(type='additional_tools', role='developer', tools=deepcopy(first['tools']))
        declared = dict(options, request=dict(request, input=[added]))
        self.assertEqual(response_tool_outputs(saved, results, **declared)[0]['output'], 'ok')
        for value in (None, 0):
            explicit = dict(request, top_logprobs=value)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'top_logprobs'):
                response_client_calls(saved, request=explicit, prompt_version=version)
            response_client_calls(dict(saved, top_logprobs=0), request=explicit, prompt_version=version)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'top_logprobs'):
            response_client_calls(saved, request=request)
        for change in (dict(prompt=dict(ref, version='2')), dict(prompt=None),
                       dict(top_logprobs=True), dict(top_logprobs=2)):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt|top_logprobs'):
                response_client_calls(dict(saved, **change), **options)
        client = Mock()
        for change in (dict(version='2'), dict(id='prompt_other'), dict(object='prompt'),
                       dict(definition=dict(api='realtime', request={})), dict(version=1),
                       dict(definition=dict(request=dict(top_logprobs=21)))):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt|top_logprobs'):
                retrieve_stored_response(client, dict(request, prompt=ref), response_id=first['id'],
                                         prompt_version=dict(version, **change))
        client.with_options.assert_not_called()

    def test_prompt_probability_checkpoint_keeps_profile_private_and_bound(self):
        from unittest.mock import Mock
        frames = self.frames()
        for event in frames:
            if 'response' in event:
                event['response']['top_logprobs'] = 1
        saved = frames[-1]['response']
        request = dict(prompt=dict(id=saved['prompt']['id']), stream=True, background=True)
        version = dict(saved['prompt'], object='prompt.version', definition=dict(
            request=dict(top_logprobs=1, input='private-template')))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], cursor=cursor, request=request, prompt_version=version)
        auth = dict(scope='fixture', key=bytes(32))
        token = cursor.checkpoint(**auth)
        self.assertNotIn('private-template', token)
        client = Mock()
        cursor = ResponseStreamCursor.from_checkpoint(token, response_id=saved['id'], **auth)
        for changed in (None, dict(version, version='2'), dict(version, definition=dict(request={})),
                        dict(version, definition=dict(request=dict(top_logprobs=1,
                            include=['message.output_text.logprobs'])))):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed|prompt'):
                resume_stored_response(client, request, cursor=cursor, prompt_version=changed)
            self.assertEqual(cursor.sequence_number, 2)
        client.with_options.assert_not_called()
        self.assertIs(read_response_terminal(frames[3:], cursor=cursor, request=request,
                                             prompt_version=version), saved)
        terminal = dict(frames[-1], sequence_number=0, response=dict(saved, top_logprobs=0))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'top_logprobs'):
            read_response_terminal([terminal], cursor=cursor, request=request, prompt_version=version)
        self.assertIsNone(cursor.response_id)

    def test_legacy_queue_pins_old_effort_only_for_the_original_response(self):
        from unittest.mock import Mock
        frames = self.frames()
        for event in frames:
            if 'response' in event:
                event['response']['prompt'] = None
                event['response']['reasoning']['effort'] = 'xhigh'
        first, saved = frames[0]['response'], frames[-1]['response']
        body = dict(input='Q', stream=True, background=True, temperature=0,
                    tools=first['tools'], tool_choice='required', parallel_tool_calls=False)
        opts = dict(response_id=first['id'], legacy_queue=deepcopy(first))
        for patch in ({}, dict(reasoning=None), dict(reasoning=dict(effort=None))):
            request = dict(body, **patch)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'reasoning.effort'):
                response_client_calls(saved, request=request)
            self.assertEqual(response_client_calls(saved, request=request, **opts), saved['output'])
            call, = saved['output']
            self.assertEqual(response_tool_outputs(saved, {call['call_id']:'ok'}, request=request,
                                                   **opts)[0]['output'], 'ok')
            self.assertIs(read_response_terminal(frames, request=request, **opts), saved)
        for change in (dict(created_at=first['created_at']+1), dict(max_output_tokens=3),
                       dict(model='other'), dict(reasoning=dict(saved['reasoning'], effort='medium'))):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(saved, **change), request=body, **opts)
        client = Mock()
        for change in (dict(id='resp_other'), dict(status='in_progress'), dict(background=False),
                       dict(previous_response_id='resp_other'), dict(conversation=dict(id='conv_other')),
                       dict(metadata={'wrong':'owner'}), dict(reasoning=dict(effort='medium'))):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'legacy queued|metadata|context'):
                retrieve_stored_response(client, body, response_id=first['id'], legacy_queue=dict(first, **change))
        for change in (dict(background=False),dict(reasoning=dict(effort='medium')),dict(max_output_tokens=1)):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'legacy queued'):
                retrieve_stored_response(client, dict(body, **change), **opts)
        client.with_options.assert_not_called()

    def test_legacy_queue_pins_prompt_version_and_operation_without_model(self):
        frames = self.frames()
        for event in frames:
            if 'response' in event:
                event['response']['reasoning']['effort'] = 'xhigh'
        first, saved = frames[0]['response'], frames[-1]['response']
        prompt = first['prompt']
        opts = dict(response_id=first['id'], legacy_queue=deepcopy(first))
        for value in (None, {}, dict(effort=None)):
            body = dict(prompt=dict(id=prompt['id']), stream=True, background=True, reasoning=value)
            self.assertEqual(response_client_calls(saved, request=body, **opts), saved['output'])
            self.assertIs(read_response_terminal(frames, request=body, **opts), saved)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'reasoning.effort'):
                response_client_calls(saved, request=dict(body, model=saved['model']))
        for change in (dict(prompt=dict(prompt, version='2')), dict(prompt=None),
                       dict(store=False), dict(metadata={'wrong':'owner'})):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt|metadata|flag'):
                response_client_calls(dict(saved, **change), request=body, **opts)
        for change in (dict(prompt=dict(prompt, version='2')), dict(prompt=None, input='Q'),
                       dict(prompt=dict(id='prompt_other'))):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
                response_client_calls(saved, request=dict(body, **change), **opts)

    def test_check_sampling_before_acknowledging_snapshot(self):
        frames = self.frames()
        cursor = ResponseStreamCursor()
        request = dict(prompt=frames[0]['response']['prompt'], temperature=2)
        frames[0]['response']['temperature'] = 2
        frames[1]['response'].pop('temperature')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'settings'):
            read_response_terminal(frames, cursor=cursor, request=request)
        self.assertEqual(cursor.sequence_number, 0)

    def test_freeze_explicit_settings_before_consuming_events(self):
        frames = self.frames()
        request = dict(prompt=frames[-1]['response']['prompt'], reasoning=dict(effort='none'))
        cursor = ResponseStreamCursor()

        def source():
            request['reasoning']['effort'] = 'high'
            yield frames[0]
            frames[1]['response']['reasoning']['effort'] = 'high'
            yield frames[1]
            self.fail('Read beyond the mismatched snapshot')

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'reasoning'):
            read_response_terminal(source(), request=request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)

    def test_delivery_requires_the_selected_prompt(self):
        resource = self.frames()[-1]['response']
        request = dict(prompt=dict(resource['prompt']))
        self.assertEqual([c['name'] for c in response_client_calls(resource, request=request)],
                         ['read_project_record'])
        for changes in (dict(id='another'), dict(version='2'), dict(version=None),
                        dict(version='1\n'), dict(variables={'x':'changed'}), dict(unknown=True)):
            wrong = dict(resource, prompt=dict(resource['prompt'], **changes))
            with self.subTest(changes=changes), self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
                response_client_calls(wrong, request=request)
        for wrong in (dict(resource, prompt=None), {k:v for k,v in resource.items() if k!='prompt'}):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(wrong, request=request)
        for request in (dict(prompt=None), dict(input='question'),
                        dict(extra_body=dict(prompt=dict(id='wrong')))):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(resource, request=request)

    def test_explicit_function_echo_before_accepting_progress_or_calls(self):
        frames = self.frames()
        final = frames[-1]['response']
        tool, = final['tools']
        request = dict(prompt=final['prompt'], tools=deepcopy(final['tools']))
        for change in (dict(name='other'), dict(strict=False), dict(description='changed'),
                       dict(parameters={}), dict(output_schema={'type': 'object'}),
                       dict(allowed_callers=['programmatic']), dict(defer_loading=True),
                       {'async': True}):
            with self.subTest(change=change), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(final, tools=[dict(tool, **change)]), request=request)
        for tools in (None, [], [tool, tool], [dict(type='namespace', name='n', tools=[tool])]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(final, tools=tools), request=request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource({k:v for k, v in final.items() if k != 'tools'}, request=request)
        frames[1]['response']['tools'][0]['name'] = 'changed'
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
            read_response_terminal(frames, request=request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        self.assertFalse(cursor.terminal)

    def test_mcp_declarations_are_bound_before_local_dispatch(self):
        remote = dict(type='mcp', server_label='docs', server_description='Project',
                      connector_id='connector_googledrive', allowed_tools=dict(read_only=True),
                      require_approval=dict(always=dict(tool_names=['read'])))
        frames = self.frames()
        for event in frames:
            if 'tools' in event.get('response', {}):
                event['response']['tools'].append(deepcopy(remote))
        final = frames[-1]['response']
        local, _ = final['tools']
        submitted = dict(remote, authorization='marker', headers={'x-test': 'marker'})
        request = dict(prompt=final['prompt'], tools=[local, submitted])
        self.assertEqual(len(response_client_calls(final, request=request)), 1)
        for change in (dict(server_label='other'), dict(server_description='changed'),
                       dict(allowed_tools=dict(read_only=False)), dict(allowed_callers=['programmatic']),
                       dict(require_approval=dict(never=dict(tool_names=['read']))),
                       dict(defer_loading=True), dict(connector_id='connector_dropbox'),
                       dict(tunnel_id='marker'), dict(headers={}), dict(authorization='marker'), {'async': False}):
            with self.subTest(change=change), self.assertRaises(ResponseStreamProtocolError) as exc:
                response_client_calls(dict(final, tools=[local, dict(remote, **change)]), request=request)
            self.assertNotIn('marker', str(exc.exception))
        for tools in ([local], [remote, local], [local, remote, remote],
                      [local, {k:v for k,v in remote.items() if k != 'connector_id'}]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(final, tools=tools), request=request)
        frames[1]['response']['tools'][-1]['require_approval'] = 'never'
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
            read_response_terminal(frames, request=request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        self.assertFalse(cursor.terminal)

    def test_function_echo_accepts_locally_derived_defaults_without_authorizing_replacements(self):
        final = self.frames()[-1]['response']
        tool, = deepcopy(final['tools'])
        del tool['strict'], tool['parameters']['required'], tool['parameters']['additionalProperties']
        original = deepcopy(tool)
        for value in (tool, dict(tool, strict=None)):
            request = dict(prompt=final['prompt'], tools=[value])
            self.assertEqual(response_client_calls(final, request=request), final['output'])
            invalid = deepcopy(final)
            invalid['tools'][0]['parameters']['required'] = ['path']
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(invalid, request=request)
        self.assertEqual(original, tool)

    def test_implicit_initial_declaration_stays_bound_after_replacement(self):
        frames = self.frames()
        reply = frames[-1]['response']
        original = deepcopy(reply['tools'][0])
        del original['strict']
        request = dict(prompt=reply['prompt'], tools=[original])
        self.assertEqual(response_client_calls(reply, request=request), reply['output'])
        for frame in frames:
            if 'response' in frame:
                frame['response']['tools'][0]['strict'] = False
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
            read_response_terminal(frames, request=request, cursor=cursor)
        self.assertEqual((cursor.sequence_number, cursor.terminal), (None, False))

        # Restore the initial echo, then install a different same-name function
        # through a trusted prior response. Only its result can be submitted.
        reply['tools'][0]['strict'] = True
        reply.update(previous_response_id='resp_prior', prompt=None)
        prior = dict(original, parameters=dict(type='object', properties=dict(n=dict(type='integer'))),
                     output_schema=dict(type='integer'))
        history = dict(inherited=dict(previous_response_id='resp_prior', items=[
            dict(type='additional_tools', role='developer', tools=[prior])]))
        request = dict(previous_response_id='resp_prior', input='read', tools=[original])
        call, = reply['output']
        call['arguments'] = '{"n":7}'
        opts = dict(request=request, tool_history=history, response_id=reply['id'])
        self.assertEqual(response_tool_outputs(reply, {call['call_id']:'794'}, **opts)[0]['output'], '794')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'result differs'):
            response_tool_outputs(reply, {call['call_id']:'"other"'}, **opts)
        reply['tools'][0]['strict'] = False
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
            response_tool_outputs(reply, {call['call_id']:'794'}, **opts)

    def test_reordered_request_only_changes_implicit_required_order(self):
        frames = self.frames()
        final = frames[-1]['response']
        request = dict(prompt=final['prompt'], tools=deepcopy(final['tools']))
        tool = request['tools'][0]
        del tool['strict'], tool['parameters']['required'], tool['parameters']['additionalProperties']
        cursor = ResponseStreamCursor()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(frames[:2], request=request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 1)
        restored = json.loads(json.dumps(request, sort_keys=True))
        self.assertNotEqual(list(tool['parameters']['properties']),
                            list(restored['tools'][0]['parameters']['properties']))
        self.assertIs(read_response_terminal(frames[2:], request=restored, cursor=cursor), final)
        for flag in ('async', 'defer_loading'):
            bad = deepcopy(final)
            bad['tools'][0][flag] = None
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(bad, request=restored)
        explicit = dict(request, tools=deepcopy(final['tools']))
        explicit['tools'][0]['parameters']['required'].reverse()
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(final, request=explicit)
        empty = dict(type='function', name='empty', strict=False)
        explicit['tools'] = [*final['tools'], empty]
        for absent in (empty, dict(empty, parameters=None)):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
                response_client_calls(dict(final, tools=[*final['tools'], absent]), request=explicit)

    def test_nested_default_order_keeps_literal_data_and_custom_grammar(self):
        final = self.frames()[-1]['response']
        nested = dict(type='object', properties=dict(z=dict(type='string'), a=dict(type='number')),
                      default=dict(required=['z', 'a']))
        schema = dict(type='object', properties=dict(rows=dict(type='array', items=nested)))
        custom = dict(type='custom', name='raw', format=dict(type='grammar', syntax='regex', definition='read'))
        final['tools'].extend([custom, dict(type='function', name='other', parameters=schema)])
        request = dict(prompt=final['prompt'], tools=json.loads(json.dumps(final['tools'], sort_keys=True)))
        final['tools'][2]['strict'] = True
        schema.update(required=['rows'], additionalProperties=False)
        nested.update(required=['z', 'a'], additionalProperties=False)
        self.assertEqual(response_client_calls(final, request=request), final['output'])
        for invalid in (['a'], ['a', 'a'], ['a', 'z', 'other']):
            nested['required'] = invalid
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(final, request=request)
        nested['required'] = ['z', 'a']
        nested['default']['required'].reverse()
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(final, request=request)
        nested['default']['required'].reverse()
        custom['format']['definition'] = 'write'
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(final, request=request)
        custom['format']['definition'] = 'read'
        final['tools'].reverse()
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(final, request=request)

    def test_prompt_keeps_explicit_tool_bindings_and_subsequent_replacements(self):
        frames = self.frames()
        final = frames[-1]['response']
        tool = deepcopy(final['tools'][0])
        tool['strict'] = True
        request = dict(prompt=dict(final['prompt']), tools=[tool])
        self.assertEqual(response_client_calls(final, request=request), final['output'])
        tool['parameters']['properties']['path'] = dict(type='string', format='hostname')
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
            read_response_terminal(frames, request=request, cursor=cursor)
        self.assertIsNone(cursor.sequence_number)
        # Even when the initial echo agrees, validate the arguments against
        # the active contract, including later additional_tools.
        replacement = deepcopy(final['tools'])
        for frame in frames:
            if 'response' in frame:
                frame['response']['tools'] = deepcopy(request['tools'])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_terminal(frames, request=request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 2)
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(final, request=request)
        request['input'] = [dict(type='additional_tools', tools=replacement)]
        self.assertEqual(response_client_calls(final, request=request), final['output'])
        del request['input']
        tool.update(strict=False, allowed_callers=['programmatic'])
        final['tools'] = deepcopy(request['tools'])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(final, request=request)

    def test_resume_and_lookup_preserve_the_default_version(self):
        frames = self.frames()
        final = frames[-1]['response']
        request = dict(prompt=dict(id=final['prompt']['id']), stream=True, background=True)
        other = dict(final, prompt=dict(final['prompt'], version='2'))
        cursor = ResponseStreamCursor()
        self.assertIsNone(cursor.prompt_version)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
            read_response_terminal(frames[:-1], cursor=cursor, request=request, retrieve_stored=lambda _:other)
        self.assertEqual((cursor.sequence_number, cursor.prompt_version), (2, '1'))
        bad = frames[3:-1]+[dict(frames[-1], response=other)]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
            read_response_terminal(bad, cursor=cursor, request=request)
        self.assertEqual((cursor.sequence_number, cursor.prompt_version), (2, '1'))
        restored = ResponseStreamCursor(cursor.response_id, cursor.sequence_number)
        pinned = dict(request, prompt=dict(request['prompt'], version=cursor.prompt_version))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
            read_response_terminal(bad, cursor=restored, request=pinned)
        self.assertIs(read_response_terminal(frames[3:], cursor=cursor, request=request), final)
        self.assertEqual((cursor.sequence_number, cursor.prompt_version), (30, '1'))

    def test_rejected_progress_does_not_bind_or_advance(self):
        frames = self.frames()
        cursor = ResponseStreamCursor()
        first = frames[0]['response']
        bad = dict(first, prompt=dict(first['prompt'], version='2'))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([dict(frames[0], response=bad)], cursor=cursor,
                                   request=dict(prompt=first['prompt']))
        self.assertIsNone(cursor.sequence_number)
        self.assertIsNone(cursor.prompt_version)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
            read_response_terminal([frames[0], dict(frames[1], response=dict(
                frames[1]['response'], prompt=bad['prompt']))], cursor=cursor)
        self.assertEqual((cursor.sequence_number, cursor.prompt_version), (0, '1'))

    def test_nested_variables_are_frozen_before_reading(self):
        prompt = dict(id='prompt_a', variables={'a':dict(type='input_text', text='hello')})
        part = SimpleNamespace(type='input_text', text='hello', optional=None,
                               model_fields_set={'text','type'})
        resource = dict(object='response', id='r', status='completed', output=[],
                        prompt=dict(id='prompt_a', variables={'a':part}, version='3'))
        self.assertIs(read_response_resource(resource, request=dict(prompt=prompt)), resource)
        def changed():
            prompt['variables']['a']['text'] = 'other'
            part.text = 'other'
            yield dict(type='response.completed', response=resource)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
            read_response_terminal(changed(), request=dict(prompt=prompt))


class CheckpointTests(unittest.IsolatedAsyncioTestCase):
    key = bytes(range(32))
    auth = dict(key=key, scope='团队/a')
    created = dict(type='response.created', response=dict(id='resp_a'), sequence_number=0)
    vector = ('q4t_rc1.0.0.created.u.-.-.-.'
              '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a.'
              '12531ed02c3b384720355cab7e69b83f0a1fa750f4b6ee9042b99efc85934470')

    def prefix(self, *events, request=None):
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([self.created, *events], request=request, cursor=cursor)
        return cursor

    def restore(self, token, **changes):
        options = dict(self.auth, response_id='resp_a')
        return ResponseStreamCursor.from_checkpoint(token, **{**options, **changes})

    def test_page_numbers_bind_exactly_on_resume(self):
        request = dict(input='read', conversation='conv_a', stream=True)
        opening = dict(self.created, response=dict(id='resp_a', conversation=dict(id='conv_a')))
        score = dict(logprob=Decimal('-0.250000000000000000000000000001'),
                     token='x', bytes=[120], top_logprobs=[])
        message = dict(type='message', role='assistant', id='m', status='completed',
                       content=[dict(type='output_text', text='x', annotations=[], logprobs=[score])])
        history = dict(inherited=dict(conversation='conv_a', items=[message]))

        def checkpoint():
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal([opening], request=request, cursor=cursor, tool_history=history)
            return cursor.checkpoint(**self.auth)

        original = score['logprob']
        token = checkpoint()
        self.assertIs(score['logprob'], original)
        saved = self.restore(token)
        for value in (float(original), str(original), False, None, Decimal('-0.250000000000000000000000000002'),
                      Decimal('NaN'), Decimal('-Infinity')):
            score['logprob'] = value
            with self.subTest(value=value), self.assertRaises(ResponseStreamProtocolError):
                resume_stored_response(None, request, cursor=saved, tool_history=history)
            self.assertEqual(saved.checkpoint(**self.auth), token)
        score['logprob'] = original
        self.assertEqual(checkpoint(), token)
        score['logprob'] = -0.25
        compatible = checkpoint()
        score['logprob'] = Decimal('-0.250')
        self.assertEqual(checkpoint(), compatible)

    def test_signed_agent_settings_precede_lookup(self):
        settings = dict(enabled=True, max_concurrent_subagents=2)
        request = dict(input='delegate', multi_agent=settings)
        token = self.prefix(request=request).checkpoint(**self.auth)
        for change in ({}, dict(multi_agent=dict(enabled=False)),
                       dict(multi_agent=dict(settings, max_concurrent_subagents=1))):
            restored = self.restore(token)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
                read_response_terminal([], request=dict(input='delegate', **change), cursor=restored,
                                       retrieve_stored=lambda _: self.fail('unexpected lookup'))
            self.assertEqual(restored.checkpoint(**self.auth), token)

    def test_checkpoint_distinguishes_presence_for_each_create_field(self):
        from pathlib import Path
        schema = Path(__file__).resolve().parents[2] / 'docs/serve-application-v1.schema.json'
        defs = json.loads(schema.read_bytes())['$defs']
        create = defs['agent_history_response_create']
        if '$ref' in create:
            create = defs[create['$ref'].split('/')[-1]]
        # The lookup marker is not part of a submitted creation request.
        fields = set(create['properties']) - {'q4t_replay_only'}
        self.assertTrue({'seed', 'context_management', 'multi_agent'} <= fields)
        token = self.prefix().checkpoint(**self.auth)
        for field in fields:
            with self.subTest(field=field), self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                read_response_terminal([], cursor=self.restore(token), request={field: None})

    async def test_resume_binds_submitted_input_and_settings_before_get(self):
        from unittest.mock import Mock
        original = dict(stream=True, input='private question', temperature=0.0, top_p=1,
                        max_output_tokens=512, instructions='private instruction',
                        reasoning=dict(effort='none'), truncation='disabled',
                        metadata=dict(task='A'), store=True, background=True,
                        stream_options=dict(include_obfuscation=False))
        cursor = self.prefix(request=dict(extra_body=original))
        token = cursor.checkpoint(**self.auth)
        self.assertNotIn('private', token)
        self.assertEqual(token, self.prefix(request=dict(original, temperature=0)).checkpoint(**self.auth))
        client = Mock()
        for key in original.keys() - {'stream'}:
            missing = original.copy()
            del missing[key]
            for changed in (missing, dict(original, **{key: None})):
                with self.subTest(key=key), self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                    resume_stored_response(client, changed, cursor=cursor)
                saved = self.restore(token)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                    await resume_stored_response_async(client, changed, cursor=saved, beta=True)
                self.assertEqual(saved.checkpoint(**self.auth), token)
                self.assertEqual(cursor.checkpoint(**self.auth), token)
        client.with_options.assert_not_called()

    def test_resume_binds_media_and_resolved_history_before_iteration(self):
        message = dict(type='message', id='msg_1', role='user', status='completed',
                       content=[dict(type='input_image', detail='auto', file_id='file_A')])
        for reference in (False, True):
            inputs = [dict(type='item_reference', id='msg_1') if reference else message]
            history = dict(referenced_items=[message]) if reference else None
            opts = dict(request=dict(input=inputs, stream=True), tool_history=history)
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal([self.created], cursor=cursor, **opts)
            token = cursor.checkpoint(**self.auth)
            message['content'][0]['file_id'] = 'file_B'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                read_response_terminal(None, cursor=self.restore(token), **opts)
            message['content'][0]['file_id'] = 'file_A'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal([], cursor=self.restore(token), **opts)

    def test_signed_vector_requires_verified_origin_and_trusted_bindings(self):
        cursor = self.prefix()
        self.assertEqual(cursor.checkpoint(**self.auth), self.vector)
        self.assertEqual(self.restore(self.vector).checkpoint(**self.auth), self.vector)
        for fresh in (ResponseStreamCursor(), ResponseStreamCursor('resp_a', 0)):
            with self.assertRaises(ValueError):
                fresh.checkpoint(**self.auth)
        for bad in (dict(key=b'x'*31), dict(key='x'*32), dict(scope=''), dict(scope='x\0y'),
                    dict(scope='界'*171), dict(scope='\udfff')):
            with self.assertRaises(ValueError):
                cursor.checkpoint(**{**self.auth, **bad})
        for bad in (dict(key=b'x'*32), dict(scope='团队/b'), dict(response_id='other')):
            with self.assertRaises(ResponseStreamProtocolError):
                self.restore(self.vector, **bad)
        for bad in (None, self.vector[:-1], self.vector+'\n', self.vector+'.x', 'x'*513, '错',
                    self.vector.replace('.0.0.', '.8.1.'), self.vector.replace('created', 'terminal')):
            with self.assertRaises(ResponseStreamProtocolError):
                self.restore(bad)

    def test_authenticated_but_malformed_state_is_rejected(self):
        for index, value in enumerate(('v2', '01', 'yes', 'resumed', 'Z', '1', 'bad', 'loud', '')):
            fields = self.vector.split('.')[:-1]
            fields[index] = value
            body = '.'.join(fields)
            tag = hmac.digest(self.key, ('q4t.responses.cursor.v1\0团队/a\0resp_a\0'+body).encode(), 'sha256')
            with self.assertRaises(ResponseStreamProtocolError):
                self.restore(body+'.'+tag.hex())

    def test_unsequenced_progress_binds_identity_before_lookup_and_terminal(self):
        entry = dict(id='resp_a', model='alpha', previous_response_id=None, conversation=None)
        first = dict(type='response.created', response=entry)
        final = dict(type='response.completed', response=dict(entry, status='completed'))
        self.assertIs(read_response_terminal([first, final]), final['response'])
        for patch in (dict(model='beta'), dict(previous_response_id='resp_b'),
                      dict(conversation=dict(id='conv_other'))):
            for kind in ('response.in_progress', 'response.completed'):
                resource = entry if kind == 'response.in_progress' else final['response']
                changed = dict(type=kind, response=dict(resource, **patch))
                with self.subTest(kind=kind, patch=patch), self.assertRaisesRegex(
                        ResponseStreamProtocolError, 'response identity'):
                    read_response_terminal([first, changed],
                                           retrieve_stored=lambda _: self.fail('unexpected GET'))

    def test_checkpoint_identity_survives_a_partial_notification_and_private_output(self):
        frames = PromptBindingTests.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:1], request=request, cursor=cursor)
        token = cursor.checkpoint(**self.auth)
        self.assertTrue(token.startswith('q4t_rc3.'))
        self.assertNotIn(reply['model'], token)
        for change in (dict(model='another'), dict(created_at=0), dict(previous_response_id='resp_b')):
            for saved in (cursor, self.restore(token, response_id=reply['id'])):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'response identity'):
                    read_response_terminal([dict(frames[1], response=dict(frames[1]['response'], **change))],
                                           cursor=saved, request=request)
                self.assertEqual(saved.checkpoint(**self.auth), token)
        queued = dict(frames[1], response=dict(id=reply['id'], status='queued'))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([queued, frames[2]], cursor=cursor, request=request)
        prefix = cursor.checkpoint(**self.auth)
        saved = self.restore(prefix, response_id=reply['id'])
        tail = [*frames[3:-1], dict(frames[-1], response=dict(reply, model='another'))]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'response identity'):
            read_response_terminal(tail, cursor=saved, request=request)
        self.assertEqual(saved.checkpoint(**self.auth), prefix)
        self.assertIs(read_response_terminal(frames[3:], cursor=saved, request=request), reply)
        done = saved.checkpoint(**self.auth)
        self.assertEqual(done.split('.')[-5:-1], prefix.split('.')[-5:-1])
        self.assertTrue(self.restore(done, response_id=reply['id']).terminal)

    def test_sparse_identity_learns_omitted_fields_but_pins_explicit_null(self):
        for first in ({}, dict(conversation=None)):
            cursor = ResponseStreamCursor()
            start = dict(self.created, response=dict(id='resp_a', **first))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal([start], cursor=cursor)
            saved = self.restore(cursor.checkpoint(**self.auth))
            active = dict(id='resp_a', conversation=dict(id='conv_private'))
            event = dict(type='response.in_progress', sequence_number=1, response=active)
            error = 'response identity' if first else 'before a terminal'
            with self.assertRaisesRegex(ResponseStreamProtocolError, error):
                read_response_terminal([event], cursor=saved)
            self.assertEqual(saved.sequence_number, 0 if first else 1)
            token = saved.checkpoint(**self.auth)
            self.assertNotIn('conv_private', token)
            self.assertEqual(self.restore(token).checkpoint(**self.auth), token)

    def test_saved_prompt_settings_reject_terminal_drift(self):
        frames = PromptBindingTests.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor)
        token = cursor.checkpoint(**self.auth)
        self.assertTrue(token.startswith('q4t_rc3.'))
        self.assertNotIn(reply['prompt']['id'], token)
        for patch in (dict(tool_choice='auto'), dict(parallel_tool_calls=True),
                      dict(max_tool_calls=2), dict(text=dict(format=dict(type='json_object')))):
            resumed = self.restore(token, response_id=reply['id'])
            tail = [*frames[3:-1], dict(frames[-1], response=dict(reply, **patch))]
            with self.subTest(patch=patch), self.assertRaisesRegex(
                    ResponseStreamProtocolError, 'Prompt tool setting changed'):
                read_response_terminal(tail, request=request, cursor=resumed)
            self.assertEqual(resumed.checkpoint(**self.auth), token)
        self.assertIs(read_response_terminal(frames[3:], request=request, cursor=cursor), reply)
        self.assertEqual(cursor.checkpoint(**self.auth).split('.')[9:13], token.split('.')[9:13])

    def test_inherited_prompt_format_rejects_malformed_or_missing_native_echo(self):
        frames = PromptBindingTests.frames()
        reply = frames[-1]['response']
        request = dict(prompt=dict(id=reply['prompt']['id']), stream=True)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:3], request=request, cursor=cursor)
        token = cursor.checkpoint(**self.auth)
        for text in (None, [], {}, dict(format=None), dict(format={}), dict(format=dict(type='other'))):
            cursor = self.restore(token, response_id=reply['id'])
            tail = [*frames[3:-1], dict(frames[-1], response=dict(reply, text=text))]
            with self.subTest(text=text), self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt text'):
                read_response_terminal(tail, request=request, cursor=cursor)
            self.assertEqual(cursor.checkpoint(**self.auth), token)

    def test_slim_prompt_learns_null_then_keeps_it_across_another_restart(self):
        prompt = dict(id='pmpt_docs', version='1')
        request = dict(stream=True, prompt=prompt)
        start = dict(id='resp_a', prompt=prompt, status='in_progress', output=[])
        cursor = ResponseStreamCursor()
        for index, (kind, settings, version) in enumerate((
                ('created', {}, 'q4t_rc1'), ('in_progress', dict(max_tool_calls=None), 'q4t_rc2'))):
            event = dict(type='response.'+kind, sequence_number=index, response=dict(start, **settings))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal([event], request=request, cursor=cursor)
            token = cursor.checkpoint(**self.auth)
            self.assertEqual(token.split('.')[0], version)
            cursor = self.restore(token)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Prompt tool setting changed'):
            read_response_terminal([dict(type='response.completed', sequence_number=2,
                response=dict(start, status='completed', max_tool_calls=2))], request=request, cursor=cursor)
        self.assertEqual(cursor.checkpoint(**self.auth), token)

    async def test_pending_call_keeps_prompt_and_closes_verified_terminal(self):
        frames = PromptBindingTests.frames()
        final = frames[-1]['response']
        request = dict(prompt=dict(id=final['prompt']['id']), stream=True, background=True)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames[:-1], cursor=cursor, request=request)
        token = cursor.checkpoint(**self.auth)
        self.assertNotIn(final['prompt']['id'], token)
        restored = self.restore(token, response_id=final['id'])
        self.assertEqual((restored.sequence_number, restored.prompt_version, restored.terminal), (2, '1', False))
        other = dict(final, prompt=dict(final['prompt'], version='2'))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prompt'):
            read_response_terminal([], request=request, cursor=restored, retrieve_stored=lambda _: other)
        self.assertEqual(restored.checkpoint(**self.auth), token)

        async def suffix():
            for event in frames[3:]:
                yield event

        self.assertIs(await read_response_terminal_async(suffix(), request=request, cursor=restored), final)
        done = self.restore(restored.checkpoint(**self.auth), response_id=final['id'])
        self.assertTrue(done.terminal)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'after terminal'):
            await read_response_terminal_async(None, cursor=done, request=request,
                                               retrieve_stored=lambda _: self.fail('unexpected GET'))

    def test_output_and_resume_checks_survive_restore(self):
        running = dict(self.created, type='response.in_progress', sequence_number=1)
        delta = dict(type='response.output_text.delta', sequence_number=1, delta='secret')
        for event in (running, delta):
            cursor = self.restore(self.prefix(event).checkpoint(**self.auth))
            self.assertEqual(cursor.saw_output, event == delta)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'transition'):
                read_response_terminal([dict(running, sequence_number=2)], cursor=cursor)
        request = dict(stream=True, text=dict(format=dict(type='json_object'), verbosity='low'))
        token = self.prefix(request=request).checkpoint(**self.auth)
        for key, value in dict(stream=False, include=[], moderation={}, model='new', top_logprobs=1,
                               q4t_audio={}, prompt_cache_options={}, text=None, tools=[]).items():
            with self.subTest(key=key), self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                read_response_terminal([], request={**request, key:value}, cursor=self.restore(token),
                                       retrieve_stored=lambda _: self.fail('unexpected GET'))


class ResponseUsageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cost = dict(input_tokens=8, output_tokens=2, total_tokens=10,
                         input_tokens_details=dict(cached_tokens=5, cache_write_tokens=3),
                         output_tokens_details=dict(reasoning_tokens=2))
        self.response = dict(object='response', id='r', status='completed', created_at=1,
                             output=[], prompt_cache_options={}, usage=self.cost)

    def test_reasoning_projection_uses_creation_and_lookup_selectors(self):
        selected = ['reasoning.encrypted_content']
        item = dict(id='rs', type='reasoning', status='completed', summary=[],
                    content=[dict(type='reasoning_text', text='✓')])
        clear = dict(self.response, output=[item])
        sealed = dict(self.response, output=[dict(item, encrypted_content='opaque')])
        for original, retrieved, expected in [(selected, None, sealed), (selected, [], clear),
                                              ([], selected, clear), (selected, selected, sealed)]:
            opts = dict(request=dict(include=original), retrieval_include=retrieved)
            self.assertIs(read_response_resource(expected, **opts), expected)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'reasoning projection'):
                read_response_resource(clear if expected is sealed else sealed, **opts)
        partial = dict(sealed, status='incomplete')
        self.assertIs(read_response_resource(partial, request={}), partial)

    def test_usage_and_legacy_projection(self):
        for status in ('completed', 'incomplete'):
            resource = dict(self.response, status=status)
            self.assertIs(read_response_resource(resource), resource)
            for key in ('input_tokens', 'output_tokens', 'total_tokens',
                        'input_tokens_details', 'output_tokens_details'):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(dict(resource, usage={k: v for k, v in self.cost.items() if k != key}))
            for value in (None, [], dict(self.cost, total_tokens=11)):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(dict(resource, usage=value))
            del resource['usage']
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource)
        # SDK defaults do not mean an old stored object supplied cache options.
        legacy = SimpleNamespace(**self.response, model_fields_set={'usage', 'created_at'})
        legacy.usage = dict(self.cost, input_tokens_details=dict(cached_tokens=8))
        self.assertIs(read_response_resource(legacy), legacy)
        legacy.model_fields_set.add('prompt_cache_options')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(legacy)

    def test_count_bounds_even_if_the_sum_matches(self):
        for key, changes in (
                ('input_tokens_details', dict(cached_tokens=6, cache_write_tokens=3)),
                ('input_tokens_details', dict(cached_tokens=1, cache_write_tokens=None)),
                ('input_tokens_details', dict(cached_tokens=False, cache_write_tokens=0)),
                ('output_tokens_details', dict(reasoning_tokens=3)),
                ('output_tokens_details', dict(reasoning_tokens=0.5))):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, usage=dict(self.cost, **{key: changes})))
        for output in (True, -1, 2**53 - 8, '2'):
            bad = dict(self.cost, output_tokens=output, total_tokens=8 + int(output),
                       output_tokens_details=dict(reasoning_tokens=0))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, usage=bad))

    def test_non_success_may_have_unknown_usage(self):
        for status in ('failed', 'cancelled'):
            resource = dict(self.response, status=status, usage=None)
            self.assertIs(read_response_resource(resource), resource)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(resource, usage=dict(self.cost, total_tokens=0)))
        active = dict(self.response, status='in_progress', usage=None)
        event = dict(type='response.created', response=active, sequence_number=0)
        terminal = dict(type='response.completed', response=self.response, sequence_number=1)
        self.assertIs(read_response_terminal([event, terminal]), self.response)
        active['usage'] = dict(self.cost, total_tokens=11)
        cursor = ResponseStreamCursor()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([event, terminal], cursor=cursor)
        self.assertIsNone(cursor.sequence_number)

    async def test_bad_usage_does_not_commit_or_retry(self):
        calls = []
        cursor = ResponseStreamCursor('r', 4)
        invalid = dict(self.response, usage=dict(self.cost, total_tokens=0))

        async def retrieve(key):
            calls.append(key)
            return invalid

        async def events(*resources):
            for item in resources:
                yield dict(type='response.completed', response=item, sequence_number=5)

        for stream in (events(invalid), events()):
            with self.assertRaises(ResponseStreamProtocolError) as caught:
                await read_response_terminal_async(stream, cursor=cursor, retrieve_stored=retrieve)
            self.assertEqual((caught.exception.response_id, cursor.sequence_number), ('r', 4))
        self.assertEqual(calls, ['r'])
        self.assertIs(await read_response_terminal_async(events(self.response), cursor=cursor),
                      self.response)
        self.assertEqual(cursor.sequence_number, 5)


def check_progress_resume(test, events, request):
    """An observed progress-only prefix cannot account for any missing output."""
    rid = events[0]['response']['id']
    auth = CheckpointTests.auth
    for phase in ('created', 'queued', 'in_progress'):
        prefix = [events[0]]
        if phase != 'created':
            prefix.append(dict(type='response.' + phase, response=dict(id=rid),
                               sequence_number=1))
        original = ResponseStreamCursor()
        # A transport loss can occur after an uncommitted output event.
        opening = dict(events[1], sequence_number=len(prefix))
        with test.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([*prefix, opening], request=request, cursor=original)
        test.assertEqual(original.sequence_number, len(prefix) - 1)
        token = original.checkpoint(**auth)
        restored = ResponseStreamCursor.from_checkpoint(token, response_id=rid, **auth)
        def renumber(tail):
            return [dict(event, sequence_number=i) for i, event in enumerate(tail, len(prefix))]

        for cursor in (original, restored):
            for tail in (events[-1:], events[2:]):
                replay = renumber(tail)
                for position, frames in ((None, prefix + replay), (cursor, replay)):
                    with test.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal(frames, request=request, cursor=position,
                                               retrieve_stored=lambda _: test.fail('unexpected GET'))
                test.assertEqual(cursor.checkpoint(**auth), token)
            value = read_response_terminal(renumber(events[1:]), request=request, cursor=cursor)
            test.assertIs(value, events[-1]['response'])
            test.assertTrue(cursor.terminal)


class ResponseTextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = dict(extra_body={'stream': True})
        message = dict(type='message', id='msg_a', role='assistant')
        item = dict(message, content=[dict(type='output_text', text='答案🌱'),
                                      dict(type='refusal', refusal='拒绝')])
        self.response = dict(object='response', id='resp_a', status='completed',
                             output=[dict(type='reasoning'), item])
        self.events = [
            dict(type='response.created', response=dict(id='resp_a')),
            dict(type='response.output_item.added', output_index=1, item=dict(message, content=[]))]
        for n, part in enumerate(item['content']):
            tag = part['type']
            key = 'text' if n == 0 else 'refusal'
            position = dict(output_index=1, content_index=n, item_id=item['id'])
            self.events.extend([
                dict(position, type='response.content_part.added', part=dict(part, **{key: ''})),
                dict(position, type='response.' + tag + '.delta', delta=part[key]),
                dict(position, type='response.' + tag + '.done', **{key: part[key]}),
                dict(position, type='response.content_part.done', part=dict(part))])
        self.events.extend([dict(type='response.output_item.done', output_index=1, item=item),
                            dict(type='response.completed', response=self.response)])
        for seq, event in enumerate(self.events):
            event['sequence_number'] = seq

    def test_message_resume_from_progress_needs_full_output(self):
        check_progress_resume(self, self.events, self.request)

    def test_failure_preserves_partial_messages_and_refusals(self):
        prefix = self.events[:8]
        saved = dict(self.response, status='failed')
        final = dict(type='response.failed', sequence_number=len(prefix), response=saved)
        for change in ('text', 'refusal', 'id', 'agent', 'role', 'drop', 'position'):
            other = deepcopy(saved)
            message = other['output'][1]
            if change == 'text':
                message['content'][0]['text'] = '改写'
            elif change == 'refusal':
                message['content'][1]['refusal'] = '改写'
            elif change == 'drop':
                other['output'] = []
            elif change == 'position':
                other['output'].reverse()
            else:
                message[change] = dict(agent_name='worker') if change == 'agent' else 'other'
            for lookup in (False, True):
                cursor = ResponseStreamCursor()
                events = prefix if lookup else prefix + [dict(final, response=other)]
                with self.subTest(change=change, lookup=lookup), self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(events, request=self.request, cursor=cursor,
                        retrieve_stored=lambda _: other if lookup else self.fail('unexpected GET'))
                self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
                self.assertIs(read_response_terminal(prefix[1:] + [final], request=self.request,
                                                      cursor=cursor), saved)
                self.assertTrue(cursor.terminal)
        # A separate minimal failure has no observed interval to bind.
        saved['output'] = []
        self.assertIs(read_response_resource(saved, request=self.request), saved)

    def test_failure_preserves_scores_and_projected_citations(self):
        self.scores()
        self.events[1]['item']['status'] = 'in_progress'
        self.response['output'][1]['status'] = 'incomplete'
        result = dict(self.response, status='failed')
        events = self.events[:4] + [dict(type='response.failed', sequence_number=4, response=result)]
        cancelled = dict(result, status='cancelled')

        def lookup():
            return read_response_terminal(events[:-1], request=self.request, retrieve_stored=lambda _: cancelled)

        self.assertIs(read_response_terminal(events, request=self.request), result)
        self.assertIs(lookup(), cancelled)
        result['output'][1]['content'][0]['logprobs'][0]['logprob'] = -2
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request)
        with self.assertRaises(ResponseStreamProtocolError):
            lookup()
        ref = dict(type='url_citation', url='https://q4t.invalid/a', title='原文', start_index=0, end_index=1)
        result['output'][1]['content'][0]['annotations'] = [ref]
        notice = dict(type='response.output_text.annotation.added', output_index=1, content_index=0,
                      annotation_index=0, item_id='msg_a', annotation=deepcopy(ref), sequence_number=3)
        sequence = [notice, events[-1]]
        self.assertIs(read_response_terminal(sequence, cursor=ResponseStreamCursor('resp_a', 2)), result)

        def projected_lookup():
            return read_response_terminal([notice], cursor=ResponseStreamCursor('resp_a', 2),
                                          retrieve_stored=lambda _: cancelled)

        self.assertIs(projected_lookup(), cancelled)
        item = result['output'][1]
        item['agent'] = dict(agent_name='root/child')
        self.assertIs(projected_lookup(), cancelled)  # Legacy notice omits the speaker.
        notice['agent'] = dict(item['agent'])
        self.assertIs(projected_lookup(), cancelled)
        item['agent'] = dict(agent_name='root/other')
        cursor = ResponseStreamCursor('resp_a', 2)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(sequence, cursor=cursor, request={})
        self.assertEqual(cursor.sequence_number, 2)
        with self.assertRaises(ResponseStreamProtocolError):
            projected_lookup()
        item['agent'] = notice['agent']
        ref['title'] = '改写'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(sequence, cursor=ResponseStreamCursor('resp_a', 2))
        with self.assertRaises(ResponseStreamProtocolError):
            projected_lookup()

    def test_cancelled_lookup_preserves_the_observed_interval(self):
        self.events[1]['item']['status'] = 'in_progress'
        self.response['status'] = 'cancelled'
        message = self.response['output'][1]
        message['status'] = 'incomplete'
        message['content'][0]['text'] += '，后续'
        get = lambda _: self.response
        prefix = self.events[:4]
        self.assertIs(read_response_terminal(prefix, request=self.request, retrieve_stored=get), self.response)
        for patch in [dict(status='failed'), dict(id='msg_b'), dict(agent=dict(agent_name='other')),
                      dict(role='user'), dict(content=[]), dict(content=[dict(type='output_text', text='前置答案🌱')])]:
            saved = dict(self.response, output=[{}, dict(message, **patch)])
            cursor = ResponseStreamCursor()
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(prefix, request=self.request, cursor=cursor, retrieve_stored=lambda _: saved)
            self.assertEqual(cursor.sequence_number, 0)
        message['content'][0]['text'] = self.events[3]['delta']
        message['content'][1]['refusal'] = '替换'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:8], request=self.request, retrieve_stored=get)

    def test_cancelled_reasoning_open_and_resumed(self):
        item = dict(type='reasoning', id='rs', status='in_progress', summary=[])
        saved = dict(self.response, status='cancelled', output=[item])
        lookup = lambda _: saved
        opened = dict(self.events[1], output_index=0, item=deepcopy(item))
        self.assertIs(read_response_terminal([self.events[0], opened], request=self.request,
                                             retrieve_stored=lookup), saved)
        delta = dict(type='response.reasoning_summary_text.delta', item_id='rs', summary_index=0,
                     output_index=0, delta='片段', sequence_number=4)
        item['summary'] = [dict(type='summary_text', text='第一片段结束')]
        cursor = ResponseStreamCursor('resp_a', 3)
        self.assertIs(read_response_terminal([delta], cursor=cursor, request=self.request,
                                             retrieve_stored=lookup), saved)
        item['summary'][0]['text'] = '替换'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([delta], cursor=cursor, request=self.request, retrieve_stored=lookup)
        self.assertEqual(cursor.sequence_number, 3)

    def test_foreground_lookup_checks_defaults_without_expanding_partial_options(self):
        saved = dict(self.response, background=False, store=True, metadata={}, tool_choice='auto',
                     parallel_tool_calls=True, max_tool_calls=None, tools=[])
        partial = dict(stream=True)
        for prompt in (False, True):
            selector = dict(prompt=dict(id='pmpt_a')) if prompt else dict(input='Q')
            base = dict(saved, prompt=dict(id='pmpt_a', version='1'), tool_choice='none',
                        parallel_tool_calls=False, max_tool_calls=2) if prompt else saved
            for patch in ({}, dict(metadata={'actor':'other'}), dict(store=False), dict(background=True),
                          *(() if prompt else (dict(tool_choice='none'), dict(parallel_tool_calls=False),
                                                dict(max_tool_calls=1), dict(tools=[dict(type='function', name='f')])))):
                body = dict(stream=True, **selector)
                observed = []
                def events():
                    body.update(patch)
                    yield self.events[0]
                def lookup(rid):
                    observed.append(rid)
                    return dict(base, **patch)
                with self.subTest(prompt=prompt, patch=patch):
                    if patch:
                        with self.assertRaises(ResponseStreamProtocolError):
                            read_response_terminal(events(), request=body, retrieve_stored=lookup)
                    else:
                        self.assertEqual(read_response_terminal(events(), request=body, retrieve_stored=lookup), base)
                    self.assertEqual(observed, ['resp_a'])
        nulls = dict(input='Q', stream=True, store=None, background=None, metadata=None,
                     parallel_tool_calls=None, max_tool_calls=None)
        self.assertIs(read_response_terminal(self.events[:1], request=nulls, retrieve_stored=lambda _:saved), saved)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:1], request=nulls,
                                   retrieve_stored=lambda _:dict(saved, parallel_tool_calls=False))
        projected = dict(saved, background=True, metadata={'actor':'a'}, tool_choice='none')
        self.assertIs(read_response_terminal(self.events[:1], request=partial,
                                             retrieve_stored=lambda _:projected), projected)

    async def test_buffered_lookup_checks_the_same_response_before_parsing(self):
        saved = dict(self.response, background=False, store=True, metadata={})
        request = dict(stream=True, input='Q')
        calls = []

        class Buffered:
            def __init__(self, data):
                self.http_response = SimpleNamespace(status_code=200, content=data,
                    headers={'content-type':'Application/JSON; charset=utf-8'})

            def parse(self):
                calls.append('parse')
                return saved

        source = json.dumps(saved).encode()
        for sync in (True, False):
            for data in (source, b'{"id":"resp_other",' + source[1:], b'{}{}', b'{"metadata":NaN}'):
                calls.clear()
                reply = Buffered(data)
                def lookup(rid):
                    calls.append(rid)
                    return reply
                async def get(rid):
                    return lookup(rid)
                async def events():
                    yield self.events[0]
                async def read():
                    if sync:
                        return read_response_terminal(self.events[:1], request=request, retrieve_stored=lookup)
                    return await read_response_terminal_async(events(), request=request, retrieve_stored=get)
                if data == source:
                    self.assertIs(await read(), saved)
                    self.assertEqual(calls, ['resp_a', 'parse'])
                else:
                    with self.assertRaises(ResponseStreamProtocolError) as caught:
                        await read()
                    self.assertEqual(caught.exception.response_id, 'resp_a')
                    self.assertEqual(calls, ['resp_a'])
                self.assertEqual(reply.http_response.headers['content-type'], 'Application/JSON; charset=utf-8')

    def test_buffered_lookup_keeps_decoded_resources_and_parser_exceptions(self):
        saved = dict(self.response, background=False, store=True, metadata={})
        def read(reply):
            return read_response_terminal(self.events[:1], request=dict(stream=True, input='Q'),
                                          retrieve_stored=lambda _: reply)
        for reply in (dict(saved, parse='value', http_response={}),
                      SimpleNamespace(**saved, parse=lambda:self.fail('parsed twice'), http_response={})):
            self.assertIs(read(reply), reply)
        failure = ValueError('SDK parse failed')
        class Buffered:
            http_response = SimpleNamespace(status_code=200, content=json.dumps(saved).encode(),
                                             headers={'content-type':'application/json'})
            def parse(self):
                raise failure
        with self.assertRaises(ValueError) as caught:
            read(Buffered())
        self.assertIs(caught.exception, failure)
        class Unbuffered(Buffered):
            async def parse(self):
                raise AssertionError('wrong API')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'buffered'):
            read(Unbuffered())

    def test_instructions_alone_bind_direct_calls_and_result_handoff(self):
        for family, fields in [('function', dict(arguments='{}')), ('custom', dict(input='Q'))]:
            tag = 'function_call' if family == 'function' else 'custom_tool_call'
            call = dict(type=tag, call_id='call_a', name='read', id='item_a',
                        status='completed', **fields)
            saved = dict(self.response, instructions='Q', metadata={}, store=True, background=False,
                         output=[call], tools=[], tool_choice='auto', parallel_tool_calls=True, max_tool_calls=None)
            for source in (dict(instructions='Q'), dict(extra_body=dict(instructions='Q'))):
                original = deepcopy(source)
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(saved, request=source)
                with self.assertRaises(ResponseStreamProtocolError):
                    response_tool_outputs(saved, dict(call_a='ok'), request=source, response_id='resp_a')
                self.assertEqual(source, original)
            tools = [dict(type=family,name='read')]
            echoed = dict(saved, tools=tools)
            request = dict(instructions='Q', tools=tools)
            self.assertEqual(response_client_calls(echoed, request=request), [call])
            outputs = response_tool_outputs(echoed, dict(call_a='ok'), request=request, response_id='resp_a')
            self.assertEqual(outputs, [dict(type=tag+'_output', call_id='call_a', output='ok')])
            self.assertNotIn('input', request)
            for request in ({}, dict(instructions=None), dict(temperature=None)):
                self.assertEqual(response_client_calls(saved, request=request), [call])

    def test_instructions_only_uses_empty_local_catalog_without_changing_cursor(self):
        body = dict(instructions='Q', stream=True)
        original = deepcopy(body)
        resource = dict(self.response, instructions='Q')
        self.assertIs(read_response_resource(resource, request=body), resource)
        for patch in (dict(metadata={'actor':'x'}), dict(background=True), dict(store=False),
                      dict(tool_choice='none'), dict(parallel_tool_calls=False), dict(max_tool_calls=1)):
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(resource, **patch), request=body)
        first = dict(self.events[0], sequence_number=0)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([first], cursor=cursor, request=body)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
            read_response_terminal([], cursor=cursor, request=dict(body, input=[]))
        self.assertEqual((cursor.sequence_number, body), (0, original))

    def test_foreground_stream_can_start_with_instructions_or_history(self):
        saved = dict(self.response, background=False, store=True, metadata={}, tool_choice='auto',
                     parallel_tool_calls=True, max_tool_calls=None, tools=[])
        call = dict(type='function_call', id='fc_one', name='read', arguments='{}',
                    call_id='call_one', status='completed')
        for source in (dict(instructions='Q'), dict(previous_response_id='resp_prev'),
                       dict(conversation=dict(id='conv_prev'))):
            body = dict(stream=True, **source)
            original = deepcopy(body)
            base = dict(saved, **source)
            patches = [dict(metadata={'actor':'other'}), dict(tool_choice='none'),
                       dict(parallel_tool_calls=False), dict(max_tool_calls=1),
                       dict(prompt=dict(id='pmpt_extra', version='1'))]
            if 'instructions' in source:
                patches.extend([dict(previous_response_id='resp_extra'), dict(conversation=dict(id='conv_extra')),
                                dict(output=[call])])
            def read(reply):
                return read_response_terminal(self.events[:1], request=body, retrieve_stored=lambda _:reply)
            self.assertIs(read(base), base)
            for patch in patches:
                with self.subTest(body=body, patch=patch), self.assertRaises(ResponseStreamProtocolError):
                    read(dict(base, **patch))
            self.assertEqual(body, original)

    def test_fresh_input_binds_operation_defaults_before_delivery(self):
        for body in (dict(input='Q'), dict(model='q', input=[]),
                     dict(model='q', previous_response_id='resp_prior')):
            saved = dict(self.response, model='q', metadata={}, store=True, background=False,
                         previous_response_id=body.get('previous_response_id'), tool_choice='auto', tools=[])
            self.assertIs(read_response_resource(saved, request=body), saved)
            for patch in (dict(metadata={'actor':'x'}), dict(background=True), dict(store=False),
                          dict(tool_choice='none'), dict(tools=[dict(type='function', name='read')])):
                with self.subTest(body=body, patch=patch), self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(dict(saved, **patch), request=body)
            self.assertIs(read_response_resource(saved, request=dict(body, background=None,
                                                                      metadata=None, store=None)), saved)

    def test_fresh_projection_keeps_stricter_local_tool_limits(self):
        for source in (dict(model='q', input='Q'), dict(instructions='Q')):
            partial = dict(self.response, model='q', instructions=source.get('instructions'),
                           parallel_tool_calls=True, max_tool_calls=64)
            body = dict(source, parallel_tool_calls=False, max_tool_calls=1)
            self.assertIs(read_response_resource(partial, request=body), partial)
            self.assertIs(read_response_resource(dict(partial, max_tool_calls=None), request=body)['output'],
                          partial['output'])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool limits'):
                read_response_resource(dict(partial, max_tool_calls=1), request=dict(source, max_tool_calls=2))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool limits'):
                read_response_resource(partial, request=source)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool limits'):
                read_response_terminal([dict(type='response.created', response=dict(id='resp_a',
                    max_tool_calls=64), sequence_number=0)], request=dict(body, stream=True),
                    retrieve_stored=lambda _: self.fail('unexpected lookup'))

    def test_foreground_rejects_sparse_queue_and_prior_queued_cursor(self):
        snapshots = [dict(type='response.'+status, response=dict(id='resp_a'), sequence_number=i)
                     for i, status in enumerate(('created', 'queued'))]
        body = dict(input='Q', stream=True)
        def unexpected(*args):
            self.fail('unexpected lookup')
        for options in (body, dict(stream=True, background=False), dict(stream=True, background=None)):
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Queued'):
                read_response_terminal(snapshots, cursor=cursor, request=options, retrieve_stored=unexpected)
            self.assertEqual(cursor.sequence_number, 0)
        for options in (dict(stream=True), dict(body, background=True)):
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal(snapshots, cursor=cursor, request=options)
            self.assertEqual(cursor.sequence_number, 1)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Queued'):
            read_response_terminal(snapshots, cursor=cursor, request=body)
        self.assertEqual(cursor.sequence_number, 0)
        # Standalone 7f52e9106229 saved the same prefix at position 1.
        token = ('q4t_rc1.1.0.queued.-.-.-.-.'
                 'd3ce5f3d785cfe081773f4914fbdb4e539ebe2c51c2d8b0207ee58bed5abb08c.'
                 '4ae5513bd18672717a726ddca6ad99ffeab4af1145b6689da6908dba4f14f492')
        cursor = ResponseStreamCursor.from_checkpoint(token, key=bytes(32), scope='test', response_id='resp_a')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Queued'):
            read_response_terminal([], cursor=cursor, request=body, retrieve_stored=unexpected)
        self.assertEqual(cursor.sequence_number, 1)

        from unittest.mock import Mock
        sdk = Mock()
        for replay in (resume_stored_response, replay_stored_response):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Queued'):
                replay(sdk, body, cursor=cursor)
        sdk.with_options.assert_not_called()

    def test_stored_replay_rejects_queue_without_status(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        sdk = Mock()
        saved = dict(id='resp_a', background=False, store=True, metadata={})
        snapshots = [dict(type='response.'+status, response=saved, sequence_number=i)
                     for i, status in enumerate(('created', 'queued'))]
        for queued_id in ('resp_a', 'resp_other'):
            snapshots[1]['response'] = dict(saved, id=queued_id)
            for replay in (resume_stored_response, replay_stored_response):
                cursor = ResponseStreamCursor('resp_a')
                sdk.with_options.return_value.responses.retrieve.return_value = nullcontext(snapshots)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Queued') as caught:
                    replay(sdk, dict(stream=True, input='Q'), cursor=cursor)
                self.assertEqual(caught.exception.response_id, 'resp_a')
                self.assertEqual(cursor.response_id, 'resp_a')
                self.assertEqual(cursor.sequence_number, 0 if replay is resume_stored_response else None)

    def test_foreground_prompt_rejects_queued_snapshot_before_lookup(self):
        first = PromptBindingTests.frames()[0]
        request = dict(prompt=dict(id=first['response']['prompt']['id']), stream=True)
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Queued'):
            read_response_terminal([first], cursor=cursor, request=request,
                                   retrieve_stored=lambda _:self.fail('unexpected lookup'))
        self.assertIsNone(cursor.sequence_number)

    async def test_background_lookup_freezes_settings_before_iterating(self):
        settings = dict(background=True, store=False, metadata={'client': 'a'}, temperature=0,
                        top_p=0.5, instructions='查表', max_output_tokens=20)
        saved = dict(self.response, **settings, status='cancelled', output=[])
        for patch in ({}, dict(store=True), dict(background=False), dict(metadata={'client': 'b'}),
                      dict(temperature=True), dict(max_output_tokens=10), dict(top_p=1), dict(instructions='改写')):
            body = dict(stream=True, **deepcopy(settings))
            async def events():
                body['metadata']['client'] = 'b'
                body['max_output_tokens'] = 10
                yield self.events[0]
            async def lookup(rid):
                self.assertEqual(rid, 'resp_a')
                return dict(saved, **patch)
            read = read_response_terminal_async(events(), request=dict(extra_body=body), retrieve_stored=lookup)
            if patch:
                with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                    await read
            else:
                self.assertEqual(await read, saved)

    async def test_reasoning_summary_held_through_async_lookup(self):
        position = dict(output_index=0, item_id='rs', summary_index=0)
        part = dict(type='summary_text', text='片段🌱')
        item = dict(type='reasoning', id='rs', status='completed', summary=[part])
        response = dict(self.response, output=[item])
        events = [dict(position, type='response.reasoning_summary_text.delta', delta='🌱'),
                  dict(position, type='response.reasoning_summary_text.done', text=part['text']),
                  dict(position, type='response.reasoning_summary_part.done', part=part),
                  dict(type='response.output_item.done', output_index=0, item=item),
                  dict(type='response.completed', response=response)]
        for n, event in enumerate(events, 6):
            event['sequence_number'] = n

        async def get(rid):
            self.assertEqual(rid, 'resp_a')
            return response

        async def prefix():
            yield dict(events[0], delta='wrong')

        cursor = ResponseStreamCursor('resp_a', 5)
        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(prefix(), request=self.request, cursor=cursor,
                                               retrieve_stored=get)
        for slot, patch in [(0, dict(summary_index=True)), (1, dict(text='other')),
                            (2, dict(part=dict(part, type='reasoning_text'))),
                            (3, dict(item=dict(item, status='in_progress')))]:
            copy = list(events)
            copy[slot] = dict(copy[slot], **patch)
            with self.subTest(slot=slot), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(copy, request=self.request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 5)
        self.assertIs(read_response_terminal(events, request=self.request, cursor=cursor), response)
        self.assertEqual(cursor.sequence_number, 10)

    async def test_sandbox_uses_unicode_offsets_and_decodes_exactly_once(self):
        marker = 'sandbox:/mnt/data/报告%2F%F0%9F%8C%B1%20%2520.txt'
        ref = dict(type='container_file_citation', container_id='box', file_id='f',
                   filename='🌱 %20.txt', start_index=3, end_index=3 + len(marker))
        part = self.response['output'][1]['content'][0]
        part.update(text='证😀(' + marker + ')', annotations=[ref])
        tool = dict(type='code_interpreter_call', id='ci', code='pass', outputs=None,
                    container_id='box', status='completed')
        self.response['output'][0] = tool
        self.assertIs(read_response_resource(self.response), self.response)
        # Repeated links can use different encodings but cannot change ID.
        second = marker.replace('%2F', '/')
        part['text'] += ' ' + second
        again = dict(ref, start_index=len(part['text']) - len(second), end_index=len(part['text']))
        part['annotations'].append(again)
        self.assertIs(read_response_resource(self.response), self.response)
        for patch in (dict(file_id='other'), dict(start_index=3, end_index=ref['end_index']),
                      dict(container_id='missing'), dict(filename='../report')):
            part['annotations'][1] = dict(again, **patch)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response)
        part['annotations'] = [ref]
        for path in ('%FF', 'broken%', 'broken%1', 'a%0A', '../x', 'a/%2e%2e/x', 'a//b', 'a:b', 'a\\b',
                     'a%00b', 'a%2fb/', 'a b', 'x' * 1025, 'other.txt'):
            part['text'] = '证😀(sandbox:/mnt/data/' + path + ')'
            ref['end_index'] = len(part['text']) - 1
            ref['filename'] = 'expected.txt' if path == 'other.txt' else path.split('/')[-1] or 'b'
            with self.subTest(path=path), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response)
        part['text'] = 'sandbox:/mnt/data/' + '界' * 340 + '.txt'
        ref.update(filename='界' * 340 + '.txt', start_index=0, end_index=len(part['text']))
        self.assertIs(read_response_resource(self.response), self.response)
        part['text'] += 'x'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response)
        part['text'] = part['text'][:-1]
        cursor = ResponseStreamCursor('resp_a')
        async def frames():
            yield self.events[0]
            yield dict(type='response.completed', sequence_number=1, response=self.response)
        ref['container_id'] = 'unrelated'
        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(frames(), cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)

    def test_container_source_must_precede_the_message_and_survive_recovery(self):
        url = 'sandbox:/mnt/data/report.txt'
        ref = dict(type='container_file_citation', container_id='box', file_id='f',
                   filename='report.txt', start_index=0, end_index=len(url))
        message = self.response['output'][1]
        message['content'][0].update(text=url, annotations=[ref])
        caller = dict(type='program', caller_id='parent')
        call = dict(type='shell_call', id='sh', call_id='c', caller=caller, status='completed',
                    action=dict(commands=['pwd']), environment=dict(type='container_reference', container_id='box'))
        result = dict(type='shell_call_output', id='out', call_id='c', caller=caller, status='completed',
                      output=[dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])
        parent = dict(type='program_output', call_id='parent', id='po', status='completed', result=url)
        program = dict(type='program', id='p', call_id='parent', code='text(42)', fingerprint='seal')
        self.response['output'] = [result, parent, message]
        request = dict(input=[program, call])
        self.assertIs(read_response_resource(self.response, request=request), self.response)
        self.assertIs(read_response_resource(self.response), self.response)
        for bad in ([message, call, result, parent], [call, message], [result, message],
                    [dict(call, environment={'type': 'local'}), result, parent, message],
                    [result, dict(parent, call_id='other'), message]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, output=bad))
        def frames():
            call['environment']['container_id'] = 'changed'
            yield self.events[0]
        self.assertIs(read_response_terminal(frames(), request=request,
                                             retrieve_stored=lambda _: self.response), self.response)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=request)
        # One omitted call cannot authorize a second, unrelated workspace.
        message['content'].append(dict(type='output_text', text=url, annotations=[dict(ref, container_id='other')]))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response)

    def test_citation_uri_in_terminal_stream_and_retrieval(self):
        ref = dict(type='url_citation', title='来源', start_index=1, end_index=3)
        self.events[5]['part']['annotations'] = [ref]
        self.response['output'][1]['content'][0]['annotations'] = [ref]
        self.events.insert(4, dict(type='response.output_text.annotation.added', item_id='msg_a',
                                   output_index=1, content_index=0, annotation_index=0, annotation=ref))
        for number, event in enumerate(self.events):
            event['sequence_number'] = number
        ref['url'] = 'x:' + '界' * 2730
        self.assertIs(read_response_terminal(self.events, request=self.request), self.response)
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        for bad in (ref['url'] + 'a', '../docs', 'x:y\n', 'a_b:c', '1x:a', 'x:\x7f'):
            ref['url'] = bad
            with self.subTest(bad=bad[:15]):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(self.events, request=self.request)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(self.response, request=self.request)
                cursor = ResponseStreamCursor('resp_a', 3)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal([self.events[4]], request=self.request, cursor=cursor,
                                           retrieve_stored=lambda _: self.response)
                self.assertEqual(cursor.sequence_number, 3)

    async def test_projected_citations_bind_position_owner_and_stored_text(self):
        ref = dict(type='url_citation', url='https://q4t.invalid/a', title='原文',
                   start_index=1, end_index=3)
        part = self.response['output'][1]['content'][0]
        part['annotations'] = [ref]
        self.events[5]['part']['annotations'] = [ref]
        notice = dict(type='response.output_text.annotation.added', output_index=1,
                      content_index=0, annotation_index=0, item_id='msg_a',
                      annotation=deepcopy(ref), sequence_number=4)
        self.events.insert(4, notice)
        for seq, event in enumerate(self.events):
            event['sequence_number'] = seq
        self.assertIs(read_response_terminal(self.events), self.response)
        self.assertIs(read_response_resource(self.response), self.response)
        for patch in (dict(item_id='msg_b'), dict(output_index=0), dict(content_index=1),
                      dict(annotation_index=2**40), dict(annotation_index=True),
                      dict(annotation=dict(ref, url='doc:other')), dict(annotation=dict(ref, title='changed'))):
            cursor = ResponseStreamCursor('resp_a', 3)
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([dict(notice, **patch)], cursor=cursor,
                                       retrieve_stored=lambda _: self.response)
            self.assertEqual(cursor.sequence_number, 3)
        saved = deepcopy(self.response)
        saved['output'][1]['content'][0]['annotations'] = []
        cursor = ResponseStreamCursor('resp_a', 3)

        async def prefix():
            yield notice

        async def lookup(_):
            return saved

        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(prefix(), cursor=cursor, retrieve_stored=lookup)
        self.assertEqual(cursor.sequence_number, 3)
        for index in (6, len(self.events) - 2):
            events = deepcopy(self.events)
            events[index] = deepcopy(events[index])
            frame = events[index]
            content = frame['part'] if 'part' in frame else frame['item']['content'][0]
            content['annotations'][0]['title'] = 'changed'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events)
        ref['end_index'] = 4
        for status in ('completed', 'incomplete'):
            for request in (None, self.request):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(dict(self.response, status=status), request=request)
        ref.update(end_index=3, url='relative')
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(self.response)

    def test_multiple_annotations_count_unicode_code_points(self):
        path = dict(type='file_path', file_id='f1', index=1)
        url = dict(type='url_citation', url='https://q4t.invalid/', title='资料', start_index=1, end_index=3)
        refs = [path, url]
        self.events[5]['part']['annotations'] = refs
        self.response['output'][1]['content'][0]['annotations'] = refs
        self.events[4:4] = [dict(type='response.output_text.annotation.added', item_id='msg_a',
                                output_index=1, content_index=0, annotation_index=i, annotation=ref)
                            for i, ref in enumerate(refs)]
        for n, event in enumerate(self.events):
            event['sequence_number'] = n
        self.assertIs(read_response_terminal(self.events, request=self.request), self.response)
        for ref, patch in [(path, dict(index=False)), (path, dict(file_id='')),
                           (url, dict(end_index=4)), (url, dict(start_index=3)),
                           (url, dict(title='\udfff'))]:
            # Corrupt all copies alike. Identity checks alone cannot detect a bad range.
            saved = dict(ref)
            ref.update(patch)
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(self.events, request=self.request)
            ref.update(saved)
        cursor = ResponseStreamCursor('resp_a', 3)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([dict(self.events[4], annotation_index=True)],
                                   request=self.request, cursor=cursor, retrieve_stored=lambda _: self.response)
        self.assertEqual(cursor.sequence_number, 3)

    def interleaved(self):
        text = '答🌱案'
        refs = [dict(type='file_citation', file_id='f', filename='笔记', index=2),
                dict(type='url_citation', url='https://q4t.invalid/', title='来源',
                     start_index=1, end_index=3)]
        self.events[4]['text'] = text
        for part in (self.events[5]['part'], self.response['output'][1]['content'][0]):
            part.update(text=text, annotations=refs)
        delta = self.events[3]
        position = dict(type='response.output_text.annotation.added', item_id='msg_a',
                        output_index=1, content_index=0)
        self.events[3:4] = [dict(delta, delta=text[:2]),
                            dict(position, annotation_index=0, annotation=refs[0]),
                            dict(delta, delta=text[2:]),
                            dict(position, annotation_index=1, annotation=refs[1])]
        for n, event in enumerate(self.events):
            event['sequence_number'] = n
        return refs

    def test_interleaved_citations_survive_each_resume_and_stored_prefix(self):
        self.interleaved()
        for start in range(3, 8):
            with self.subTest(start=start):
                cursor = ResponseStreamCursor('resp_a', start - 1)
                self.assertIs(read_response_terminal(self.events[start:], cursor=cursor,
                                                     request=self.request), self.response)
                self.assertEqual(cursor.sequence_number, len(self.events) - 1)
                self.assertIs(read_response_terminal(self.events[:start], request=self.request,
                              retrieve_stored=lambda _: self.response), self.response)

    def test_citation_must_fit_emitted_characters_even_across_resume(self):
        refs = self.interleaved()
        # All copies agree and the final text is long enough. Only two
        # characters (three UTF-16 code units) existed at the citation.
        refs[0]['index'] = 3
        for start in (0, 4, 5):
            cursor = ResponseStreamCursor('resp_a', start - 1) if start else ResponseStreamCursor()
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(self.events[start:], cursor=cursor, request=self.request)
            self.assertEqual(cursor.sequence_number, max(start - 1, 0))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:5], request=self.request, retrieve_stored=lambda _: self.response)

    def test_interleaved_citations_keep_identity_number_and_order(self):
        self.interleaved()
        for patch in (dict(annotation_index=0), dict(annotation_index=2),
                      dict(annotation=dict(self.events[6]['annotation'], title='other'))):
            changed = self.events.copy()
            changed[6] = dict(changed[6], **patch)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(changed, request=self.request)

    def test_agent_identity_must_match_message_and_stored_lookup(self):
        speaker = dict(agent_name='reader')
        for event in self.events[1:-1]:
            event['agent'] = speaker
            if 'item' in event:
                event['item']['agent'] = speaker
        self.assertIs(read_response_terminal(self.events, request=self.request), self.response)
        for agent in (None, {}, dict(agent_name=''), dict(agent_name='other')):
            cursor = ResponseStreamCursor('resp_a', 2)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([dict(self.events[3], agent=agent)], request=self.request,
                                       cursor=cursor, retrieve_stored=lambda _: self.response)
            self.assertEqual(cursor.sequence_number, 2)

    def test_bad_visible_text_keeps_message_replayable(self):
        for patch in (dict(delta='other'), dict(delta='\ud800'), dict(content_index=True),
                      dict(item_id='msg_b'), dict(output_index=0)):
            cursor = ResponseStreamCursor()
            events = self.events.copy()
            events[3] = {**events[3], **patch}
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, cursor=cursor, request=self.request)
            self.assertEqual((cursor.response_id, cursor.sequence_number), ('resp_a', 0))
            result = read_response_terminal(self.events[1:], cursor=cursor, request=self.request)
            self.assertIs(result, self.response)
            self.assertEqual(cursor.sequence_number, 11)

    async def test_partial_refusal_lookup_and_legacy_cursor(self):
        async def prefix():
            for event in self.events[:7]:
                yield event
            yield dict(self.events[7], delta='接受')
        async def get(identifier):
            self.assertEqual(identifier, 'resp_a')
            return self.response
        cursor = ResponseStreamCursor()
        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(prefix(), cursor=cursor, request=self.request,
                                               retrieve_stored=get)
        self.assertEqual(cursor.sequence_number, 0)
        historical = ResponseStreamCursor('resp_a', 8)
        self.assertIs(read_response_terminal(self.events[9:], cursor=historical,
                                             request=self.request), self.response)

    def test_interrupted_generation_can_retain_partial_text(self):
        self.response['status'] = 'incomplete'
        events = self.events[:4] + [dict(type='response.incomplete', response=self.response)]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request)
        events[-1]['sequence_number'] = 4
        self.assertIs(read_response_terminal(events, request=self.request), self.response)
        events[3]['delta'] = 'wrong'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request)

    def test_text_status_is_bound_at_open_close_and_lookup(self):
        self.events[1]['item']['status'] = 'in_progress'
        self.response['output'][1]['status'] = 'completed'
        self.assertIs(read_response_terminal(self.events, request=self.request), self.response)
        for at, state in [(1, 'completed'), (-2, 'incomplete')]:
            events = deepcopy(self.events)
            events[at]['item'] = dict(events[at]['item'], status=state)
            cursor = ResponseStreamCursor()
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events[:-1], cursor=cursor, request=self.request,
                                       retrieve_stored=lambda _: self.response)
            self.assertEqual(cursor.sequence_number, 0)

    def test_completed_turn_allows_truncated_child_only(self):
        item = self.response['output'][1]
        item.update(status='incomplete')
        for changes in ({}, {'agent': {'agent_name': 'root'}}, {'agent': {}}):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, output=[dict(item, **changes)]))
        item['agent'] = dict(agent_name='root/reader')
        self.assertIs(read_response_resource(self.response), self.response)
        item['status'] = 'in_progress'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response)
        for status in ('failed', 'cancelled'):
            read_response_resource(dict(self.response, status=status))

    def test_truncated_summary_end_is_bound_to_terminal(self):
        part = dict(type='summary_text', text='部分')
        item = dict(type='reasoning', id='rs', status='incomplete', summary=[part])
        result = dict(self.response, status='incomplete', output=[item])
        frames = [dict(type='response.reasoning_summary_part.done', output_index=0, item_id='rs',
                       summary_index=0, part=part, sequence_number=7, status='incomplete'),
                  dict(type='response.output_item.done', output_index=0, sequence_number=8, item=item),
                  dict(type='response.incomplete', sequence_number=9, response=result)]
        cursor = ResponseStreamCursor(result['id'], 6)
        self.assertIs(read_response_terminal(frames, cursor=cursor, request=self.request), result)
        for state in (None, 'completed'):
            frames[0]['status'] = state
            cursor = ResponseStreamCursor(result['id'], 6)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(frames, cursor=cursor, request=self.request)
            self.assertEqual(cursor.sequence_number, 6)

    def scores(self):
        self.request['extra_body']['include'] = ['message.output_text.logprobs']
        # A token can end inside a UTF-8 sequence. Preserve the two byte
        # vectors even when the printable SDK token is a replacement character.
        rows = [dict(token='�', logprob=-0.25, top_logprobs=[]),
                dict(token='�\n', logprob=-1, top_logprobs=[])]
        self.events[2]['part']['logprobs'] = []
        for index in (3, 4):
            self.events[index]['logprobs'] = deepcopy(rows)
        full = [dict(rows[0], bytes=[240, 159]), dict(rows[1], bytes=[140, 177])]
        self.events[5]['part']['logprobs'] = deepcopy(full)
        self.response['output'][1]['content'][0]['logprobs'] = full
        self.events[10]['item'] = deepcopy(self.response['output'][1])
        return full

    def test_prompt_inherits_only_omitted_probability_selectors(self):
        rows = self.scores()
        include = self.request['extra_body'].pop('include')
        self.response.update(prompt=dict(id='prompt_score', version='1'), top_logprobs=0)
        self.request.update(prompt=dict(id='prompt_score'))
        version = dict(self.response['prompt'], object='prompt.version', definition=dict(
            request=dict(include=include)))
        opts = dict(request=self.request, prompt_version=version)
        read_response_resource(self.response, **opts)
        read_response_resource(self.response, retrieval_include=include, **opts)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'logprobs'):
            read_response_resource(self.response, retrieval_include=[], **opts)
        for value in ([], None):
            self.request['extra_body']['include'] = value
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'logprobs'):
                read_response_resource(self.response, **opts)
        del self.request['extra_body']['include']
        rows.clear()
        read_response_resource(self.response, retrieval_include=[], **opts)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Logprobs do not match visible content'):
            read_response_resource(self.response, **opts)

    def test_output_probability_drift_cannot_advance_cursor(self):
        self.scores()
        for index in (3, 4, 5, 10, 11):
            events = deepcopy(self.events)
            event = events[index]
            if index < 5:
                event['logprobs'][1]['logprob'] = -2
            elif index == 5:
                event['part']['logprobs'][1]['bytes'] = [141, 177]
            else:
                item = event['item'] if index == 10 else event['response']['output'][1]
                item['content'][0]['logprobs'].reverse()
            cursor = ResponseStreamCursor()
            with self.subTest(index=index), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, cursor=cursor, request=self.request)
            self.assertEqual(cursor.sequence_number, 0)
            self.assertIs(read_response_terminal(self.events[1:], cursor=cursor,
                                                 request=self.request), self.response)
            self.assertEqual(cursor.sequence_number, 11)

    def test_truncation_does_not_waive_comparison_of_received_scores(self):
        self.scores()
        self.response['status'] = 'incomplete'
        self.events[-1]['type'] = 'response.incomplete'
        self.assertIs(read_response_terminal(self.events, request=self.request), self.response)
        for at in (3, 4, 11):
            frames = deepcopy(self.events)
            if at < 11:
                frames[at]['logprobs'][0]['logprob'] = -5
            else:
                frames[at]['response']['output'][1]['content'][0]['logprobs'][0]['bytes'] = [55]
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'logprobs'):
                read_response_terminal(frames, cursor=cursor, request=self.request)
            self.assertEqual(cursor.sequence_number, 0)

    def test_raw_probability_guard_precedes_tool_selection_and_event_delivery(self):
        from tools.serve_responses.stream_client import _checked_recovery_json
        from unittest.mock import Mock
        request = dict(tools=[dict(type='function', name='read')], include=['message.output_text.logprobs'])
        call = dict(type='function_call', id='f', name='read', arguments='{}', call_id='cid')
        row = dict(token='x', logprob='score', bytes=['byte'], top_logprobs=[])
        part = dict(type='output_text', text='x', logprobs=[row], annotations=[])
        item = dict(type='message', role='assistant', id='m', status='completed', content=[part])
        body = dict(id='resp_a', object='response', status='completed', output=[item, call])
        for score, byte, valid in [
                ('-0.0','120.0',True), ('-5e-324','120',True), ('-0.34567890123456789','120',True),
                ('1e-400','120',False), ('-1e-400','120',False), ('-1e400','120',False),
                ('-1','120.00000000000000001',False), ('-1','"120"',False), ('false','120',False)]:
            def encode(value):
                return json.dumps(value).replace('"score"',score).replace('"byte"',byte).encode()
            content = encode(body)
            parsed = json.loads(content)
            parsed['output'][0]['content'][0]['logprobs'][0]['bytes'][0] = 120
            wire = SimpleNamespace(status_code=200,headers={'content-type':'application/json'},content=content)
            reply = SimpleNamespace(http_response=wire,parse=Mock(return_value=parsed))
            event = b'data: ' + encode(dict(type='response.content_part.done',part=part)) + b'\n\n'
            if valid:
                resource = _checked_recovery_json(reply,'resp_a')
                self.assertEqual(response_client_calls(resource, request=request), [call])
                self.assertEqual(_check_event_record(event, 'resp_a'), event)
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'token probability'):
                    _checked_recovery_json(reply,'resp_a')
                reply.parse.assert_not_called()
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'token probability'):
                    _check_event_record(event, 'resp_a')

    def test_probability_projection_requires_requested_rows_and_valid_tokens(self):
        rows = self.scores()
        read_response_resource(self.response, request=self.request)
        for changes in [dict(logprob=True), dict(logprob=float('-inf')), dict(logprob=float('nan')),
                        dict(logprob=0.5), dict(token='\ud800'), dict(bytes=[True]), dict(bytes=[256]),
                        dict(bytes=None), dict(top_logprobs=[dict(token='x', logprob=-1, bytes=[120])])]:
            broken = deepcopy(self.response)
            broken['output'][1]['content'][0]['logprobs'][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(broken, request=self.request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request, retrieval_include=[])
        rows.clear()
        read_response_resource(self.response, request=self.request, retrieval_include=[])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)

    async def test_async_score_options_and_events_are_frozen_before_lookup(self):
        self.scores()
        self.events[3]['logprobs'][0]['logprob'] = -4
        async def prefix():
            self.request['extra_body']['include'].clear()
            for event in self.events[:4]:
                yield event
            self.events[3]['logprobs'][0]['logprob'] = -0.25
        async def get(_):
            return self.response
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'terminal logprobs'):
            await read_response_terminal_async(prefix(), request=self.request, cursor=cursor,
                                               retrieve_stored=get)
        self.assertEqual(cursor.sequence_number, 0)

    def test_probability_controls_and_non_text_outputs(self):
        for entry in (True, -1, 21, 0.5, '2'):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request=dict(top_logprobs=entry))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, retrieval_include=[])
        req = dict(stream=True, top_logprobs=2)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([dict(self.events[0], response=dict(id='resp_a', top_logprobs=1))],
                                   request=req, retrieve_stored=lambda _: self.fail('late rejection'))
        result = dict(self.response, top_logprobs=2, output=[dict(
            type='message', role='assistant', content=[dict(type='refusal', refusal='no')])])
        read_response_resource(result, request=req)
        result['output'][0]['content'][0]['logprobs'] = [{}]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(result, request=req)
        read_response_resource(dict(self.response, status='incomplete'), request=req)


class StructuredResponseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.schema = dict(type='object', properties={'n': {'type': 'number'}},
                           required=['n'], additionalProperties=False)
        self.request = dict(text=dict(format=dict(type='json_schema', name='amount',
                            schema={'$defs': {'a/b~': self.schema}, '$ref': '#/%24defs/a~1b~0'})))

    def response(self, *texts):
        content = [dict(type='output_text', text=text) for text in texts]
        item = dict(type='message', role='assistant', status='completed', content=content)
        return dict(object='response', id='resp_x', status='completed', output=[item])

    def test_only_submitted_format_fields_match_sdk_aliases(self):
        fmt = self.request['text']['format']
        echo = SimpleNamespace(type=fmt['type'], name=fmt['name'], schema_=deepcopy(fmt['schema']),
                               schema=lambda: None, strict=None, description=None,
                               model_fields_set={'type', 'name', 'schema_'})
        item = dict(self.response('{"n":3}'), text=dict(format=echo, verbosity='high'))
        self.assertEqual(response_structured_text(item, request=self.request), '{"n":3}')
        fmt.update(strict=None, description='amount in cents')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(item, request=self.request)
        echo.model_fields_set.update(('strict', 'description'))
        echo.description = fmt['description']
        read_response_resource(item, request=self.request)
        echo.model_fields_set.add('schema')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(item, request=self.request)
        echo.model_fields_set.remove('schema')
        echo.schema_['$defs']['a/b~']['additionalProperties'] = 0
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(item, request=self.request)

    def test_decimal_echo_keeps_original_cursor_and_numeric_identity(self):
        self.schema['properties']['n']['maximum'] = 1e23
        opening = dict(type='response.created', sequence_number=0,
                       response=dict(id='resp_x', text=self.request['text']))
        resource = dict(self.response('{"n":3}'), text=deepcopy(self.request['text']))
        field = resource['text']['format']['schema']['$defs']['a/b~']['properties']['n']
        end = dict(type='response.completed', sequence_number=1, response=resource)
        cursor = ResponseStreamCursor()
        for wrong in (int(1e23), True, '1e23'):
            field['maximum'] = wrong
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([opening, end] if cursor.sequence_number is None else [end],
                                       request=self.request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 0)
            self.assertFalse(_write_value_matches(wrong, 1e23))
        field['maximum'] = 10**23
        self.assertTrue(_write_value_matches(10**23, 1e23))
        self.assertTrue(_write_value_matches(1e23, 10**23))
        self.assertFalse(_write_value_matches(1, True))
        self.assertIs(read_response_terminal([end], request=self.request, cursor=cursor), resource)

    def test_sse_response_settings_before_sdk_conversion(self):
        def check(fields):
            raw = 'data: {"sequence_number":1,"response":{"status":"in_progress",' + fields + '}}'
            _check_event_record(raw.encode(), 'resp_x')

        for valid in ('"multi_agent":{"enabled":false,"max_concurrent_subagents":1.00}',
                      '"temperature":0.69999999999999996', '"max_output_tokens":32.0',
                      '"top_p":1e0', '"completed_at":null', '"usage":{"input_tokens":8.5e1}',
                      '"usage":{"input_tokens_details":{"cache_write_tokens":0.0}}',
                      '"q4t_moderation_usage":{"model_steps":0.0}',
                      '"metadata":{"background":"1","usage":"42"}'):
            check(valid)
        for invalid in ('"multi_agent":{"enabled":true,"max_concurrent_subagents":1.00000000000000001}',
                        '"multi_agent":{"enabled":false,"max_concurrent_subagents":1e-400}',
                        '"temperature":1e-400', '"top_p":1.01', '"background":1', '"store":"true"',
                        '"top_logprobs":false', '"max_output_tokens":0', '"created_at":-1',
                        '"max_output_tokens":32.000000000000001', '"usage":{"total_tokens":1.2}',
                        '"usage":{"output_tokens_details":{"reasoning_tokens":true}}',
                        '"usage":{"input_tokens_details":{"cache_write_tokens":1e-400}}',
                        '"q4t_moderation_usage":{"model_steps":3}',
                        '"q4t_moderation_usage":{"total_tokens":1e-400}'):
            with self.subTest(invalid=invalid), self.assertRaises(ResponseStreamProtocolError):
                check(invalid)

    def test_sse_numeric_declarations_before_sdk_rounding(self):
        for part in [
            dict(response=dict(text=dict(format=dict(schema=dict(minimum='token'))))),
            dict(response=dict(tools=[dict(type='namespace', tools=[
                dict(type='function', output_schema=dict(maximum='token'))])])),
            dict(item=dict(type='tool_search_call', arguments=dict(a=['token']))),
            dict(item=dict(type='tool_search_call', arguments='token')),
            dict(item=dict(type='mcp_list_tools', tools=[dict(input_schema=dict(minimum='token'))])),
            dict(item=dict(type='additional_tools', tools=[dict(type='file_search', filters=dict(value='token'))])),
            dict(item=dict(type='tool_search_output', tools=[
                dict(type='web_search', image_settings=dict(max_results='token'))])),
            dict(item=dict(type='tool_search_output', tools=[dict(type='function', parameters={'const':'token'})])),
        ]:
            raw = b'data: ' + json.dumps(dict(sequence_number=2, **part)).encode()
            for number in (b'0.1', b'-0.0', b'1e23', b'9007199254740993'):
                _check_event_record(raw.replace(b'"token"', number), 'resp_x')
            for number in (b'1e-400', b'1e400', b'0.10000000000000001', b'9007199254740993.0'):
                with self.assertRaises(ResponseStreamProtocolError):
                    _check_event_record(raw.replace(b'"token"', number), 'resp_x')
        _check_event_record(b'data: {"sequence_number":1,"item":{"logprobs":[0.10000000000000001]}}', 'resp_x')

    def test_sdk_must_not_coerce_non_boolean_declaration_flags(self):
        for value in (1, 1.0, 'true'):
            for target in [
                dict(text=dict(format=dict(strict=value))),
                dict(tools=[dict(type='namespace', tools=[dict(type='function', strict=value)])]),
                dict(tools=[dict(type='function', defer_loading=value)]),
                dict(tools=[{'type':'custom', 'async':value}]),
                dict(parallel_tool_calls=value),
            ]:
                with self.assertRaises(ResponseStreamProtocolError):
                    _check_event_record(b'data: ' + json.dumps(dict(response=target)).encode(), 'resp_x')

    def test_text_options_on_tool_dispatch_and_refusal(self):
        tool = PromptBindingTests.frames()[-1]['response']
        request = dict(prompt=tool['prompt'], text=dict(format=dict(type='json_object')))
        resource = dict(tool, text=deepcopy(request['text']))
        self.assertEqual(response_client_calls(resource, request=request), tool['output'])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(tool, request=request)
        refused = self.response()
        refused['output'][0]['content'].append(dict(type='refusal', refusal='no'))
        refused['text'] = dict(format=dict(type='text'), verbosity='low')
        read_response_resource(refused, request=dict(text=dict(verbosity='low')))
        for text in [dict(verbosity='high'), self.request['text']]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(refused, request=dict(text=text))
        for status in ('failed', 'incomplete', 'cancelled'):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(refused, status=status), request=self.request)

    async def test_resume_requires_the_same_text_contract(self):
        original = deepcopy(self.request)
        cursor = ResponseStreamCursor()
        created = dict(type='response.created', sequence_number=0,
                       response=dict(id='resp_x', text=deepcopy(original['text'])))
        item = self.response('{"n":3}')
        final = dict(type='response.completed', sequence_number=1, response=item)

        async def changed():
            yield created
            self.request['text']['format']['name'] = 'edited'
            item['text'] = self.request['text']
            yield final

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'format differs'):
            await read_response_terminal_async(changed(), cursor=cursor, request=self.request)
        self.assertEqual(cursor.sequence_number, 0)
        for request in (self.request, None):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
                read_response_terminal([final], cursor=cursor, request=request)
        item['text'] = original['text']
        self.assertIs(read_response_terminal([final], cursor=cursor, request=original), item)
        self.assertEqual(cursor.sequence_number, 1)

    def test_exact_decimal_schema_values_are_not_rounded_to_float(self):
        # The companion receives exact numbers from strict_json. The SDK
        # request fingerprint still requires a JSON-serializable request.
        node = dict(enum=[Decimal('0.10000000000000001'), Decimal(1)])
        def check(text):
            _check_schema_value(_receipt_json(text, None, 'tool result', object),
                                node, None, 'tool result mismatch')
        for text in ('0.10000000000000001', '1.00'):
            check(text)
        for text in ('0.1', 'true'):
            with self.assertRaises(ResponseStreamProtocolError):
                check(text)
        self.schema['properties']['n'] = node
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid response format'):
            read_response_resource(self.response('{"n":1}'), request=self.request)
        self.schema['properties']['n'] = dict(enum=[0.1, 1])
        read_response_resource(self.response('{"n":0.1}'), request=self.request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response('{"n":0.10000000000000001}'), request=self.request)

    def test_schema_hostname_unicode_15_1_in_stored_responses(self):
        for fmt, prefix in [('hostname', ''), ('email', 'a@')]:
            self.schema['properties']['n'] = dict(type='string', format=fmt)
            for label in ('xn--8g0n', 'xn--zy0n', 'xn--0y0n', 'xn--pkf', 'xn--4dbc26018c'):
                item = self.response(json.dumps({'n': prefix + label}))
                with self.subTest(fmt=fmt, label=label):
                    if label in ('xn--8g0n', 'xn--zy0n'):
                        self.assertIs(read_response_resource(item, request=self.request), item)
                    else:
                        with self.assertRaises(ResponseStreamProtocolError):
                            read_response_resource(item, request=self.request)

    def test_format_and_literal_apply_through_references(self):
        rule = dict(type='string', format='hostname', pattern=r'^docs\.test$')
        self.schema['properties']['n'] = dict(anyOf=[dict(type='null'), rule])
        for text in ['null', '"docs.test"']:
            read_response_resource(self.response('{"n":' + text + '}'), request=self.request)
        for text in ['"docsXtest"', '"other.test"', '"xn--0-ymc5o"']:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response('{"n":' + text + '}'), request=self.request)
        del rule['pattern']
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response('{"n":"xn--0-ymc5o"}'), request=self.request)
        rule.update(format='duration', pattern='^P[0-9]+Y$')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response('{"n":"P' + '9'*65536 + '"}'), request=self.request)

    def test_complete_object_and_key_limits(self):
        item = self.response('{"n":', '9007199254740993}')
        self.assertIs(read_response_resource(item, request=self.request), item)
        for text in ['[]', 'null', '{}', '{"n":1, "extra":2}', '{"n":', '{"n":1} true',
                     r'{"n":{"x":1,"\u0078":2}}', r'{"n":"\uD800"}', '{"n":NaN}',
                     '{"n":' + '9' * 16385 + '}', '{"n":[' + '0,' * 65533 + '0]}',
                     '{"n":' + '[' * 64 + '0' + ']' * 64 + '}',
                     '{"n":1}' + ' ' * (1024 * 1024)]:
            item = self.response(text)
            with self.assertRaises(ResponseStreamProtocolError) as exc:
                read_response_resource(item, request=self.request)
            self.assertEqual(exc.exception.response_id, 'resp_x')
        item = self.response('{"n":1e400}')
        read_response_resource(item, request=self.request)
        for patch in [dict(output_text='{}'), dict(text=dict(format=dict(type='text'))),
                      dict(output=[]), dict(output=item['output'] * 2)]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(item, **patch), request=self.request)

    def test_structured_parent_preserves_text_and_checks_all_speakers(self):
        answer = '{"n":9007199254740993}'
        item = self.response(answer[:5], answer[5:])
        child = dict(self.response('🔍')['output'][0], agent=dict(agent_name='reader'))
        item['output'].insert(0, child)
        item['output_text'] = '🔍' + answer
        self.assertIs(read_response_resource(item, request=self.request), item)
        self.assertEqual(response_structured_text(item, request=dict(extra_body=self.request)), answer)
        for bad in [answer, '🔍', answer + '🔍', '🔍' + answer + ' ', 1]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(item, output_text=bad), request=self.request)
        for agent in [{}, dict(agent_name=''), dict(agent_name=1), None]:
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(dict(item, output=[dict(child, agent=agent), item['output'][1]]),
                                         request=self.request)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'format required'):
            response_structured_text(item, request={})
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'speech'):
            response_structured_text(dict(item, q4t_audio={}), request=self.request)

    def test_sdk_computed_text_does_not_hide_the_wire_projection(self):
        item = self.response('{"n":7}')
        sdk = SimpleNamespace(**item, output_text='{"n":7}', model_extra={'output_text': '{}'})
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'output_text projection'):
            response_structured_text(sdk, request=self.request)
        sdk.model_extra['output_text'] = sdk.output_text
        self.assertEqual(response_structured_text(sdk, request=self.request), sdk.output_text)
        # A raw resource must not use an untrusted model_extra key as its own projection.
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'output_text projection'):
            read_response_resource(dict(item, output_text='{}', model_extra=sdk.model_extra))

    def test_projection_includes_only_visible_message_text_even_on_truncation(self):
        item = self.response('🔍', 'hello')
        item['output'][0]['content'].append(dict(type='refusal', refusal='hidden'))
        item['output'].insert(0, dict(type='reasoning', content=[dict(type='output_text', text='private')]))
        for status in ('completed', 'incomplete', 'failed', 'cancelled'):
            raw = dict(item, status=status, output_text='🔍hello')
            self.assertIs(read_response_resource(raw), raw)
            for wrong in ('🔍', 'private🔍hello', '🔍hellohidden', 7):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'output_text projection'):
                    read_response_resource(dict(raw, output_text=wrong))

    def test_plain_handoff_checks_final_answers_but_keeps_tool_preambles(self):
        note = dict(self.response('Checking')['output'][0], id='m')
        final = dict(note, phase='final_answer')
        refusal = dict(note, content=[dict(type='refusal', refusal='Declined')])
        call = dict(type='function_call', id='f', call_id='c', status='completed',
                    name='lookup', arguments='{}')
        slow = dict(call, **{'async': True})

        def view(*output):
            return dict(self.response(), output=list(output))

        for last in (final, refusal, dict(refusal, phase=None), dict(refusal, agent=dict(agent_name='root'))):
            for bad in (view(call, last), view(last, call), view(last, slow)):
                for read in (read_response_resource, response_client_calls):
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with client action'):
                        read(bad)
            self.assertEqual(response_client_calls(view(slow, last)), [slow])
        for bad in (dict(refusal, phase='commentary'), dict(refusal, content=[dict(type='refusal', refusal='')]),
                    dict(refusal, content=note['content'] + refusal['content'])):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid refusal'):
                response_client_calls(view(slow, bad))
        for preamble in (note, dict(note, phase=None), dict(note, phase='commentary'),
                         dict(refusal, agent=dict(agent_name='root/reader'))):
            self.assertEqual(response_client_calls(view(preamble, call)), [call])
        self.assertEqual(response_client_calls(view(refusal)), [])

    def test_structured_handoff_only_allows_an_independent_answer_after_async_calls(self):
        answer = dict(self.response('{"n":7}')['output'][0], id='final', phase='final_answer')
        root = dict(answer, agent=dict(agent_name='root'))
        child = dict(answer, id='child', agent=dict(agent_name='root/reader'))
        call = dict(type='function_call', id='f', call_id='direct', status='completed',
                    name='lookup', arguments='{}')
        background = dict(call, id='a', call_id='slow', name='extra', **{'async': True})
        self.request['tools'] = [dict(type='function', name='lookup'),
                                 dict(type='function', name='extra', **{'async': True})]

        def view(*output):
            return dict(self.response(), output=list(output), text=self.request['text'])

        for last in (answer, root, dict(answer, phase=None), self.response('{"n":7}')['output'][0],
                     dict(answer, content=[dict(type='refusal', refusal='Declined')])):
            for bad in (view(last, call), view(call, last), view(background, call, last),
                        view(last, background), view(call, background, last)):
                for read in (response_structured_text, read_response_resource, response_client_calls):
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with client action'):
                        read(bad, request=self.request)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with client action'):
                    response_client_calls(bad)
        for parent in (answer, root):
            independent = view(child, background, parent)
            self.assertEqual(response_structured_text(independent, request=self.request), '{"n":7}')
            self.assertEqual(response_client_calls(independent, request=self.request), [background])
        interim = view(child, dict(answer, phase='commentary'), call)
        self.assertIsNone(response_structured_text(interim, request=self.request))
        self.assertEqual(response_client_calls(interim, request=self.request), [call])
        self.assertEqual(response_client_calls(view(background, call), request=self.request), [background, call])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(view(dict(call, **{'async': True}), answer), request=self.request)

    def test_structured_phase_selects_only_final_parent_and_refusal(self):
        resource = self.response('{"n":7}')
        parent = dict(resource['output'][0], phase='final_answer', id='last')
        note = dict(self.response('{"n":0}')['output'][0], phase='commentary', id='note')
        child = dict(parent, agent=dict(agent_name='reader'), id='child')
        for last in (parent, dict(parent, phase=None), resource['output'][0]):
            answer = dict(resource, output=[note, child, last], output_text='{"n":0}{"n":7}{"n":7}')
            self.assertEqual(response_structured_text(answer, request=self.request), '{"n":7}')
        for rows in ([note], [note, child], [parent, note], [parent, parent]):
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(dict(resource, output=rows), request=self.request)
        required = dict(tool_choice='required', tools=[dict(type='function', name='read')])
        refusal = dict(parent, content=[dict(type='refusal', refusal='Declined')])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required direct'):
            read_response_resource(dict(resource, output=[dict(refusal, phase='commentary')]), request=required)
        self.assertIsNone(response_structured_text(dict(resource, output=[note, refusal]),
                                                   request=dict(required, **self.request)))
        for phase in ('unknown', False, {}, 0):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'phase'):
                read_response_resource(dict(resource, output=[dict(parent, phase=phase)]))

    def test_structured_answer_respects_prior_root_refusal(self):
        resource = self.response('{"n":7}')
        final = dict(resource['output'][0], phase='final_answer', id='last')
        refused = dict(type='refusal', refusal='Declined')
        note = dict(final, phase='commentary', id='note', content=[refused])
        progress = dict(final, phase='commentary', id='progress')
        for request in (self.request, dict(text=dict(format=dict(type='json_object')))):
            for owner in ({}, dict(agent=dict(agent_name='root')), dict(agent=dict(agent_name='reader'))):
                for parts in ([refused], [dict(refused, refusal='')], [*progress['content'], refused]):
                    output = [dict(note, **owner, content=parts), progress, final]
                    reply = dict(resource, output=output)
                    saved = deepcopy(reply)
                    self.assertIs(read_response_resource(reply, request=request), reply)
                    expected = '{"n":7}' if owner.get('agent', {}).get('agent_name') == 'reader' else None
                    self.assertEqual(response_structured_text(reply, request=request), expected)
                    self.assertEqual(reply, saved)
                    self.assertEqual(response_client_calls(reply, request=request), [])
        bad = dict(final, content=self.response('{"n":false}')['output'][0]['content'])
        for tail in ([bad], [final, final], [final, progress]):
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(dict(resource, output=[note, *tail]), request=self.request)

    def test_message_phase_is_retained_without_a_request(self):
        response = self.response('{"n":7}')
        item = dict(response['output'][0], id='msg', phase='commentary')
        events = [dict(type='response.output_item.done', output_index=0, sequence_number=3, item=item)]
        for patch in (dict(phase='final_answer'), dict(phase=None), dict(id='other'),
                      dict(agent=dict(agent_name='reader'))):
            cursor = ResponseStreamCursor('resp_x', 2)
            changed = dict(response, output=[dict(item, **patch)])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'phase'):
                read_response_terminal(events, cursor=cursor, retrieve_stored=lambda _: changed)
            self.assertEqual(cursor.sequence_number, 2)
            self.assertFalse(cursor.terminal)
        final = dict(response, output=[item])
        self.assertIs(read_response_terminal(events, cursor=cursor, retrieve_stored=lambda _: final), final)
        self.assertEqual(cursor.sequence_number, 2)
        for phase in ('final_answer', 'unknown'):
            changed = dict(events[0], item=dict(item, phase=phase), sequence_number=4)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'phase'):
                read_response_terminal([*events, changed], cursor=cursor)
            self.assertEqual(cursor.sequence_number, 2)

    def test_projected_phase_requires_consistent_speaker(self):
        body = dict(text=dict(format=dict(type='json_object')))
        resource = self.response('{"n":7}')
        item = dict(resource['output'][0], id='msg', phase='final_answer')
        reader = dict(agent_name='reader')
        child = dict(item, agent=reader)
        event = dict(type='response.output_item.done', output_index=0, sequence_number=3, item=item)
        for request in (None, body):
            for source, saved in ((dict(event, agent=reader), item),
                                  (dict(type='response.output_text.delta', item_id='msg', delta='7',
                                        agent=reader, output_index=0, sequence_number=3), item),
                                  (dict(event, agent=dict(agent_name='other'), item=child), child)):
                cursor = ResponseStreamCursor('resp_x', 2)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'agent|owner'):
                    read_response_terminal([source], cursor=cursor, request=request,
                                           retrieve_stored=lambda _: dict(resource, output=[saved]))
                self.assertEqual(cursor.sequence_number, 2)
                self.assertFalse(cursor.terminal)
        for source in (dict(event, item=child), dict(event, item=child, agent=reader)):
            saved = dict(resource, output=[child])
            self.assertIs(read_response_terminal([source], cursor=ResponseStreamCursor('resp_x', 2),
                                                 retrieve_stored=lambda _: saved), saved)

    def test_projected_phase_cannot_reuse_message_identity(self):
        resource = self.response('{"n":7}')
        note = dict(resource['output'][0], id='msg', phase='commentary')
        saved = dict(resource, output=[note, dict(note, phase='final_answer')])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Duplicate output item ID'):
            response_structured_text(saved, request=self.request)
        cursor = ResponseStreamCursor('resp_x', 2)
        event = dict(type='response.output_item.done', output_index=0, sequence_number=3, item=note)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Duplicate output item ID'):
            read_response_terminal([event], cursor=cursor, retrieve_stored=lambda _: saved)
        self.assertEqual(cursor.sequence_number, 2)
        self.assertFalse(cursor.terminal)
        for item in saved['output']:
            del item['id']
        self.assertEqual(response_structured_text(saved, request=self.request), '{"n":7}')

    def test_projected_phase_obeys_output_limit(self):
        resource = self.response('{"n":7}')
        final = dict(resource['output'][0], id='last', phase='final_answer')
        rows = [dict(final, id=str(i), phase='commentary') for i in range(512)]
        self.assertEqual(response_structured_text(
            dict(resource, output=rows[1:] + [final]), request=self.request), '{"n":7}')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'output limit'):
            response_structured_text(dict(resource, output=rows + [final]), request=self.request)

    def test_projected_phase_rejects_malformed_message_ids(self):
        resource = self.response('{"n":7}')
        for identifier in (None, 7, True, {}, [], '', '汉' * 342, '\ud800'):
            item = dict(resource['output'][0], id=identifier)
            rows = [dict(item, phase='commentary'), dict(item, phase='final_answer')]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'message ID'):
                response_structured_text(dict(resource, output=rows), request=self.request)
        projected = SimpleNamespace(**dict(resource['output'][0], id=None, phase='final_answer'),
                                    model_fields_set={'type', 'phase', 'content'})
        self.assertEqual(response_structured_text(
            dict(resource, output=[projected]), request=self.request), '{"n":7}')

    def test_visible_response_times_have_numeric_types(self):
        for value in ('1', True, {}, [], float('inf'), float('nan')):
            for key in ('created_at', 'completed_at'):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'timestamp'):
                    read_response_resource(dict(self.response('{}'), **{key: value}))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'timestamp'):
            read_response_resource(dict(self.response('{}'), created_at=None))
        usage = dict(input_tokens=1, output_tokens=2, total_tokens=3,
                     input_tokens_details=dict(cached_tokens=0), output_tokens_details=dict(reasoning_tokens=0))
        for value in (None, 1, 1.5):
            item = dict(self.response('{}'), completed_at=value, created_at=0.5, usage=usage)
            self.assertIs(read_response_resource(item), item)
        sdk = SimpleNamespace(**item, model_fields_set=set(item) - {'completed_at'},
                              model_extra={'completed_at': {}})
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'timestamp'):
            read_response_resource(sdk)
        self.assertIs(read_response_resource(item), item)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'timestamp'):
            read_response_resource(dict(item, completed_at={}, model_extra={'completed_at': 1}))

    def test_only_parent_can_answer_or_refuse(self):
        item = self.response('{"n":7}')
        child = item['output'][0]
        child['agent'] = dict(agent_name='reader')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing or ambiguous'):
            read_response_resource(item, request=self.request)
        parent = self.response('{"n":"7"}')['output'][0]
        item['output'].append(parent)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'fields differ'):
            response_structured_text(item, request=self.request)
        parent['content'] = [dict(type='refusal', refusal='Declined')]
        self.assertIsNone(response_structured_text(dict(item, output_text='{"n":7}'), request=self.request))
        item['output'] = [dict(parent, agent=child['agent'])]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing or ambiguous'):
            read_response_resource(item, request=self.request)
        required = dict(tool_choice='required', tools=[dict(type='function', name='read')])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required direct'):
            read_response_resource(item, request=required)
        item['output'].append(parent)
        self.assertIs(read_response_resource(item, request=required), item)

    def test_structured_values_follow_nested_declarations_without_rounding(self):
        leaf = dict(type='object', required=['revision'], additionalProperties=False,
                    properties={'revision': dict(type='integer', minimum=1, maximum=766)})
        self.schema['properties']['n'] = dict(type='array', minItems=1, items=leaf)
        good = self.response('{"n":[{"revision":', '7.66e2}]}')
        self.assertIs(read_response_resource(good, request=self.request), good)
        for value in ('[{}]', '[{"revision":"766"}]', '[{"revision":true}]', '[]',
                      '[{"revision":766.00000000000000001}]', '[{"revision":765.99999999999999999}]',
                      '[{"revision":766,"extra":1}]', '[{"revision":767}]'):
            item = self.response('{"n":' + value + '}')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'fields differ'):
                read_response_resource(item, request=self.request)
            self.assertIs(read_response_resource(item, request=dict(text=dict(format=dict(type='json_object')))),
                          item)

    async def test_response_schema_is_frozen_across_same_id_retrieval(self):
        leaf = self.schema['properties']['n']
        leaf['const'] = 3
        resource = self.response('{"n":3.00000000000000001}')
        cursor = ResponseStreamCursor('resp_x', 5)

        async def retrieve(rid):
            self.assertEqual(rid, 'resp_x')
            leaf.clear()
            return resource

        async def interrupted():
            for frame in ():
                yield frame

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'fields differ'):
            await read_response_terminal_async(interrupted(), cursor=cursor, request=self.request,
                                               retrieve_stored=retrieve)
        self.assertEqual(cursor.sequence_number, 5)
        leaf.update(type='number', const=3)
        final = self.response('{"n":3.00}')
        event = dict(type='response.completed', sequence_number=6, response=final)
        self.assertIs(read_response_terminal([event], cursor=cursor, request=self.request), final)
        self.assertEqual(cursor.sequence_number, 6)

    def test_non_answer_and_plain_text(self):
        item = self.response('partial')
        for status in ('failed', 'incomplete', 'cancelled'):
            read_response_resource(dict(item, status=status), request=self.request)
            self.assertIsNone(response_structured_text(dict(item, status=status), request=self.request))
        read_response_resource(item, request=dict(text=dict(format=dict(type='text'))))
        refusal = dict(type='refusal', refusal='Declined')
        item['output'][0]['content'] = [refusal]
        read_response_resource(item, request=self.request)
        item['output'][0]['content'].append(dict(type='output_text', text='{}'))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(item, request=self.request)
        warm = dict(self.request, prompt_cache_options=dict(prewarm=True))
        read_response_resource(dict(item, output=[]), request=warm)

    async def test_pinned_request_and_replay(self):
        cursor = ResponseStreamCursor('resp_x', 5)
        item = self.response('{}')
        wrapped = dict(extra_body=self.request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([], request=wrapped, cursor=cursor, retrieve_stored=lambda _: item)

        async def stream():
            self.schema['required'].clear()
            yield dict(type='response.completed', response=item, sequence_number=6)

        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(stream(), cursor=cursor, request=wrapped)
        self.assertEqual(cursor.sequence_number, 5)
        self.schema['required'].append('n')
        item = self.response('{"n":1}')
        self.assertIs(await read_response_terminal_async(stream(), cursor=cursor, request=wrapped), item)
        self.assertEqual(cursor.sequence_number, 6)


class ClientActionTests(unittest.TestCase):
    def setUp(self):
        self.patch = dict(type='apply_patch_call', id='a', call_id='pa', status='completed',
                          operation=dict(type='update_file', path='说明', diff='+x'))
        self.local = dict(type='local_shell_call', id='b', call_id='lb', status='completed',
                          action=dict(type='exec', command=['read', ''], env={'LANG': 'zh'},
                                      user='test', working_directory='.', timeout_ms=100))
        self.request = dict(input='go', tools=[dict(type='apply_patch'), dict(type='local_shell')])

    @staticmethod
    def response(*output):
        return dict(object='response', id='resp', status='completed', output=list(output))

    def test_unbound_action_receipts_block_delivery_and_resume(self):
        call = dict(id='f', type='function_call', name='lookup', call_id='new', arguments='{}')
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='{}')])
        request = dict(input='lookup', tools=[dict(type='function', name='lookup')])
        for result in [dict(type='apply_patch_call_output', status='failed', output=None),
                       dict(type='local_shell_call_output', output='ok'),
                       dict(type='computer_call_output', status='completed',
                            output=dict(type='computer_screenshot', file_id='file_1'))]:
            row = dict(result, id='done', call_id='unknown')
            resource = self.response(call, row)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                response_client_calls(resource, request=request)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                response_tool_outputs(resource, {'new': '42'}, request=request, response_id='resp')
            typed = dict(request, text=dict(format=dict(type='json_object')))
            answer = self.response(row, message)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                response_structured_text(answer, request=typed)
            cursor = ResponseStreamCursor('resp', 2)
            event = dict(type='response.completed', response=answer, sequence_number=3)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                read_response_terminal([event], request=typed, cursor=cursor)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_interruption_binds_actual_results_and_keeps_diagnostics(self):
        patch = dict(type='apply_patch_call_output', id='p', call_id='pa', status='failed')
        local = dict(type='local_shell_call_output', id='l', call_id='lb', output='done')
        request = dict(input=[self.patch, patch, self.local, local])
        marker = dict(type='custom_tool_call_output', status='incomplete')
        for status in ('failed', 'incomplete', 'cancelled'):
            good = dict(self.response(patch, local, marker, dict(diagnostic='stop')), status=status)
            self.assertIs(read_response_resource(good, request=request), good)
            self.assertEqual(response_client_calls(good, request=request), [])
            for items in ([dict(patch, output=None)], [dict(patch, call_id='other')],
                          [local, dict(local, id='dup')], [dict(local, output='changed')],
                          [dict(marker, status='completed')]):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(dict(good, output=items), request=request)

    def test_incomplete_history_cannot_own_a_new_call_on_interruption(self):
        request = dict(input=[dict(type='item_reference', id='unknown')])
        call = dict(type='function_call', id='a', name='lookup', arguments='{}', call_id='c', status='completed')
        result = dict(type='function_call_output', id='b', call_id='c', status='completed', output='ok')
        for status in ('failed', 'incomplete', 'cancelled'):
            good = dict(self.response(call, dict(result, call_id='prior')), status=status)
            self.assertIs(read_response_resource(good, request=request), good)
            marker = dict(type='function_call', status='incomplete')
            read_response_resource(dict(good, output=[marker, marker, result]), request=request)
            for current in (call, dict(call, status='incomplete', arguments='{')):
                for items in ([current, result], [result, current]):
                    value = dict(good, output=items)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'action conflicts'):
                        read_response_resource(value, request=request)
                    if status != 'cancelled':
                        cursor = ResponseStreamCursor('resp', 2)
                        event = dict(type='response.'+status, response=value, sequence_number=3)
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'action conflicts'):
                            read_response_terminal([event], request=request, cursor=cursor)
                        self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_opaque_local_result_cannot_occupy_this_turns_local_aliases(self):
        request = dict(input=[dict(type='item_reference', id='opaque')], tools=[dict(type='local_shell')])
        old = dict(type='local_shell_call_output', id='old', call_id='other', output='ok')
        function = dict(old, type='function_call_output', call_id=self.local['id'], status='completed')
        for status in ('completed', 'failed', 'incomplete', 'cancelled'):
            value = dict(self.response(self.local, old), status=status)
            self.assertIs(read_response_resource(value, request=request), value)
            read_response_resource(dict(value, output=[function, self.local]), request=request)
            for bad in (dict(old, call_id=self.local['id']), dict(old, id=self.local['call_id'])):
                for rows in ([self.local, bad], [bad, self.local]):
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'action conflicts'):
                        read_response_resource(dict(value, output=rows), request=request)

    def test_patch_result_in_resolved_history_preserves_optional_output(self):
        row = dict(type='apply_patch_call_output', id='out', call_id='pa', status='failed')
        variants = [row, dict(row, output=None), dict(row, output='')]
        request = dict(input=[dict(type='item_reference', id='a'), dict(type='item_reference', id='out')])
        for prior in variants:
            options = dict(request=request, tool_history=dict(referenced_items=[self.patch, prior]))
            for item in variants:
                resource = self.response(item)
                if item == prior:
                    self.assertIs(read_response_resource(resource, **options), resource)
                else:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                        read_response_resource(resource, **options)

    def test_action_cannot_take_a_visible_item_id_or_drop_its_program_caller(self):
        call = dict(id='f', type='function_call', name='lookup', call_id='new', arguments='{}')
        patch = dict(self.patch, caller=dict(type='program', caller_id='p'))
        row = dict(type='apply_patch_call_output', id='out', call_id='pa', status='failed')
        bound = dict(row, caller=patch['caller'])
        message = dict(type='message', role='user', id='msg', status='completed',
                       content=[dict(type='input_text', text='help')])
        ref = dict(type='item_reference', id='out')
        for prior, item in [([patch], row), ([patch, bound], dict(row, caller=None)),
                            ([patch], dict(bound, id='a')), ([patch, message], dict(bound, id='msg')),
                            ([self.patch, ref, message], dict(row, id='msg'))]:
            resource = self.response(call, item)
            opts = dict(request=dict(input=prior, tools=[dict(type='function', name='lookup')]), response_id='resp')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                response_client_calls(resource, **opts)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                response_tool_outputs(resource, {'new': '42'}, **opts)
        resource = self.response(bound)
        self.assertIs(read_response_resource(resource, request=dict(input=[patch, ref])), resource)

    def test_local_result_must_resolve_both_visible_aliases(self):
        second = dict(self.local, id='c', call_id='lc')
        legacy = dict(type='local_shell_call_output', id='b', output='ok')
        request = dict(input=[self.local, legacy, second])
        for target in ('lb', 'b'):
            resource = self.response(dict(legacy, call_id=target))
            self.assertIs(read_response_resource(resource, request=request), resource)
        for change in (dict(id='c', call_id='lb'), dict(id='b', call_id='lc'),
                       dict(id='q', call_id='b'), dict(id='q', call_id='lb'),
                       dict(call_id='b', output='changed')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                read_response_resource(self.response(dict(legacy, **change)), request=request)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
            read_response_resource(self.response(dict(legacy, call_id='b'), dict(legacy, id='q', call_id='lb')),
                                   request=request)

    def test_computer_result_follows_the_retrieval_projection(self):
        selector = 'computer_call_output.output.image_url'
        call = dict(type='computer_call', id='screen', call_id='old', status='completed')
        shot = dict(type='computer_screenshot', image_url='data:image/png;base64,AA==')
        receipt = dict(type='computer_call_output', id='o', call_id='old', output=shot)
        visible = dict(receipt, status='completed')
        hidden = dict(visible, output=dict(type='computer_screenshot'))
        request = dict(input=[call, receipt], include=[selector])
        restored = self.response(visible)
        cancel = dict(request=dict(request, include=[]), retrieval_include=CANCELLATION_INCLUDE)
        self.assertIs(read_response_resource(restored, **cancel), restored)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
            read_response_resource(self.response(hidden), **cancel)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
            read_response_resource(restored, request=dict(request, input=[call, hidden]))
        ref = dict(type='item_reference', id='o')
        self.assertIs(read_response_resource(restored, request=dict(request, input=[call, ref]),
                                             tool_history=dict(referenced_items=[hidden])), restored)
        for row, include, ok in [(visible, None, True), (hidden, [], True), (visible, [], False),
                                 (hidden, [selector], False), (dict(visible, status='failed'), None, False),
                                 (dict(visible, output=dict(shot, image_url='other')), None, False),
                                 (dict(hidden, output=dict(hidden['output'], file_id='file_2')), [], False)]:
            resource = self.response(row)
            if ok:
                self.assertIs(read_response_resource(resource, request=request, retrieval_include=include), resource)
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                    read_response_resource(resource, request=request, retrieval_include=include)

    def test_screenshot_sources_bind_answers_and_interrupted_results(self):
        include = ['computer_call_output.output.image_url']
        call = dict(type='computer_call', id='screen', call_id='old', status='completed')
        ref = dict(type='item_reference', id='o')
        shot = dict(type='computer_screenshot')
        hidden = dict(type='computer_call_output', id='o', call_id='old', output=shot, status='completed')
        visible = dict(hidden, output=dict(shot, image_url='AQ=='))
        request = dict(input=[call, ref], text=dict(format=dict(type='json_object')))
        options = dict(request=request, retrieval_include=include, tool_history=dict(referenced_items=[hidden]))
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='{}')])
        self.assertEqual(response_structured_text(self.response(visible, message), **options), '{}')
        for source in ({}, dict(image_url='AB=='), dict(image_url='https://u@host/'),
                       dict(file_id='x', image_url='AQ=='), dict(file_id='a/b'), dict(image_url=None)):
            result = dict(hidden, output=dict(shot, **source))
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(self.response(result, message), **options)
            if source:
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(self.response(result))
        self.assertIsNotNone(read_response_resource(self.response(hidden)))
        self.assertIsNotNone(read_response_resource(self.response(visible)))
        for original in (hidden, dict(visible, output=dict(shot, image_url='AB=='))):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(hidden), request=dict(input=[call, original]))

        file = dict(hidden, output=dict(shot, file_id='file1'))
        for status in ('failed', 'incomplete', 'cancelled'):
            value = dict(self.response(file), status=status)
            opts = dict(request=dict(input=[call, file]))
            self.assertIs(read_response_resource(value, **opts), value)
            fragment = dict(type='computer_call_output', status='incomplete')
            read_response_resource(dict(value, output=[fragment, dict(diagnostic='stop')]), **opts)
            for items in ([hidden], [visible], [dict(file, call_id='foreign')],
                          [dict(file, output=dict(shot, file_id='file2'))], [file, dict(file, id='o2')],
                          [dict(fragment, status='completed')]):
                bad = dict(value, output=items)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(bad, **opts)
                if status != 'cancelled':
                    cursor = ResponseStreamCursor('resp', 2)
                    event = dict(type='response.'+status, response=bad, sequence_number=3)
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal([event], cursor=cursor, **opts)
                    self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_screenshot_confirmation_uses_the_frozen_call_even_without_old_result(self):
        check = dict(id='A', code='approve', message='inspect')
        call = dict(type='computer_call', id='screen', call_id='old', status='completed',
                    pending_safety_checks=[check, dict(id='B')])
        request = dict(input=[call, dict(type='item_reference', id='o')])
        row = dict(type='computer_call_output', id='o', call_id='old', status='completed',
                   output=dict(type='computer_screenshot', file_id='file1'))
        for acks in [[], [check], [check, check], [dict(id='B'), dict(check, code='')],
                     [dict(id='B', message='new'), check]]:
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unconfirmed'):
                read_response_resource(self.response(dict(row, acknowledged_safety_checks=acks)), request=request)
        good = self.response(dict(row, acknowledged_safety_checks=[dict(id='B'), dict(id='A', code='approve')]))

        def events():
            check['code'] = 'changed'
            yield dict(type='response.completed', response=good, sequence_number=3)

        cursor = ResponseStreamCursor('resp', 2)
        self.assertIs(read_response_terminal(events(), request=request, cursor=cursor), good)
        self.assertTrue(cursor.terminal)

    def test_local_shell_reserves_both_aliases_but_not_unrelated_item_ids(self):
        old = self.local
        result = dict(type='local_shell_call_output', id='result', call_id=old['call_id'], output='ok')
        original = dict(self.request, input=[old, result])
        fresh = dict(old, id='entry', call_id='next')
        for change in (dict(id=old['id']), dict(id=old['call_id']),
                       dict(call_id=old['id']), dict(call_id=old['call_id'])):
            new = dict(fresh, **change)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(new), request=original)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(old, new), request=self.request)
        legacy = dict(self.request, input=[dict(type=result['type'], id=old['id'], output='ok')])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'local shell'):
            read_response_resource(self.response(dict(fresh, call_id=old['id'])), request=legacy)
        for item in (fresh, dict(fresh, id=fresh['call_id']), dict(fresh, call_id=result['id']),
                     dict(self.patch, call_id=old['id'])):
            value = self.response(item)
            self.assertIs(read_response_resource(value, request=original), value)

    def test_mixed_direct_actions_and_request_limits(self):
        resource = self.response(self.patch, self.local)
        self.assertIs(read_response_resource(resource, request=self.request), resource)
        for change in [dict(parallel_tool_calls=False), dict(tool_choice=dict(type='local_shell')),
                       dict(tool_choice=dict(type='allowed_tools', tools=[dict(type='apply_patch')])),
                       dict(tools=[dict(type='apply_patch', allowed_callers=['programmatic'])])]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=dict(self.request, **change))
        for duplicate in [dict(id='a'), dict(call_id='pa')]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(self.patch, dict(self.local, **duplicate)), request=self.request)

    def test_action_shapes_and_diagnostic_response(self):
        for changes in [dict(command=[]), dict(command=['']), dict(command=['x', '\0']),
                        dict(env={'x': 1}), dict(timeout_ms=True), dict(user=1), dict(extra='x')]:
            item = dict(self.local, action=dict(self.local['action'], **changes))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(item), request=self.request)
        for changes in [dict(path=''), dict(type='delete_file'), dict(diff=None), dict(path='\ud800')]:
            item = dict(self.patch, operation=dict(self.patch['operation'], **changes))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(item), request=self.request)
        failed = dict(self.response(dict(self.local, status='incomplete')), status='incomplete')
        self.assertIs(read_response_resource(failed, request=self.request), failed)

    def test_program_patch_and_resumed_history(self):
        parent = dict(type='program', id='p', call_id='parent', fingerprint='seal', code='go()')
        child = dict(self.patch, caller=dict(type='program', caller_id='parent'))
        tools = [dict(type='programmatic_tool_calling'), dict(type='apply_patch', allowed_callers=['programmatic'])]
        request = dict(tools=tools, tool_choice=tools[0], parallel_tool_calls=False)
        result = self.response(parent, child)
        events = [dict(type='response.output_item.' + phase, output_index=i, item=item)
                  for i, item in enumerate(result['output']) for phase in ('added', 'done')]
        events.append(dict(type='response.completed', response=result))
        self.assertIs(read_response_terminal(events, request=request), result)
        continued = dict(input=[parent], tools=[], tool_choice='none')
        self.assertEqual(read_response_resource(self.response(child), request=continued)['output'], [child])
        end = dict(type='program_output', call_id='parent', result='', status='completed', id='end')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response(child), request=dict(continued, input=[parent, end]))

    def test_selector_replacement_and_structured_action_only(self):
        request = dict(self.request, text=dict(format=dict(type='json_object')), tool_choice='required')
        self.assertEqual(read_response_resource(self.response(self.patch), request=request)['output'], [self.patch])
        answer = dict(type='message', status='completed', role='assistant',
                      content=[dict(type='output_text', text='{}')])
        for action in (self.patch, self.local):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with client action'):
                read_response_resource(self.response(action, answer), request=request)
        request['input'] = [dict(type='additional_tools', tools=[
            dict(type='apply_patch', allowed_callers=['programmatic'])])]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response(self.patch), request=request)
        request['input'].append(dict(type='additional_tools', tools=[dict(type='apply_patch')]))
        self.assertEqual(read_response_resource(self.response(self.patch), request=request)['output'], [self.patch])

    def test_computer_action_variant_selection_and_preview_coordinates(self):
        click = dict(type='click', x=9, y=4, button='left')
        modern = dict(type='computer')
        preview = dict(type='computer_use_preview', display_width=10, display_height=5, environment='browser')
        call = dict(type='computer_call', id='cu', call_id='act', pending_safety_checks=[], status='completed')
        batch, single = dict(call, actions=[click, dict(type='screenshot')]), dict(call, action=click)
        for tool, item in [(modern, batch), (preview, single)]:
            request = dict(input='lookup', tools=[tool], tool_choice=dict(type=tool['type']))
            resource = self.response(item)
            self.assertIs(read_response_resource(resource, request=request), resource)
            self.assertEqual(response_client_calls(resource, request=request), [])
            for change in [dict(tool_choice='none'), dict(tools=[]), dict(tools=[preview, modern]),
                           dict(tools=[preview if tool == modern else modern])]:
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(resource, request=dict(request, **change))
        for action in [dict(click, x=10), dict(click, y=5), dict(click, x=False), dict(click, x=-1),
                       dict(type='drag', path=[dict(x=10, y=0)]), dict(type='keypress', keys=[]),
                       dict(type='drag', path=[]), dict(type='move', x=0.5, y=0)]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(dict(call, action=action)), request=request)
        for bad in [call, dict(batch, actions=[]), dict(batch, action=click),
                    dict(batch, pending_safety_checks=[dict(id='p'), dict(id='p')])]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response(bad), request=dict(input='lookup', tools=[modern]))
        failed = dict(self.response(call), status='failed', error=dict(code='server_error', message='busy'))
        self.assertIs(read_response_resource(failed, request=request), failed)

    def test_computer_echo_binds_initial_slot_not_later_replacement(self):
        lookup = dict(type='function', name='lookup')
        tool = dict(type='computer_use_preview', display_width=10, display_height=5, environment='browser')
        tools = [lookup, tool]
        action = dict(type='computer_call', id='cu', call_id='act', pending_safety_checks=[],
                      status='completed', action=dict(type='move', x=9, y=4))
        call = dict(type='function_call', id='f', call_id='next', name='lookup', arguments='{}')
        req = dict(input='lookup', tools=tools)
        value = self.response(action, call)
        self.assertEqual(response_client_calls(value, request=req), [call])
        for echo in [[lookup], tools[::-1], [lookup, dict(type='computer')],
                     [lookup, dict(tool, display_width=3)], [lookup, dict(tool, environment='linux')]]:
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(value, tools=echo), request=req)
        value['tools'] = tools
        for identifier in ['cu', 'prior']:
            message = dict(type='message', id=identifier, role='user', status='completed',
                           content=[dict(type='input_text', text='lookup')])
            original = dict(req, input=[message])
            if identifier == 'cu':
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(value, request=original)
            else:
                self.assertEqual(response_client_calls(value, request=original), [call])
        later = dict(type='additional_tools', tools=[dict(tool, display_width=20)])
        request = dict(req, input=[later])
        action['action']['x'] = 19
        self.assertEqual(response_client_calls(value, request=request), [call])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(dict(value, tools=[lookup, *later['tools']]), request=request)

    def test_computer_events_freeze_batch_and_confirmations_before_recovery(self):
        call = dict(type='computer_call', id='cu', call_id='act', status='completed',
                    actions=[dict(type='move', x=1, y=2),dict(type='screenshot')],
                    pending_safety_checks=[dict(id='p', message='review')])
        req = dict(input='lookup', tools=[dict(type='computer')])
        start = dict(call, status='in_progress', actions=[], pending_safety_checks=[])
        events = [dict(type='response.created', response=dict(id='resp'), sequence_number=0),
                  dict(type='response.output_item.added', output_index=0, item=start, sequence_number=1),
                  dict(type='response.output_item.done', output_index=0, item=call, sequence_number=2)]
        for change in [dict(actions=call['actions'][::-1]), dict(pending_safety_checks=[]),
                       dict(pending_safety_checks=[dict(id='p', message='other')])]:
            cursor = ResponseStreamCursor()
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, request=req, cursor=cursor,
                                       retrieve_stored=lambda _: self.response(dict(call, **change)))
            self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
            final = dict(type='response.completed', response=self.response(call), sequence_number=3)
            read_response_terminal([*events[1:], final], request=req, cursor=cursor)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (3, True))
            changed = dict(events[1], item=dict(call, status='in_progress', actions=call['actions'][::-1]))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([events[0], changed, events[2], final], request=req)

    def test_local_argv_is_frozen_before_lookup_and_replay(self):
        start = dict(self.local, status='in_progress', action=dict(type='exec', command=[], env={}))
        events = [dict(type='response.created', response=dict(id='resp'), sequence_number=0),
                  dict(type='response.output_item.added', output_index=0, item=start, sequence_number=1),
                  dict(type='response.output_item.done', output_index=0, item=self.local, sequence_number=2)]
        cursor = ResponseStreamCursor()

        def changed(_):
            self.local['action']['command'][0] = 'changed'
            return self.response(self.local)

        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request, cursor=cursor, retrieve_stored=changed)
        self.assertEqual(cursor.sequence_number, 0)
        self.local['action']['command'][0] = 'read'
        events.append(dict(type='response.completed', response=self.response(self.local), sequence_number=3))
        read_response_terminal(events[1:], request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 3)


class ResponseCallTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(tools=[dict(type='function', name='lookup')])
        self.call = dict(type='function_call', id='fc_a', call_id='call_a',
                         name='lookup', arguments='{}', status='completed')
        self.response = dict(object='response', id='resp_a', status='completed', output=[self.call])
        self.events = [
            dict(type='response.created', response=dict(id='resp_a')),
            dict(type='response.output_item.added', output_index=0,
                 item=dict(self.call, status='in_progress', arguments='')),
            dict(type='response.function_call_arguments.delta', item_id='fc_a',
                 output_index=0, delta='{}'),
            dict(type='response.function_call_arguments.done', item_id='fc_a',
                 output_index=0, arguments='{}'),
            dict(type='response.output_item.done', output_index=0, item=dict(self.call)),
            dict(type='response.completed', response=self.response)]
        for n, event in enumerate(self.events):
            event['sequence_number'] = n

    def test_original_cache_options_before_dispatch_or_cursor_commit(self):
        fields = dict(prompt_cache_key='𐀀' * 512, prompt_cache_retention='in-memory',
                      prompt_cache_options=dict(mode='explicit', ttl='12h', comparison_response_id='resp_p'))
        body = dict(self.request, input='Q', extra_body=fields)
        usage = dict(input_tokens=1, output_tokens=1, total_tokens=2,
                     input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                     output_tokens_details=dict(reasoning_tokens=0))
        reply = dict(self.response, usage=usage, **fields)
        reply['prompt_cache_retention'] = 'in_memory'
        self.assertEqual(response_client_calls(reply, request=body), [self.call])
        for key in fields:
            missing = dict(reply)
            del missing[key]
            with self.subTest(key=key), self.assertRaisesRegex(ResponseStreamProtocolError, 'cache'):
                response_client_calls(missing, request=body)
        for change in (dict(prompt_cache_key='private-cache'), dict(prompt_cache_retention='24h'),
                       dict(prompt_cache_options=dict(mode='explicit', ttl='12h')),
                       dict(prompt_cache_options=dict(fields['prompt_cache_options'], prewarm=False))):
            bad = dict(reply, **change)
            cursor = ResponseStreamCursor()
            events = self.events[:-1] + [dict(self.events[-1], response=bad)]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache') as error:
                read_response_terminal(events, request=body, cursor=cursor)
            self.assertNotIn('private-cache', str(error.exception))
            # Pending tool events are private until the terminal is verified.
            self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
            recovered = self.events[1:-1] + [dict(self.events[-1], response=reply)]
            self.assertIs(read_response_terminal(recovered, request=body, cursor=cursor), reply)

    def test_output_cannot_hide_requested_fields_by_omitting_the_envelope(self):
        fields = dict(user='u', safety_identifier='s', personality='friendly', prompt_cache_key='',
                      prompt_cache_retention='24h', prompt_cache_options=dict(mode='explicit'))
        for key, value in fields.items():
            body = dict(self.request, input='Q', **{key: value})
            reason = 'cache' if key.startswith('prompt_cache_') else key
            message = dict(type='message', role='assistant', content=[dict(type='output_text', text='A')])
            with self.subTest(key=key):
                with self.assertRaisesRegex(ResponseStreamProtocolError, reason):
                    response_client_calls(self.response, request=body)
                with self.assertRaisesRegex(ResponseStreamProtocolError, reason):
                    read_response_resource(dict(self.response, output=[message]), request=body)
                cursor = ResponseStreamCursor()
                with self.assertRaisesRegex(ResponseStreamProtocolError, reason):
                    read_response_terminal(self.events, request=body, cursor=cursor)
                # The opening ID notification is valid, the result is not committed.
                self.assertEqual((cursor.response_id, cursor.sequence_number, cursor.terminal),
                                 (self.response['id'], 0, False))

    def test_cache_defaults_only_from_known_request_fields(self):
        body = dict(self.request, input='Q')
        old = dict(self.response, store=True)
        self.assertEqual(response_client_calls(old, request=body), [self.call])
        unexpected = dict(old, prompt_cache_key='')
        for fields in ({}, dict(prompt_cache_key=None)):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache'):
                response_client_calls(unexpected, request=dict(body, **fields))
        for fields in (dict(prompt_cache_retention='24h'), dict(prompt_cache_options={})):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache'):
                response_client_calls(old, request=dict(body, **fields))
        self.assertEqual(response_client_calls(unexpected, request=self.request), [self.call])
        self.assertEqual(response_client_calls(unexpected, request=dict(body, prompt_cache_key='')), [self.call])
        partial = dict(self.request, prompt_cache_key='secret')
        sdk = SimpleNamespace(**old, model_extra={'prompt_cache_key':'secret'}, model_fields_set=set(old))
        self.assertIs(read_response_resource(sdk, request=partial), sdk)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache key'):
            read_response_resource(dict(old, model_extra=sdk.model_extra), request=partial)

    def test_prompt_restricts_actual_dispatch_without_granting_calls(self):
        body = dict(self.request, prompt=dict(id='pmpt_a', version='1'))
        reply = dict(self.response, prompt=body['prompt'])
        other = dict(type='function', name='other')
        for choice in ('none', other, dict(type='allowed_tools', mode='auto', tools=[other])):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(reply, tool_choice=choice), request=body)
        second = dict(self.call, id='fc_b', call_id='call_b')
        multiple = dict(reply, output=[self.call, second])
        for options in (dict(parallel_tool_calls=False), dict(tool_choice=body['tools'][0])):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(multiple, **options), request=body)
        self.assertEqual(response_client_calls(dict(multiple, parallel_tool_calls=True), request=body),
                         [self.call, second])
        self.assertEqual(response_client_calls(dict(reply, tool_choice='none', output=[]), request=body), [])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(dict(reply, tool_choice=other, output=[]), request=body)
        # A program resumed from history can finish even with new direct calls disabled.
        program = dict(type='program', id='p', call_id='run', code='run()', fingerprint='seal')
        child = dict(self.call, caller=dict(type='program', caller_id='run'))
        self.assertEqual(response_client_calls(dict(reply, output=[child], tool_choice='none'),
                                               request=dict(body, input=[program])), [child])

    def test_prompt_selector_prefers_global_and_rejects_ambiguous_bare_names(self):
        prompt = dict(id='pmpt_a', version='1')
        tool = self.request['tools'][0]
        group = dict(type='namespace', name='docs', tools=[tool])
        body = dict(input='Q', prompt=prompt, tools=[tool, group])
        reply = dict(self.response, prompt=prompt, tool_choice=tool)
        self.assertEqual(response_client_calls(reply, request=body), [self.call])
        nested = dict(self.call, namespace='docs')
        reply['output'] = [nested]
        for tools in ([tool, group], [group, dict(group, name='also')]):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(reply, request=dict(body, tools=tools))
        reply['tool_choice'] = dict(tool, name='docs.lookup')
        self.assertEqual(response_client_calls(reply, request=body), [nested])
        hidden = dict(body, input=[dict(type='item_reference', id='msg_prior')])
        self.assertEqual(response_client_calls(reply, request=hidden), [nested])

    def test_prompt_required_accepts_only_possible_prewarm_or_real_work(self):
        body = dict(prompt=dict(id='pmpt_a', version='1'))
        usage = dict(input_tokens=2, output_tokens=0, total_tokens=2,
                     input_tokens_details=dict(cached_tokens=0), output_tokens_details=dict(reasoning_tokens=0))
        for choice in ('required', self.request['tools'][0]):
            reply = dict(self.response, prompt=body['prompt'], tool_choice=choice, output=[], usage=usage)
            self.assertIs(read_response_resource(reply, request=body), reply)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, request=dict(body, prompt_cache_options={}))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(reply, usage=dict(usage, output_tokens=1, total_tokens=3)), request=body)
            msg = dict(type='message', role='assistant', content=[dict(type='refusal', refusal='No')])
            self.assertEqual(response_client_calls(dict(reply, output=[msg]), request=body), [])
        web = dict(type='web_search_call', id='ws_a', status='completed',
                   action=dict(type='search', query='q', queries=['q']))
        self.assertEqual(response_client_calls(dict(reply, output=[web], tool_choice='required'), request=body), [])

    def test_stored_empty_tool_list_must_match_the_initial_catalog(self):
        from unittest.mock import Mock
        client = Mock()
        get = client.with_options.return_value.responses.retrieve
        usage = dict(input_tokens=8, output_tokens=2, total_tokens=10,
                     input_tokens_details=dict(cached_tokens=5), output_tokens_details=dict(reasoning_tokens=2))
        reply = dict(self.response, output=[], store=True, background=False, metadata={}, usage=usage,
                     tool_choice='auto', parallel_tool_calls=True, max_tool_calls=None, created_at=1)
        options = dict(response_id=reply['id'])
        for body in (dict(input='Q'), dict(input='Q', tools=[])):
            for bad in (reply, dict(reply, tools=None), dict(reply, tools=[dict(type='web_search')])):
                get.return_value = bad
                with self.assertRaises(ResponseStreamProtocolError):
                    retrieve_stored_response(client, body, **options)
            get.return_value = dict(reply, tools=[])
            self.assertIs(retrieve_stored_response(client, body, **options), get.return_value)
        get.reset_mock()
        with self.assertRaises(ResponseStreamProtocolError):
            retrieve_stored_response(client, dict(input='Q', tools=None), **options)
        get.assert_not_called()

    def test_prompt_restricts_charged_work(self):
        body = dict(prompt=dict(id='pmpt_a', version='1'))
        file = dict(type='file_search_call', id='fs_a', status='completed', queries=['q'], results=None)
        web = dict(type='web_search_call', id='ws_a', status='completed',
                   action=dict(type='search', query='q', queries=['q']))
        reply = dict(self.response, prompt=body['prompt'], output=[file, web])
        self.assertIs(read_response_resource(reply, request=body), reply)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
            read_response_resource(dict(reply, max_tool_calls=1), request=body)

    def test_direct_and_program_calls_have_distinct_start_conditions(self):
        events = deepcopy(self.events)
        start = events[1]['item']
        start.pop('status')
        self.assertIs(read_response_terminal(events, request=self.request), events[-1]['response'])
        for status in ('completed', 'incomplete'):
            start['status'] = status
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, request=self.request)
        start.update(status='in_progress', arguments='{')
        events[2]['delta'] = '}'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request)
        parent = dict(type='program', id='p', call_id='parent', code='text(42)', fingerprint='seal')
        request = dict(input=[parent], tools=[dict(type='programmatic_tool_calling')])
        for item in (start, events[4]['item'], events[5]['response']['output'][0]):
            item.update(caller=dict(type='program', caller_id='parent'), status='completed')
        for after in (None, 1):
            cursor = ResponseStreamCursor('resp_a', after)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events[2:] if after else events, cursor=cursor, request=request)
            self.assertEqual(cursor.sequence_number, after or 0)
        del events[2]
        for n, event in enumerate(events):
            event['sequence_number'] = n
        start['arguments'] = '{}'
        self.assertIs(read_response_terminal(events, request=request), events[-1]['response'])
        start['arguments'] = '{'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events[:2], request=request, retrieve_stored=lambda _: events[-1]['response'])

    def test_client_tool_ownership_survives_partial_replay(self):
        echo = dict(item_id='fc_a', name='lookup', call_id='call_a', namespace=None,
                    caller=dict(type='direct'), **{'async':False})
        for slot in (1, 2, 3, 4):
            events = list(self.events)
            events[slot] = dict(events[slot], **echo, vendor_extension=True)
            self.assertIs(read_response_terminal(events, request=self.request), self.response)
            for update in (dict(call_id='different'), dict(namespace='other'), dict(item_id='other'),
                           dict(caller=dict(type='program', caller_id='run')), dict(caller=dict(type='direct', x=1)),
                           {'async':True}, {'async':0}, {'async':None}, dict(async_=False),
                           dict(agent=dict(agent_name='root/other')), dict(agent=None),
                           dict(action='list_agents'), dict(role='assistant')):
                events[slot] = dict(self.events[slot], **update)
                for after in ((None, 1) if slot > 1 else (None,)):
                    cursor = ResponseStreamCursor('resp_a', after)
                    with self.subTest(slot=slot, after=after, update=update), self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal(events[2:] if after else events, request=self.request, cursor=cursor)
                    self.assertFalse(cursor.terminal)
                    self.assertEqual(cursor.sequence_number, after or 0)
        first, end = self.events[2:4]
        for key, value in (('call_id', 'wrong'), ('namespace', 'other'), ('async', True)):
            changed = [dict(first, **{key:value}), dict(end, **{key:echo[key]})]
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(changed + self.events[4:], cursor=ResponseStreamCursor('resp_a', 1),
                                       request=self.request)
        for item in (self.events[1]['item'], self.events[4]['item'], self.call, self.request['tools'][0]):
            item['async'] = True
        self.events[2]['async'] = True
        self.assertIs(read_response_terminal(self.events, request=self.request), self.response)
        # An SDK may synthesize an absent optional field, or retain an
        # actual extension separately from the declared fields.
        projected = SimpleNamespace(**self.call, model_fields_set=set(self.call), agent=None, model_extra={})
        saved = dict(self.response, output=[projected])
        self.assertEqual(response_client_calls(saved, request=self.request), [projected])
        projected.model_extra['agent'] = dict(agent_name='root/other')
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(saved, request=self.request)
        nested = dict(self.call, model_extra=dict(agent='extension'))
        self.assertEqual(response_client_calls(dict(saved, output=[nested]), request=self.request), [nested])
        event = SimpleNamespace(**first, model_fields_set=set(first), model_extra=dict(call_id='wrong'))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([event, *self.events[3:]], request=self.request,
                                   cursor=ResponseStreamCursor('resp_a', 1))

    def test_argument_events_bind_each_explicit_name(self):
        for slot in (2, 3):
            for name in (None, '', False, ' lookup', 'search'):
                events = list(self.events)
                events[slot] = dict(events[slot], name=name)
                for after in (None, 1):
                    cursor = ResponseStreamCursor('resp_a', after)
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal(events[2:] if after else events,
                                               cursor=cursor, request=self.request)
                    self.assertFalse(cursor.terminal)
                    self.assertEqual(cursor.sequence_number, after or 0)
        # A conflicting suffix cannot be repaired by naming the correct tool at done.
        prefix = [dict(self.events[2], name='search'), dict(self.events[3], name='lookup')]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(prefix + self.events[4:], request=self.request,
                                   cursor=ResponseStreamCursor('resp_a', 1))
        for index in (2, 3):
            events = list(self.events)
            events[index] = dict(events[index], name='lookup')
            self.assertIs(read_response_terminal(events, request=self.request), self.response)

    def test_projected_refusal_cannot_vanish_before_dispatch(self):
        part = dict(type='refusal', refusal='Declined')
        note = dict(type='message', id='m', role='assistant', status='completed', content=[part])
        event = dict(output_index=1, content_index=0, item_id='m')
        terminal = dict(self.events[-1], sequence_number=6)
        for bad in (dict(refusal='Declined'), dict(type='output_text', text='OK', refusal='Declined')):
            row = dict(event, type='response.content_part.done', part=bad, sequence_number=5)
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'refusal part type'):
                read_response_terminal(self.events[:-1] + [row, terminal], cursor=cursor,
                                       request=dict(self.request, stream=True))
            self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
        for request in (None, dict(self.request, stream=False)):
            for row in (dict(event, type='response.refusal.delta', delta='D'),
                        dict(event, type='response.refusal.done', refusal='Declined'),
                        dict(event, type='response.content_part.done', part=part),
                        dict(type='response.output_item.done', output_index=1, item=note),
                        dict(type='response.refusal.delta', delta='D')):
                prefix = self.events[:-1] + [dict(row, sequence_number=5)]
                for suffix in ([terminal], []):
                    cursor = ResponseStreamCursor()
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'projected refusal|Projected refusal'):
                        read_response_terminal(prefix + suffix, request=request, cursor=cursor,
                                               retrieve_stored=lambda _: self.response)
                    self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
            agent = dict(agent_name='child')
            valid = dict(self.response, output=[self.call, dict(note, agent=agent)])
            row = dict(event, type='response.refusal.done', refusal='Declined', sequence_number=5, agent=agent)
            self.assertIs(read_response_terminal(self.events[:-1] + [row, dict(terminal, response=valid)],
                                                 request=request), valid)

    def test_new_actions_cannot_reuse_call_ids_from_input_or_resolved_references(self):
        prior = dict(self.call, id='prior')
        key = self.call['call_id']
        result = dict(type='function_call_output', id='r', call_id=key, output='done')
        patch = dict(type='apply_patch_call_output', call_id=key, status='completed')
        owned = dict(result, call_id='other', caller=dict(type='program', caller_id=key))
        mcp = dict(type='mcp_call', id=key, status='completed')
        for inputs in ([prior, result], [result, dict(type='item_reference', id='gap')], [owned],
                       [patch], [mcp], [dict(type='mcp_approval_request', id=key)]):
            original = dict(self.request, input=inputs)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'already in history'):
                response_client_calls(self.response, request=original)
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'already in history'):
                read_response_terminal(self.events, cursor=cursor, request=original)
            self.assertEqual(cursor.sequence_number, 0)
            self.assertFalse(cursor.terminal)

        lookup = dict(self.request, input=[dict(type='item_reference', id='r')])
        options = dict(request=lookup, tool_history=dict(referenced_items=[result]))

        def mutate():
            yield self.events[0]
            result['call_id'] = 'changed'
            yield from self.events[1:]

        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'already in history'):
            read_response_terminal(mutate(), cursor=cursor, **options)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'settings changed'):
            read_response_terminal(self.events[1:], cursor=cursor, **options)
        self.assertEqual(response_client_calls(self.response, **options), [self.call])
        for change in (dict(id='new'), dict(caller=owned['caller']), dict(approval_request_id='a')):
            cursor = ResponseStreamCursor()
            original = dict(self.request, input=[dict(mcp, id='prev')])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal(self.events[:1], cursor=cursor, request=original)
            changed = dict(original, input=[dict(original['input'][0], **change)])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'settings changed'):
                read_response_terminal(self.events[1:], cursor=cursor, request=changed)
            self.assertEqual(cursor.sequence_number, 0)
            self.assertIs(read_response_terminal(self.events[1:], cursor=cursor, request=original), self.response)
        fresh = dict(self.request, input=[dict(prior, call_id='fresh'), dict(result, call_id='fresh')])
        self.assertEqual(response_client_calls(self.response, request=fresh), [self.call])
        interrupted = dict(self.response, status='cancelled')
        self.assertEqual(response_client_calls(interrupted, request=dict(self.request, input=[prior])), [])

    def test_call_resume_from_progress_needs_full_output(self):
        request = dict(self.request, stream=True, text=dict(format=dict(type='json_object')))
        check_progress_resume(self, self.events, request)

    def test_interrupted_client_tool_ownership_without_item_events(self):
        for family in ('function', 'custom'):
            request = dict(tools=[dict(type=family, name='lookup')])
            item = dict(self.call, arguments='{"p":', status='incomplete')
            if family == 'custom':
                item.update(type='custom_tool_call', input=item.pop('arguments'))
            for state in ('failed', 'incomplete', 'cancelled'):
                def read(reply, cursor):
                    frames = [] if state == 'cancelled' else [
                        dict(self.events[-1], type='response.' + state, response=reply)]
                    return read_response_terminal(frames, request=request, cursor=cursor,
                                                  retrieve_stored=lambda _: reply)
                good = dict(self.response, status=state, output=[item])
                self.assertEqual(response_client_calls(good, request=request), [])
                for change in (dict(agent=dict(agent_name='root/other')), dict(action=None), dict(role='assistant')):
                    bad = dict(good, output=[dict(item, **change)])
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(bad, request=request)
                    cursor = ResponseStreamCursor('resp_a', 4)
                    with self.assertRaises(ResponseStreamProtocolError):
                        read(bad, cursor)
                    self.assertEqual((cursor.terminal, cursor.sequence_number), (False, 4))
                cursor = ResponseStreamCursor('resp_a', 4)
                self.assertIs(read(good, cursor), good)
                # Stored cancellation does not invent an SSE sequence.
                expected = (False, 4) if state == 'cancelled' else (True, 5)
                self.assertEqual((cursor.terminal, cursor.sequence_number), expected)

    def test_later_failure_cannot_rewrite_an_observed_call(self):
        for state in ('failed', 'incomplete'):
            final = dict(self.response, status=state)
            frames = self.events[:-1]
            for output in ([], [dict(self.call, call_id='different')], [dict(self.call, name='other')],
                           [dict(self.call, arguments='{"different":1}')],
                           [dict(self.call, status='incomplete')], [dict(self.call, namespace='other')]):
                saved = dict(final, output=output)
                end = dict(self.events[-1], type='response.' + state, response=saved)
                for lookup in (True, False):
                    cursor = ResponseStreamCursor()
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal(frames if lookup else frames + [end],
                            cursor=cursor, request=self.request,
                            retrieve_stored=lambda _: saved if lookup else self.fail('unexpected GET'))
                    self.assertEqual((cursor.terminal, cursor.sequence_number), (False, 0))
                    result = read_response_terminal(frames[1:] + [dict(end, response=final)],
                                                    cursor=cursor, request=self.request)
                    self.assertEqual(response_client_calls(result, request=self.request), [])
                    self.assertTrue(cursor.terminal)
            # An independent diagnostic can have no retained output at all.
            self.assertEqual(response_client_calls(dict(final, output=[]), request=self.request), [])

    def test_partial_call_needs_no_arguments_done_or_parseable_payload(self):
        prefix = self.events[:2] + [dict(self.events[2], delta='{"path":')]
        partial = dict(self.call, arguments='{"path":', status='incomplete')
        for state in ('incomplete', 'failed'):
            saved = dict(self.response, status=state, output=[partial])
            events = list(prefix)
            if state == 'incomplete':
                events.append(dict(self.events[4], sequence_number=3, item=partial))
            end = dict(type='response.' + state, sequence_number=len(events), response=saved)
            self.assertIs(read_response_terminal(events + [end], request=self.request), saved)
            self.assertEqual(response_client_calls(saved, request=self.request), [])
            for change in (dict(delta='{"other":'), dict(item_id='foreign'), dict(name='other')):
                bad = list(events)
                bad[2] = dict(bad[2], **change)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(bad + [end], request=self.request)
            # A GET can extend an interrupted prefix but a closed item binds the entire payload.
            more = dict(partial, arguments='{"path":"docs/')
            later = dict(saved, output=[more])
            self.assertIs(read_response_terminal(prefix, request=self.request,
                                                retrieve_stored=lambda _: later), later)
            if state == 'incomplete':
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(prefix + [dict(events[-1], item=more), dict(end, response=later)],
                                           request=self.request)

    def test_only_projected_custom_items_can_omit_truncated_status(self):
        for custom in (True, False):
            field = 'input' if custom else 'arguments'
            kind = 'custom_tool_call' if custom else 'function_call'
            tag = 'custom_tool_call_input' if custom else 'function_call_arguments'
            request = dict(stream=True, tools=[dict(type='custom' if custom else 'function', name='lookup')])
            call = dict(type=kind, id='fc_a', call_id='call_a', name='lookup', **{field: 'raw'})
            frames = [self.events[0], dict(self.events[1], item=dict(call, **{field: ''})),
                      dict(self.events[2], type='response.' + tag + '.delta', delta='raw'),
                      dict(self.events[4], item=call, sequence_number=3)]
            saved = dict(self.response, status='incomplete', output=[call])
            end = dict(type='response.incomplete', sequence_number=4, response=saved)
            if custom:
                self.assertIs(read_response_terminal(frames + [end], request=request), saved)
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(frames + [end], request=request)
            for status in ('completed', 'incomplete', None):
                changed = dict(end, response=dict(saved, output=[dict(call, status=status)]))
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(frames + [changed], request=request)

    def test_cancelled_call_binds_partial_arguments_without_dispatch(self):
        for custom in (False, True):
            kind, key, tag = (('custom_tool_call', 'input', 'custom_tool_call_input') if custom else
                              ('function_call', 'arguments', 'function_call_arguments'))
            item = dict(type=kind, id='fc_a', call_id='call_a', name='lookup', status='in_progress')
            events = [self.events[0], dict(self.events[1], item=dict(item, **{key: ''})),
                      dict(self.events[2], type='response.' + tag + '.delta', delta='{"a":')]
            item[key] = '{"a":1'
            saved = dict(self.response, status='cancelled', output=[item])
            request = dict(stream=True, tools=[dict(type='custom' if custom else 'function', name='lookup')])
            self.assertIs(read_response_terminal(events, request=request, retrieve_stored=lambda _: saved), saved)
            self.assertEqual(response_client_calls(saved, request=request), [])
            for output in ([], [dict(item, call_id='c')], [dict(item, name='other')],
                           [dict(item, **{key: '{"b":1'})], [dict(item, id='fc_b')]):
                with self.subTest(output=output), self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal(events, request=request, retrieve_stored=lambda _: dict(saved, output=output))
        saved = dict(self.response, status='cancelled')
        self.assertIs(read_response_terminal(self.events[:-1], request=self.request,
                                             retrieve_stored=lambda _: saved), saved)
        self.call['arguments'] = '{"more":1}'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:-1], request=self.request, retrieve_stored=lambda _: saved)

    def test_resume_cannot_change_tools_even_if_new_receipt_agrees(self):
        self.request.update(tool_choice=dict(type='function', name='lookup'),
                            parallel_tool_calls=False, max_tool_calls=1)
        self.request['tools'][0].update(parameters=dict(type='object', properties={}), strict=True)
        original = deepcopy(self.request)
        cursor = ResponseStreamCursor()

        def interrupt():
            self.request['tools'][0]['strict'] = False
            yield self.events[0]

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(interrupt(), cursor=cursor, request=dict(extra_body=self.request))
        for modified in (self.request, dict(original, tool_choice='auto'), dict(original, max_tool_calls=2),
                         dict(original, parallel_tool_calls=True), {}, None):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
                read_response_terminal(self.events[1:], request=modified, cursor=cursor,
                                       retrieve_stored=lambda _: self.fail('unexpected lookup'))
            self.assertEqual(cursor.sequence_number, 0)
        self.response['tool_choice'] = 'auto'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool choice'):
            read_response_terminal(self.events[1:], cursor=cursor, request=original)
        self.assertEqual(cursor.sequence_number, 0)
        self.response['tool_choice'] = dict(name='lookup', type='function')
        self.assertIs(read_response_terminal(self.events[1:], cursor=cursor, request=original), self.response)
        self.assertEqual(cursor.sequence_number, 5)

    def test_tool_choice_preserves_wire_projection_and_supplied_fields(self):
        for family in ('local_shell', 'web_search', 'web_search_2025_08_26'):
            choice = dict(type=family)
            item = SimpleNamespace(type=family, name=None, model_fields_set={'type'})
            public = dict(type='allowed_tools', mode='required', tools=[item])
            request = dict(tool_choice=choice)
            result = dict(self.response, status='incomplete', output=[], tool_choice=public)
            self.assertIs(read_response_resource(result, request=request), result)
            for bad in (choice, dict(public, mode='auto'), dict(public, tools=[choice, choice]),
                        dict(public, tools=[dict(choice, name=None)])):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool choice'):
                    read_response_resource(dict(result, tool_choice=bad), request=request)
        for family in ('web_search_preview', 'web_search_preview_2025_03_11'):
            direct = dict(type=family)
            self.assertIsNotNone(read_response_resource(dict(result, tool_choice=direct),
                                                       request=dict(tool_choice=direct)))

    def test_native_limits_are_checked_before_progress_and_dispatch(self):
        request = dict(self.request, parallel_tool_calls=False, max_tool_calls=1)
        for patch in (dict(max_tool_calls=True), dict(parallel_tool_calls=0),
                      dict(max_tool_calls=None), dict(parallel_tool_calls=True)):
            value = dict(self.response, created_at=1, **request)
            value.update(patch)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool limits'):
                response_client_calls(value, request=request)
            cursor = ResponseStreamCursor()
            value.update(output=[], status='in_progress')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool limits'):
                read_response_terminal([dict(self.events[0], response=value)], cursor=cursor, request=request)
            self.assertIsNone(cursor.sequence_number)

    def test_exact_history_numbers_keep_implicit_strict_arguments(self):
        minimum = Decimal('0.25000000000000001')
        fn = dict(type='function', name='lookup', strict=None, output_schema=dict(type='number', minimum=minimum))
        record = dict(type='additional_tools', id='t', role='developer', tools=[fn])
        history = dict(inherited=dict(conversation='conv_q', items=[record]))
        opts = dict(request=dict(input='read', conversation='conv_q'), tool_history=history)
        response = dict(self.response, conversation=dict(id='conv_q'))
        for rule in (dict(minimum=minimum), dict(exclusiveMinimum=Decimal('0.25')),
                     dict(maximum=minimum), dict(exclusiveMaximum=Decimal('0.5')),
                     dict(multipleOf=minimum), dict(const=minimum), dict(enum=[minimum, 1])):
            fn['parameters'] = dict(type='object', properties=dict(score=dict(type='number', **rule)))
            self.call['arguments'] = '{}'
            with self.subTest(rule=rule), self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(response, **opts)
            self.call['arguments'] = '{"score":0.25000000000000001}'
            self.assertEqual(response_client_calls(response, **opts), [self.call])
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(response, {'call_a': '0.25'}, response_id='resp_a', **opts)
            self.assertEqual(response_tool_outputs(response, {'call_a': str(minimum)},
                                                   response_id='resp_a', **opts)[0]['output'], str(minimum))
        self.call['arguments'] = '{"score":0.25}'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            response_client_calls(response, **opts)
        self.call['arguments'] = '{}'
        fn['strict'] = False
        self.assertEqual(response_client_calls(response, **opts), [self.call])
        del fn['strict']
        fn['parameters']['additionalProperties'] = True
        self.assertEqual(response_client_calls(response, **opts), [self.call])

    def test_historical_nested_enums_compare_values_without_rounding(self):
        from tools.serve_responses.stream_client import _argument_binding
        precise = Decimal('0.25000000000000001')
        for left, right, strict in [
                (precise, Decimal('0.250000000000000010'), False),
                (precise, Decimal('0.25000000000000002'), True),
                (Decimal('-0'), 0, False), (1, True, True), (1, '1', True)]:
            # A duplicate value is invalid for new requests. Do not infer
            # required properties from such a declaration in older history.
            values = [dict(a=[left], b=0), dict(b=0, a=[right])]
            params = dict(type='object', properties=dict(score=dict(enum=values)))
            tool = dict(type='function', parameters=params)
            with self.subTest(values=values):
                self.assertIs(_argument_binding(tool, 'resp_a').strict, strict)

    def test_compaction_keeps_known_tools_and_replacements_in_order(self):
        seal = dict(type='compaction', id='s', encrypted_content='sealed')
        strict = dict(self.request['tools'][0], strict=True, parameters=dict(
            type='object', required=['path'], properties=dict(path=dict(type='string'))))
        add = dict(type='additional_tools', id='a', role='developer', tools=[strict])
        new = dict(add, id='b', tools=self.request['tools'])
        for history in ([add, seal], [new, add, seal], [new, seal, add]):
            request = dict(input=history)
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                read_response_terminal(self.events, request=request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 0)
        for history in ([add, new, seal], [add, seal, new], [seal]):
            self.assertEqual(response_client_calls(self.response, request=dict(input=history)), [self.call])
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(self.response, request=dict(input=[dict(role='user', content='q'), seal]))

    def test_bind_references_and_sealed_prefix_before_lookup(self):
        strict = dict(self.request['tools'][0], strict=True, parameters=dict(
            type='object', required=['path'], properties=dict(path=dict(type='string'))))
        add = dict(type='additional_tools', id='a', role='developer', tools=[strict])
        seal = dict(type='compaction', id='s', encrypted_content='sealed')
        for reference in [dict(id='a'), dict(id='a', type=None), dict(id='a', type='item_reference')]:
            req = dict(input=[reference, seal])
            history = dict(referenced_items=[deepcopy(add)])
            saved = deepcopy(req)

            def events():
                history['referenced_items'][0]['tools'][0]['parameters']['required'].clear()
                yield from self.events[:1]

            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                read_response_terminal(events(), request=req, tool_history=history,
                                       retrieve_stored=lambda _: self.response)
            self.assertEqual(req, saved)
        for sealed in (seal, dict(seal, type='reasoning', summary=[])):
            local = dict(sealed_prefix=dict(encrypted_content='sealed', items=[add]))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(self.response, request=dict(input=[sealed]), tool_history=local)
            self.call['arguments'] = '{"path":"docs/MODEL.md"}'
            self.assertEqual(response_client_calls(self.response, request=dict(input=[sealed]),
                                                   tool_history=local), [self.call])
            self.call['arguments'] = '{}'

    def test_local_history_must_bind_exactly_and_never_post(self):
        ref = dict(type='item_reference', id='a')
        item = dict(id='a', type='message', role='user', status='completed',
                    content=[dict(type='input_text', text='hello')])
        seal = dict(type='compaction', id='s', encrypted_content='sealed')
        saved = dict(encrypted_content='sealed', items=[item])
        for inputs, local in [
                ([ref], {}), ([ref], dict(referenced_items=[])), ([ref], dict(referenced_items=[ref])),
                ([ref], dict(referenced_items=[dict(item, id='b')])),
                ([ref, ref], dict(referenced_items=[item])), ([ref], dict(referenced_items=[item, item])),
                ([ref, item], dict(referenced_items=[item])), ([ref], dict(referenced_items=[item]*4097)),
                ([dict(ref, tools=[])], dict(referenced_items=[item])),
                ([seal], dict(sealed_prefix=dict(saved, encrypted_content='other'))),
                ([seal], dict(sealed_prefix=dict(saved, items=[ref]))),
                ([item, seal], dict(sealed_prefix=saved)), ([item], dict(sealed_prefix=saved)),
                ([seal], dict(sealed_prefix=dict(saved, items=[item]*4096)))]:
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'local tool history'):
                read_response_terminal(self.events, request=dict(input=inputs), cursor=cursor,
                                       tool_history=local, retrieve_stored=lambda _: self.fail('lookup'))
            self.assertIsNone(cursor.response_id)

    def test_tool_item_metadata_must_be_replayable(self):
        boundary = '项' * 85 + 'a'
        caller = SimpleNamespace(type='direct', caller_id=None, model_fields_set={'type'})
        valid = dict(self.call, id=boundary, caller=caller)
        fields = set(valid) - {'status'}
        projected = SimpleNamespace(**dict(valid, status=None), model_fields_set=fields)
        self.assertEqual(response_client_calls(dict(self.response, output=[projected])), [projected])
        for obj, field in ((caller, 'caller_id'), (projected, 'status')):
            obj.model_fields_set.add(field)
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(self.response, output=[projected]))
            obj.model_fields_set.remove(field)
        for patch in (dict(id=boundary + 'b'), dict(status=None),
                      dict(caller=dict(type='direct', caller_id=None)),
                      dict(caller=dict(type='direct', extra=True))):
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(self.response, output=[dict(self.call, **patch)]))

    def test_item_id_is_distinct_from_call_id_and_unique_across_output(self):
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='ok', annotations=[])])
        for order in (0, 1):
            output = [self.call]
            output.insert(order, dict(message, id=self.call['call_id']))
            self.assertEqual(response_client_calls(dict(self.response, output=output)), [self.call])
            output[order]['id'] = self.call['id']
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(self.response, output=output))

    def test_oversized_argument_id_does_not_trigger_lookup(self):
        for index in (2, 3):
            events = deepcopy(self.events[:index + 1])
            events[index]['item_id'] = '项' * 86
            seen = []
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, request=self.request,
                                       retrieve_stored=lambda rid: seen.append(rid) or self.response)
            self.assertEqual(seen, [])

    def test_client_call_payload_and_ids_round_trip_before_dispatch(self):
        for kind, payload, unexpected in (
                ('function_call', {'arguments': '{}'}, 'input'),
                ('custom_tool_call', {'input': '原文'}, 'arguments')):
            call = dict(type=kind, id='item', call_id='索' * 85 + 'a',
                        name='查询', namespace='文档', status='completed', **payload)
            item = lambda **patch: dict(self.response, output=[dict(call, **patch)])
            self.assertEqual(response_client_calls(item()), [call])
            for patch in ({unexpected: None}, {unexpected: 'other'}, {'call_id': '索' * 85 + 'ab'},
                          {'name': 'lookup<tool>'}, {'name': 'a' * 257}, {'namespace': 'doc\x7f'},
                          {'namespace': '\n'}, {'async': None}, {'async': False, 'async_': True}):
                with self.subTest(kind=kind, patch=patch), self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(item(**patch))

    def test_sdk_synthetic_optionals_and_python_async_alias(self):
        for flag in (None, False, True):
            fields = set(self.call)
            if flag is not None:
                fields.add('async_')
            projected = SimpleNamespace(**self.call, input=None, async_=flag, model_fields_set=fields)
            request = dict(tools=[dict(type='function', name='lookup', **{'async': bool(flag)})])
            response = dict(self.response, output=[projected])
            self.assertEqual(response_client_calls(response, request=request), [projected])
            if flag is not None:
                projected.model_extra = {'async_': not flag}
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(response, request=request)
                projected.model_extra = {}
            fields.add('input')
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(response, request=request)

    def test_mixed_call_is_rejected_in_each_event_and_lookup(self):
        for at in (1, 4, 5):
            events = deepcopy(self.events)
            item = events[at]['item'] if at != 5 else events[at]['response']['output'][0]
            item['input'] = 'conflicting'
            seen = []
            with self.subTest(at=at), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, request=self.request,
                                       retrieve_stored=lambda rid: seen.append(rid) or self.response)
            self.assertEqual(seen, [])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:-1], request=self.request, retrieve_stored=lambda rid:
                                   dict(self.response, output=[dict(self.call, input=None)]))

    def test_executable_arguments_are_unambiguous_even_without_request(self):
        for text in ('', '[{}]', 'null', '{"x":NaN}', '{"x":1e1000001}', '{"x":"\\ud800"}',
                     '{"x":{"t":1,"\\u0074":2}}', '{"x":' + '[' * 64 + ']' * 64 + '}',
                     '{"x":[' + '0,' * 65534 + '0]}', '{"x":1}{}'):
            self.call['arguments'] = text
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'arguments JSON'):
                read_response_resource(self.response)
            diagnostic = dict(self.response, status='incomplete')
            self.assertIs(read_response_resource(diagnostic, request=self.request), diagnostic)
        self.call['arguments'] = '{"__proto__":{},"constructor":true,"b":[null,1e1000000]}'
        self.assertIs(read_response_resource(self.response), self.response)
        custom = dict(type='custom_tool_call', id='t', call_id='c', name='text', input='raw text')
        result = dict(self.response, output=[custom])
        self.assertIs(read_response_resource(result), result)

    def test_nested_parameters_use_exact_values_and_local_references(self):
        leaf = dict(type='number', minimum=-2, exclusiveMaximum=3, multipleOf=0.25)
        schema = {'$defs': {'a/b': leaf}, 'type': 'object', 'required': ['rows', 'info'],
                  'additionalProperties': False, 'properties': {
                      'rows': dict(type='array', minItems=2, maxItems=2, items=dict(anyOf=[
                          {'$ref': '#/%24defs/a~1b'}, dict(type='string', minLength=1, maxLength=1)])),
                      'info': dict(enum=[dict(id=1, flags=[None, True])])}}
        self.request['tools'][0].update(parameters=schema, strict=True)
        valid = '{"rows":[-1.25,"🔎"],"info":{"flags":[null,true],"id":1.0}}'
        for number in ('-1.25', '-2', '0.250e+1', '-0', '2.75'):
            self.call['arguments'] = valid.replace('-1.25', number)
            self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        for text in [valid.replace('-1.25', s) for s in ('-2.25', '3', '0.25000000000000001', 'true')] + [
                valid.replace('🔎', 'ab'), valid.replace('-1.25,', ''), valid.replace('true', '1'),
                valid.replace('1.0', '1.00000000000000001'), valid.replace('rows', 'other'),
                valid[:-1] + ',"__proto__":{}}']:
            self.call['arguments'] = text
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                read_response_resource(self.response, request=self.request)

    def test_format_failure_does_not_release_call_or_advance_cursor(self):
        rule = dict(type='string', format='date')
        params = dict(type='object', properties=dict(at=rule), required=['at'])
        self.request['tools'][0].update(strict=True, parameters=params)
        raw = '{"at":"1900-02-29"}'
        self.call['arguments'] = self.events[2]['delta'] = self.events[3]['arguments'] = raw
        self.events[4]['item']['arguments'] = raw
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_terminal(self.events, request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(self.response, request=self.request)
        self.request['tools'][0]['strict'] = False
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.call])

    def test_advisory_direct_arguments_follow_active_constraints(self):
        fn = dict(self.request['tools'][0], strict=False, parameters=dict(
            type='object', properties=dict(path=dict(type='string')), required=['path']))
        self.request.update(input='read', tools=[fn])
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.call])
        for settings in (dict(tool_choice='required'), dict(parallel_tool_calls=False),
                         dict(tool_choice=dict(type='function', name='lookup')),
                         dict(text=dict(format=dict(type='json_object'))),
                         dict(tools=[fn, dict(type='custom', name='other')])):
            request = dict(self.request, **settings)
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                read_response_terminal(self.events, request=request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 0)
            self.assertFalse(cursor.terminal)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(self.response, request=request)
        self.call['arguments'] = '{"path":"docs/STATUS.md","extra":1}'
        self.assertEqual(response_client_calls(self.response, request=request), [self.call])

    def test_budget_cannot_relax_other_calls_in_the_same_step(self):
        fn = dict(self.request['tools'][0], strict=False, parameters=dict(required=['path']))
        client = dict(type='tool_search_call', id='s', execution='client', status='completed',
                      call_id='find', arguments={})
        server = dict(client, execution='server', call_id=None, arguments=dict(paths=['lookup']))
        result = dict(type='tool_search_output', id='r', execution='server', status='completed',
                      call_id=None, tools=[])
        first = dict(self.call, id='first', call_id='one', arguments='{"path":"docs"}')
        file = dict(type='file_search_call', id='fs', status='completed', queries=['q'], results=None)
        program = dict(type='program', id='p', call_id='run', code='text(42)', fingerprint='seal')
        end = dict(type='program_output', id='done', call_id='run', result='42', status='completed')
        for tool, output in (
                (dict(type='tool_search', execution='client'), [client, self.call]),
                (dict(type='tool_search', execution='server'), [server, self.call, result]),
                (dict(type='file_search', vector_store_ids=['vs_docs']), [first, file, self.call]),
                (dict(type='programmatic_tool_calling'), [program, self.call, end])):
            request = dict(input='read', tools=[fn, tool], max_tool_calls=1)
            resource = dict(self.response, output=output)
            cursor = ResponseStreamCursor(resource['id'], 5)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(resource, request=request)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                read_response_terminal([dict(type='response.completed', response=resource, sequence_number=6)],
                                       request=request, cursor=cursor)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (5, False))
        # Completed work really can remove the adapter for the next batch.
        resource = dict(self.response, output=[program, end, first, self.call])
        self.assertEqual(response_client_calls(resource, request=request), [first, self.call])

    def test_file_search_can_relax_only_after_observed_completion(self):
        fn = dict(self.request['tools'][0], strict=False, parameters=dict(required=['path']))
        request = dict(input='read', tools=[fn, dict(type='file_search', vector_store_ids=['vs_docs'])],
                       max_tool_calls=1)
        item = dict(type='file_search_call', id='fs', status='completed', queries=['q'], results=None)
        response = dict(self.response, output=[item, self.call])
        begin = dict(type='response.output_item.added', output_index=0,
                     item=dict(item, status='in_progress', queries=[]))
        end = dict(type='response.output_item.done', output_index=0, item=item)
        phases = [dict(type='response.file_search_call.' + phase, output_index=0, item_id='fs')
                  for phase in ('in_progress', 'searching', 'completed')]
        parts = [dict(e, output_index=1) for e in self.events[1:-1]]
        for overlap in (True, False):
            frames = [self.events[0], begin, phases[0], *phases[1:], end, *parts[2:],
                      dict(self.events[-1], response=response)]
            at = 3 if overlap else 6
            frames[at:at] = parts[:2]
            frames = [dict(e, sequence_number=i) for i, e in enumerate(frames)]
            if overlap:
                for events in (frames, frames[:5]):
                    cursor = ResponseStreamCursor()
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                        read_response_terminal(events, request=request, cursor=cursor,
                                               retrieve_stored=lambda _: response)
                    self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
                # Resume after the argument delta. The search closes first,
                # but the direct call's added event predates the suffix.
                for after in (4, 5, 6):
                    cursor = ResponseStreamCursor(response['id'], after)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                        read_response_terminal(frames[after+1:], request=request, cursor=cursor)
                    self.assertEqual((cursor.sequence_number, cursor.terminal), (after, False))
            else:
                self.assertIs(read_response_terminal(frames, request=request), response)
        self.assertEqual(response_client_calls(response, request=request), [self.call])

    def test_trusted_prefix_limits_calls_before_claim_or_stream_commit(self):
        tool = dict(self.request['tools'][0], defer_loading=True)
        for key in ('previous_response_id', 'conversation'):
            request = dict(input='read', tools=[tool, dict(type='tool_search')], **{key:'old'})
            response = dict(self.response, **{key:dict(id='old') if key == 'conversation' else 'old'})
            history = dict(inherited={key:'old', 'items':[]})
            options = dict(request=request, tool_history=history)
            # Without the snapshot the same call may have been activated earlier.
            self.assertEqual(response_client_calls(response, request=request), [self.call])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Tool call conflicts'):
                response_client_calls(response, **options)
            cursor = ResponseStreamCursor()
            frames = [*self.events[:-1], dict(self.events[-1], response=response)]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Tool call conflicts'):
                read_response_terminal(frames, cursor=cursor, **options)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
            raw = dict(type='custom_tool_call', name='raw', id='ct_a', call_id='raw_a',
                       status='completed', input='read')
            custom = dict(response, output=[raw])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Tool call conflicts'):
                response_client_calls(custom, **options)
            history['inherited']['items'].append(dict(type='additional_tools', role='developer',
                tools=[self.request['tools'][0], dict(type='custom', name='raw')]))
            self.assertEqual(response_client_calls(response, **options), [self.call])
            self.assertEqual(response_client_calls(custom, **options), [raw])

    def test_inherited_options_only_tighten_known_function_parameters(self):
        fn = dict(self.request['tools'][0], strict=False, parameters=dict(required=['path']))
        prompt = dict(id='pmpt_a', version='1')
        request = dict(prompt=prompt, input=[dict(type='additional_tools', role='developer', tools=[fn]),
                                             dict(role='user', content='read')])
        response = dict(self.response, prompt=prompt)
        self.assertEqual(response_client_calls(dict(response, tool_choice='auto'), request=request), [self.call])
        for options in (dict(tool_choice='required'), dict(parallel_tool_calls=False),
                        dict(text=dict(format=dict(type='json_object'))),
                        dict(tool_choice=dict(type='function', name='lookup'))):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(dict(response, **options), request=request)
        # No additional_tools in this request. The prompt's tools are opaque.
        self.assertEqual(response_client_calls(dict(response, parallel_tool_calls=False, tools=[fn]),
                                               request=dict(prompt=prompt, input='read')), [self.call])

    def test_implicit_object_keywords_and_wire_references(self):
        fn = dict(self.request['tools'][0], strict=False, parameters=dict(required=['path']))
        shared = dict(type='integer', enum=list(range(501)))
        shared_object = dict(type='object')
        union = dict(anyOf=(dict(type='string'),))
        definitions = {'X': union, '00': dict(type='string')}
        for strict, params in (
                (False, dict(properties=dict(left=shared, right=shared))),
                (False, {'$ref': '#/default', 'default': shared_object, '$defs': {'X': shared_object}}),
                *((False, dict(properties=dict(q=dict(union, **extra)))) for extra in
                  (dict(additionalProperties=True), dict(required=['x', 'x']), dict(required=[1]))),
                (True, dict(properties=dict(q=dict(union, additionalProperties=False, required=['x'])))),
                *((ok, {'properties': {'q': {'$ref': '#/$defs/' + path}}, '$defs': definitions})
                  for ok, path in ((True, 'X/anyOf/0'), (False, 'X/anyOf/00'), (True, '00')))):
            own = dict(self.request['tools'][0], parameters=dict(type='object', **params))
            for tools in ([own], [fn, dict(own, name='other')]):
                request = dict(input='read', tools=tools)
                if strict:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                        response_client_calls(self.response, request=request)
                else:
                    self.assertEqual(response_client_calls(self.response, request=request), [self.call])
        self.assertIsInstance(union['anyOf'], tuple)

    def test_generation_fallback_preserves_only_submitted_requirements(self):
        schema = dict(type='object', properties=dict(q=dict(type='array')))
        tool = dict(self.request['tools'][0], parameters=schema)
        request = dict(input='read', tools=[tool], tool_choice='required')
        self.assertEqual(response_client_calls(self.response, request=request), [self.call])
        self.assertNotIn('required', schema)
        schema['required'] = ['q']
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            response_client_calls(self.response, request=request)

    def test_advisory_peer_and_unknown_history(self):
        fn = dict(self.request['tools'][0], strict=False, parameters=dict(required=['path']))
        other = dict(type='function', name='other')
        for params in ({'$ref': '#'}, dict(type='object', properties=dict(q=dict(type='array'))),
                       dict(type='object', additionalProperties=True)):
            request = dict(tools=[fn, dict(other, parameters=params)], input='read')
            self.assertEqual(response_client_calls(self.response, request=request), [self.call])
        request = dict(tools=[fn, other], input='read', previous_response_id='resp_previous')
        self.response['previous_response_id'] = request['previous_response_id']
        # The missing turn may have replaced either declaration.
        self.assertEqual(response_client_calls(self.response, request=request), [self.call])
        history = dict(inherited=dict(previous_response_id='resp_previous', items=[]))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            response_client_calls(self.response, request=request, tool_history=history)

    def test_parameters_are_pinned_before_the_first_fragment(self):
        schema = dict(type='object', required=['path'], properties=dict(path=dict(const='safe')))
        self.request['tools'][0].update(parameters=schema, strict=True)
        cursor = ResponseStreamCursor()

        def stream():
            schema['required'].clear()
            yield from self.events

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_terminal(stream(), request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
            read_response_terminal(self.events[1:], request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        schema['required'].append('path')
        value = '{"path":"safe"}'
        self.events[2]['delta'] = self.events[3]['arguments'] = value
        self.events[4]['item']['arguments'] = self.call['arguments'] = value
        self.assertIs(read_response_terminal(self.events[1:], request=self.request, cursor=cursor),
                      self.response)
        self.assertEqual(cursor.sequence_number, 5)

    def test_implicit_parameters_and_nested_defaults_are_private(self):
        tool = self.request['tools'][0]
        self.call['arguments'] = '{"extra":42}'
        for omitted in ({}, dict(strict=None, parameters=None)):
            self.request['tools'] = [dict(tool, **omitted)]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(self.response, request=self.request)
        schema = dict(type='object', properties=dict(
            files=dict(type='array', items=dict(type='object', properties=dict(path=dict(type='string'))))))
        tool['parameters'] = schema
        self.request['tools'] = [tool]
        original = deepcopy(self.request)
        for args in ('{}', '{"files":[{}]}', '{"files":[{"path":"a","extra":42}]}'):
            self.call['arguments'] = args
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                response_client_calls(self.response, request=self.request)
        self.call['arguments'] = '{"files":[{"path":"a"}]}'
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.call])
        self.assertEqual(self.request, original)
        # An open child disables normalization of the entire schema.
        schema['properties']['files']['items']['additionalProperties'] = True
        self.call['arguments'] = '{}'
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.call])
        tool.update(strict=False, parameters=None)
        self.call['arguments'] = '{"extra":42}'
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.call])

    def test_implicit_fallback_keeps_original_fields(self):
        for child in ({}, {'$ref': '#/$defs/missing'}, dict(type='other'),
                      dict(type='string', format='unrecognized'), dict(type='string', unknown=1)):
            self.request['tools'][0]['parameters'] = dict(type='object', properties=dict(path=child))
            self.assertEqual(response_client_calls(self.response, request=self.request), [self.call])
        self.request['tools'][0]['parameters'] = dict(
            type='object', properties=dict(path=dict(type='string')), required=['path'], unknown=1)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            response_client_calls(self.response, request=self.request)

    def test_implicit_required_before_cursor_commit(self):
        self.request['tools'][0]['parameters'] = dict(type='object', properties=dict(path=dict(type='string')))
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_terminal(self.events, request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)

    def test_live_schema_replacement_and_recursion(self):
        schema = dict(type='object', properties={'n': dict(type=['integer', 'null']),
                                                 'child': {'$ref': '#'}}, required=['n'])
        tool = dict(self.request['tools'][0], parameters=schema)
        self.request['input'] = [dict(type='additional_tools', tools=[tool])]
        self.call['arguments'] = '{"n":null,"child":{"n":20e-1}}'
        # A direct recursive reference has no finite end under strict defaults.
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_resource(self.response, request=self.request)
        schema['properties']['child'] = {'anyOf': [{'$ref': '#'}, {'type': 'null'}]}
        self.call['arguments'] = '{"n":null,"child":{"n":20e-1,"child":null}}'
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.call['arguments'] = '{"n":null,"child":{"n":2.00000000000000001,"child":null}}'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)
        tool['parameters'] = {'$ref': '#'}
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)
        self.request['input'].append(dict(type='additional_tools', tools=[dict(tool, strict=False)]))
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)

    def test_tool_only_turn_with_structured_final_format(self):
        request = dict(self.request, text=dict(format=dict(type='json_object')))
        self.assertIs(read_response_terminal(self.events, request=request), self.response)
        self.assertIsNone(response_structured_text(self.response, request=request))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(self.response, output_text='{}'), request=request)

    def test_call_payload_must_match_before_committing_cursor(self):
        for index, change in [(2, dict(delta='[]')), (3, dict(name='other')),
                              (3, dict(output_index=1)), (2, dict(item_id='fc_b')),
                              (4, dict(item=dict(self.call, call_id='call_b')))]:
            events = self.events.copy()
            events[index] = dict(events[index], **change)
            cursor = ResponseStreamCursor()
            with self.assertRaises(ResponseStreamProtocolError) as error:
                read_response_terminal(events, request=self.request, cursor=cursor,
                                       retrieve_stored=lambda _: self.fail('unexpected retry'))
            self.assertEqual((error.exception.response_id, cursor.sequence_number), ('resp_a', 0))
            result = read_response_terminal(self.events[1:], request=self.request, cursor=cursor)
            self.assertIs(result, self.response)
            self.assertEqual(cursor.sequence_number, 5)

    def test_json_and_lookup_reject_duplicate_identity(self):
        self.response['output'].append(dict(self.call, id='fc_b'))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:2], request=self.request,
                                   retrieve_stored=lambda _: self.response)

    def test_conflicting_completion_never_commits_or_returns_a_call(self):
        for change in (dict(error={}), dict(incomplete_details=dict(reason='max_output_tokens')),
                       dict(object='conversation'), dict(object=None)):
            item = dict(self.response, **change)
            events = self.events[:-1] + [dict(self.events[-1], response=item)]
            cursor = ResponseStreamCursor()
            with self.assertRaises(ResponseStreamProtocolError) as raised:
                read_response_terminal(events, cursor=cursor, request=self.request)
            self.assertEqual((raised.exception.response_id, cursor.sequence_number), ('resp_a', 0))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(item)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events[:2], request=self.request, retrieve_stored=lambda _: item)
            self.assertIs(read_response_terminal(self.events[1:], cursor=cursor, request=self.request),
                          self.response)
        del self.response['object']
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'terminal response object'):
            read_response_terminal(self.events)

    def test_saved_suffix_obeys_the_posted_limit_even_when_request_changes(self):
        self.response['output'].append(dict(self.call, id='fc_b', call_id='call_b'))
        body = dict(parallel_tool_calls=False)
        request = dict(parallel_tool_calls=True, extra_body=body)
        cursor = ResponseStreamCursor('resp_a', 4)

        def suffix():
            body['parallel_tool_calls'] = True
            yield self.events[-1]

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Multiple direct'):
            read_response_terminal(suffix(), cursor=cursor, request=request)
        self.assertEqual(cursor.sequence_number, 4)
        self.assertIs(read_response_terminal(suffix(), cursor=cursor, request=request), self.response)
        self.assertEqual(cursor.sequence_number, 5)

    def test_named_choice_and_required_subset_have_different_limits(self):
        self.response['output'].append(dict(self.call, id='fc_b', call_id='call_b'))
        named = dict(self.request, tool_choice=self.request['tools'][0], parallel_tool_calls=True)
        subset = dict(self.request, tool_choice=dict(type='allowed_tools', mode='required',
                                                     tools=self.request['tools']))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Multiple direct'):
            read_response_resource(self.response, request=named)
        self.assertIs(read_response_resource(self.response, request=subset), self.response)
        self.response['output'] = []
        for request in (named, subset):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required direct'):
                read_response_resource(self.response, request=request)

    def test_required_preserves_refusals_prewarm_and_unsuccessful_results(self):
        request = dict(self.request, tool_choice='required')
        part = dict(type='refusal', refusal='Cannot complete this request.')
        message = dict(type='message', role='assistant', content=[part])
        response = dict(self.response, output=[dict(type='reasoning'), message])
        self.assertIs(read_response_resource(response, request=request), response)
        for change in (dict(role='user'), dict(status='incomplete'),
                       dict(content=[dict(part, refusal=' ')]),
                       dict(content=[part, dict(type='output_text', text='answer')])):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required direct'):
                read_response_resource(dict(response, output=[dict(message, **change)]), request=request)
        for status in ('incomplete', 'failed', 'cancelled'):
            diagnostic = dict(response, status=status, output=[])
            self.assertIs(read_response_resource(diagnostic, request=request), diagnostic)
        warm = dict(request, prompt_cache_options=dict(prewarm=True))
        empty = dict(response, output=[])
        self.assertIs(read_response_resource(empty, request=warm), empty)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'cache'):
            read_response_resource(self.response, request=warm)
        output = dict(self.response, prompt_cache_options=dict(mode='implicit', ttl='30m'),
                      prompt_cache_retention='in_memory',
                      usage=dict(input_tokens=1, output_tokens=0, total_tokens=1,
                                 input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                                 output_tokens_details=dict(reasoning_tokens=0)))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prewarm'):
            read_response_resource(output, request=warm)

    def test_program_children_neither_consume_nor_satisfy_direct_limit(self):
        child = dict(self.call, id='fc_child', call_id='child', caller=dict(type='program', caller_id='p'))
        program = dict(type='program', id='pr', call_id='p', code='run()', fingerprint='sealed')
        response = dict(self.response, output=[program, child, self.call])
        tools = [dict(type='programmatic_tool_calling'),
                 dict(self.request['tools'][0], allowed_callers=['programmatic', 'direct'])]
        request = dict(tools=tools, parallel_tool_calls=False, tool_choice='required')
        self.assertIs(read_response_resource(response, request=request), response)
        response['output'].pop()
        response['output'].pop(0)  # Continue the prior program without starting another one.
        request.update(previous_response_id='resp_old', tool_choice=self.request['tools'][0])
        response['previous_response_id'] = 'resp_old'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required direct'):
            read_response_resource(response, request=request)

    def test_tool_choice_is_snapshotted_before_advancing_the_stream(self):
        selector = dict(type='function', name='other')
        allowed = dict(type='allowed_tools', mode='auto', tools=[selector])
        self.request['tools'].append(selector.copy())
        self.request['extra_body'] = dict(tool_choice=allowed)
        cursor = ResponseStreamCursor()

        def stream():
            selector['name'] = 'lookup'
            yield from self.events

        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(stream(), request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
            read_response_terminal(self.events[1:], request=self.request, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        selector['name'] = 'other'
        self.events[1]['item']['name'] = self.events[4]['item']['name'] = self.call['name'] = 'other'
        self.assertIs(read_response_terminal(self.events[1:], request=self.request, cursor=cursor),
                      self.response)
        self.assertEqual(cursor.sequence_number, 5)

    def test_resume_binds_history_tools_and_approval_evidence(self):
        add = dict(type='additional_tools', id='a', tools=self.request['tools'])
        original = dict(input=[dict(type='item_reference', id='a')])
        history = dict(referenced_items=[add])
        decision = dict(type='mcp_approval_response', approval_request_id='auth', approve=False)
        proposal = dict(type='mcp_approval_request', id='auth', server_label='docs',
                        name='read', arguments='{}')
        for opts, changed in (
                (dict(request=dict(input=[add])), dict(request=dict(input=[]))),
                (dict(request=original, tool_history=history), dict(request=original)),
                (dict(request=dict(input=[decision])), dict(request=dict(input=[dict(decision, approve=True)]))),
                (dict(request=dict(input=[decision]), mcp_approval_requests=[proposal]),
                 dict(request=dict(input=[decision]), mcp_approval_requests=[dict(proposal, name='other')]))):
            cursor = ResponseStreamCursor()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal(self.events[:1], cursor=cursor, **opts)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
                read_response_terminal(self.events[1:], cursor=cursor, **changed)
            self.assertEqual(cursor.sequence_number, 0)

    def test_completed_calls_need_a_matching_declaration_and_direct_selector(self):
        for options in (dict(tool_choice='none'), dict(tools=[]),
                        dict(tools=[dict(type='custom', name='lookup')]),
                        dict(tool_choice=dict(type='function', name='other')),
                        dict(tools=[dict(type='function', name='lookup', allowed_callers=['programmatic'])])):
            with self.subTest(options=options), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request={**self.request, **options})
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.assertIs(read_response_resource(self.response), self.response)

    def test_dynamic_history_can_supply_tools_but_not_override_none(self):
        request = dict(previous_response_id='resp_old', tools=[])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'context'):
            read_response_resource(self.response, request=request)
        self.response['previous_response_id'] = 'resp_old'
        self.assertIs(read_response_resource(self.response, request=request), self.response)
        request['tool_choice'] = 'none'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[:2], request=request,
                                   retrieve_stored=lambda _: self.response)

    def test_incomplete_stream_closes_seen_items_but_get_can_bridge_the_gap(self):
        self.call.update(arguments='{', status='incomplete')
        self.response['status'] = 'incomplete'
        events = self.events[:2] + [dict(type='response.incomplete', response=self.response)]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request)
        events[-1]['sequence_number'] = 2
        cursor = ResponseStreamCursor()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request, cursor=cursor)
        self.assertEqual((cursor.sequence_number, cursor.terminal), (0, False))
        result = read_response_terminal(events[:2], request=self.request, retrieve_stored=lambda _: self.response)
        self.assertIs(result['output'][0], self.call)
        self.call['status'] = 'in_progress'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)


class ToolOutputTests(unittest.TestCase):
    def setUp(self):
        function = dict(type='function', name='read', output_schema=dict(type='integer'))
        custom = dict(type='custom', name='read', **{'async': True})
        self.request = dict(input='go', tools=[function, dict(type='namespace', name='docs', tools=[custom])])
        self.function = dict(type='function_call', id='f', call_id='one', name='read', arguments='{}')
        self.custom = dict(type='custom_tool_call', id='c', call_id='two', namespace='docs',
                           name='read', input='page', **{'async': True})
        self.reply = dict(id='r', object='response', status='completed', output=[self.function, self.custom])

    def build(self, results, **options):
        return response_tool_outputs(self.reply, results, request=self.request, response_id='r', **options)

    def test_function_parts_use_the_destination_contract(self):
        parts = [dict(type='input_image', image_url='https://example.org/p'),
                 dict(type='input_file', file_data='YQ==', filename=None, file_url=None),
                 dict(type='input_text', text='a', prompt_cache_breakpoint=None)]
        self.request['conversation'] = self.reply['conversation'] = dict(id='conv_x')
        history = dict(inherited=dict(conversation='conv_x', items=[]))
        options = dict(request=self.request, response_id='r', tool_history=history)
        results = dict(one=parts)
        expected = [dict(type='function_call_output', call_id='one', output=parts)]
        items = self.build(results, tool_history=history)
        self.assertEqual(items, expected)
        body = dict(conversation='conv_x', input=items)
        self.assertEqual(verified_response_tool_submission(self.reply, results, body, **options), body)
        with self.assertRaises(ResponseStreamProtocolError):
            verified_response_tool_submission(self.reply, results, dict(items=items),
                                              conversation_id='conv_x', **options)
        with self.assertRaises(ResponseStreamProtocolError):
            self.build(results, conversation_id='conv_x', tool_history=history)
        with self.assertRaises(ResponseStreamProtocolError):
            self.build(dict(one='1'), conversation_id='other', tool_history=history)
        self.assertEqual(self.build(dict(one='1'), conversation_id='conv_x', tool_history=history)[0]['output'], '1')
        for part in parts:
            with self.assertRaises(ResponseStreamProtocolError):
                self.build(dict(one='1', two=[part]), tool_history=history)
        del items[0]['output'][1]['file_url']
        with self.assertRaises(ResponseStreamProtocolError):
            verified_response_tool_submission(self.reply, results, body, **options)
        self.assertIn('file_url', parts[1])

    def test_tool_outputs_limit_only_a_direct_append_to_twenty(self):
        self.request['conversation'] = self.reply['conversation'] = dict(id='conv_x')
        history = dict(inherited=dict(conversation='conv_x', items=[]))
        self.reply['output'] = []
        results = {}
        for i in range(21):
            key = f'c{i}'
            self.reply['output'].append(dict(self.function, id=f'f{i}', call_id=key))
            results[key] = str(i)
            if i == 19:
                self.assertEqual(len(self.build(results, tool_history=history, conversation_id='conv_x')), 20)
        self.assertEqual(len(self.build(results, tool_history=history)), 21)
        with self.assertRaises(ResponseStreamProtocolError):
            self.build(results, tool_history=history, conversation_id='conv_x')

    def test_function_input_still_requires_one_source_and_valid_detail(self):
        image = dict(type='input_image', file_id='x')
        for bad in (dict(image, detail=None), dict(image, image_url='AQ=='), dict(image, file_id=None),
                    dict(type='input_file', filename=None, file_data=None), dict(image, filename=None),
                    dict(type='input_file', file_id='x', file_url=None, file_data='YQ==')):
            with self.assertRaises(ResponseStreamProtocolError):
                self.build(dict(one=[image, bad]))

    def test_confirmed_write_belongs_to_conversation_not_sibling_response(self):
        one, two = self.build(dict(one='1', two='page'))
        opts = dict(request=self.request, response_id='r')
        parent = dict(input=[two], previous_response_id='r')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'synchronous'):
            verified_response_tool_submission(self.reply, dict(two='page'), parent,
                                              confirmed_call_ids=['one'], **opts)
        body = dict(parent, input=[one])
        self.assertEqual(verified_response_tool_submission(
            self.reply, dict(one='1'), body, confirmed_call_ids=['two'], **opts), body)
        self.request['conversation'] = self.reply['conversation'] = dict(id='c')
        opts.update(tool_history=dict(inherited=dict(conversation='c', items=[])), confirmed_call_ids=['one'])
        body = dict(conversation='c', input=[two])
        self.assertEqual(verified_response_tool_submission(self.reply, dict(two='page'), body, **opts), body)
        append = dict(items=[two])
        self.assertEqual(verified_response_tool_submission(
            self.reply, dict(two='page'), append, conversation_id='c', **opts), append)

    def test_submission_binds_optional_fields_without_rewriting_feedback(self):
        results = dict(one=' 1 ', two='denied')
        one, two = self.build(results)
        options = dict(request=self.request, response_id='r')

        def check(fn, custom):
            body = dict(input=[custom, fn], previous_response_id='r')
            copy = verified_response_tool_submission(self.reply, results, body, **options)
            self.assertEqual(copy, body)
            return copy

        for status in (None, 'completed', 'in_progress', 'incomplete'):
            direct = dict(one, caller=dict(type='direct'), namespace=None,
                          name='read', id=None, status=status)
            checked = check(direct, dict(two, caller=None))
            checked['input'][1]['caller']['type'] = 'program'
            self.assertEqual(direct['caller'], dict(type='direct'))
        check(dict(one, caller=None, name=None), dict(two, caller=dict(type='direct')))
        for change in (dict(name='other'), dict(namespace='docs'), dict(status='failed'),
                       dict(status=False), dict(status=[]), dict(id='existing'), dict(extra=None),
                       dict(caller=dict(type='direct', caller_id=None)), dict(call_id=None),
                       dict(caller=dict(type='program', caller_id='p')), dict(output='1')):
            with self.subTest(change=change), self.assertRaises(ResponseStreamProtocolError):
                check(dict(one, **change), two)
        for change in (dict(status=None), dict(name='read'), dict(namespace='docs'),
                       dict(id=None), dict(caller={}), dict(output='granted')):
            with self.subTest(change=change), self.assertRaises(ResponseStreamProtocolError):
                check(one, dict(two, **change))

    def test_implicit_targets_consume_the_pending_calls_in_order(self):
        self.reply['output'] = [self.function, dict(self.function, call_id='two', id='g')]
        values = dict(one='1', two='1')
        one, two = self.build(values)
        partial = dict(type='function_call_output', output='1')
        targets = dict(call_ids=['one', 'two'])

        def check(items, saved=targets):
            return verified_response_tool_submission(self.reply, values,
                dict(previous_response_id='r', input=items), request=self.request,
                response_id='r', submission_targets=saved)

        for last in (partial, dict(partial, call_id=None, namespace='', name='read')):
            self.assertEqual(check([one, last])['input'], [one, last])
            with self.assertRaises(ResponseStreamProtocolError):
                check([partial, two])  # Two candidates at the first step.
        for saved in (None, {}, dict(call_ids=['two', 'one']), dict(call_ids=['one', 'one']),
                      dict(targets, extra=True), dict(targets, stored_items=[])):
            with self.assertRaises(ResponseStreamProtocolError):
                check([one, partial], saved)
        for bad in (dict(partial, namespace='docs'), dict(partial, name='other'),
                    dict(partial, caller=dict(type='program', caller_id='wrong')),
                    dict(partial, output='2'), dict(partial, type='custom_tool_call_output')):
            with self.assertRaises(ResponseStreamProtocolError):
                check([one, bad])
        self.request['previous_response_id'] = self.reply['previous_response_id'] = 'r0'
        with self.assertRaises(ResponseStreamProtocolError):
            check([one, partial])
        del self.request['previous_response_id'], self.request['input']
        for fields in ({}, dict(instructions=None), dict(input=None, instructions=None)):
            with self.subTest(fields=fields), self.assertRaises(ResponseStreamProtocolError):
                self.request.update(fields)
                check([one, partial])

    def test_implicit_targets_distinguish_history_from_returned_items(self):
        self.request['conversation'] = self.reply['conversation'] = dict(id='conv')
        old = dict(self.function, call_id='old', id='fc2', namespace='other')
        prior = [old]
        history = dict(inherited=dict(conversation='conv', items=prior))
        partial = dict(type='function_call_output', output='1')
        actual = dict(partial, call_id='one', status='completed', id='saved')
        targets = dict(call_ids=['one'], resolved_items=[actual])

        def check(row, saved=targets, append=True):
            body = dict(items=[row]) if append else dict(input=[row], conversation='conv')
            return verified_response_tool_submission(self.reply, dict(one='1'), body, request=self.request,
                response_id='r', conversation_id='conv' if append else None, tool_history=history,
                submission_targets=saved)

        with self.assertRaises(ResponseStreamProtocolError):
            check(partial)  # A reply cannot disambiguate the original choice.
        del self.request['input']
        self.request['instructions'] = self.reply['instructions'] = 'go'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unproven pending'):
            check(partial)
        scoped = dict(partial, namespace='')
        self.assertEqual(check(scoped, dict(targets, resolved_items=[dict(actual, namespace='')]))['items'], [scoped])
        prior.append(dict(partial, call_id='old'))
        self.assertEqual(check(partial)['items'], [partial])
        self.assertEqual(check(partial, append=False)['input'], [partial])
        for bad in (None, [], [dict(actual, call_id='old')], [dict(actual, output='2')],
                    [dict(actual, id='f')], [dict(actual, id='fc2')],
                    [dict(actual, id=None)], [dict(actual, extra=True)]):
            with self.assertRaises(ResponseStreamProtocolError):
                check(partial, dict(targets, resolved_items=bad))
        with self.assertRaises(ResponseStreamProtocolError):
            check(partial, dict(call_ids=['one']))
        prior[1]['call_id'] = 'another'
        with self.assertRaises(ResponseStreamProtocolError):
            check(partial)

    def test_implicit_targets_restore_only_trusted_item_ids(self):
        values = dict(one='1', two='text')
        one, two = self.build(values)
        saved = [dict(two, id='c2', status='completed'), dict(one, id='f2', status='completed')]
        targets = dict(call_ids=['two', 'one'], stored_items=saved)
        refs = [dict(id='c2', type='item_reference'), dict(id='f2')]

        def check(rows, proof=targets):
            return verified_response_tool_submission(self.reply, values,
                dict(input=rows, previous_response_id='r'), request=self.request, response_id='r',
                submission_targets=proof)

        self.assertEqual(check(refs)['input'], refs)
        inline = [refs[0], dict(one, id='f2', call_id=None)]
        self.assertEqual(check(inline)['input'], inline)
        self.assertEqual(saved[1]['call_id'], 'one')
        with self.assertRaises(ResponseStreamProtocolError):
            check([refs[0], dict(id='f')], dict(targets, stored_items=[saved[0], dict(saved[1], id='f')]))
        # A result item ID is distinct from the call ID namespace.
        same_name = [refs[0], dict(id='one')]
        self.assertEqual(check(same_name, dict(targets, stored_items=[saved[0], dict(saved[1], id='one')]))['input'],
                         same_name)
        for rows, proof in ((refs, dict(call_ids=['two', 'one'])), (refs[::-1], targets),
                            (refs, dict(targets, stored_items=[saved[0], dict(saved[1], output='2')])),
                            (refs, dict(targets, resolved_items=[saved[0], dict(saved[1], status='incomplete')])),
                            ([refs[0], dict(inline[1], output='2')], targets)):
            with self.assertRaises(ResponseStreamProtocolError):
                check(rows, proof)

    def test_partial_append_keeps_unsubmitted_synchronous_calls_pending(self):
        self.request['conversation'] = self.reply['conversation'] = dict(id='conv')
        self.reply['output'] = [self.function, dict(self.function, id='f2', call_id='two')]
        history = dict(inherited=dict(conversation='conv', items=[]))
        opts = dict(request=self.request, response_id='r', tool_history=history)
        append = dict(opts, conversation_id='conv')
        values = dict(one='1')
        item = dict(type='function_call_output', call_id='one', output='1')
        body = dict(items=[item])
        args = self.reply, values
        for flag in (False, None, 1, 'yes'):
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(*args, **append, partial_append=flag)
            with self.assertRaises(ResponseStreamProtocolError):
                verified_response_tool_submission(*args, body, **append, partial_append=flag)
        partial = dict(append, partial_append=True)
        self.assertEqual(response_tool_outputs(*args, **partial), [item])
        self.assertEqual(verified_response_tool_submission(*args, body, **partial), body)
        with self.assertRaises(ResponseStreamProtocolError):
            response_tool_outputs(self.reply, dict(one='false'), **partial)
        targets = dict(call_ids=['one'], resolved_items=[dict(item, id='saved', status='completed')])
        implicit = dict(items=[dict(type=item['type'], output='1')])
        with self.assertRaises(ResponseStreamProtocolError):
            verified_response_tool_submission(*args, implicit, **partial, submission_targets=targets)
        for extra in ({}, dict(partial_append=True)):
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(*args, **opts, **extra)
            for target in (dict(previous_response_id='r'), dict(conversation='conv')):
                with self.assertRaises(ResponseStreamProtocolError):
                    verified_response_tool_submission(*args, dict(input=[item], **target), **opts, **extra)
        # Even a complete turn must not use the append-only flag.
        with self.assertRaises(ResponseStreamProtocolError):
            response_tool_outputs(self.reply, dict(one='1', two='2'), **opts, partial_append=True)
        two = dict(item, call_id='two', output='2')
        self.assertEqual(response_tool_outputs(self.reply, dict(two='2'), **opts, confirmed_call_ids=['one']), [two])
        for local in ('partial_append', 'partialAppend', 'confirmed_appends', 'confirmedAppends',
                      'confirmed_call_ids', 'confirmedCallIds'):
            follow = dict(input=[item, two], conversation='conv', **{local: True})
            with self.assertRaises(ResponseStreamProtocolError):
                verified_response_tool_submission(self.reply, dict(one='1', two='2'), follow, **opts)

    def test_confirmed_async_results_change_only_a_mutable_conversation(self):
        self.request['tools'] = [dict(type='function', name='read', **{'async': True})]
        self.reply['output'] = [dict(self.function, id='i'+key, call_id=key, **{'async': True})
                                for key in ('one', 'two')]
        row = dict(type='function_call_output', output='2')
        targets = dict(call_ids=['two'])
        parent = dict(previous_response_id='r', input=[row])
        args = self.reply, dict(two='2')
        options = dict(request=self.request, response_id='r')
        for confirmed in ([], ['one']):
            with self.assertRaises(ResponseStreamProtocolError):
                verified_response_tool_submission(*args, parent, **options,
                    confirmed_call_ids=confirmed, submission_targets=targets)
        self.request['conversation'] = self.reply['conversation'] = dict(id='conv')
        targets['resolved_items'] = [dict(row, id='result', status='completed', call_id='two')]
        options.update(tool_history=dict(inherited=dict(conversation='conv', items=[])),
                       conversation_id='conv', submission_targets=targets)
        append = dict(items=[row])
        with self.assertRaises(ResponseStreamProtocolError):
            verified_response_tool_submission(*args, append, **options)
        self.assertEqual(verified_response_tool_submission(
            *args, append, **options, confirmed_call_ids=['one']), append)

    def test_implicit_targets_check_the_destination_page(self):
        self.request['conversation'] = self.reply['conversation'] = dict(id='conv')
        opts = dict(tool_history=dict(inherited=dict(conversation='conv', items=[])),
                    request=self.request, response_id='r')
        parts = [dict(type='input_image', image_url='https://example.org/one')]
        values = dict(one=parts, two='page')
        rows = [dict(type='function_call_output', output=parts),
                dict(type='custom_tool_call_output', call_id='two', output='page')]
        resolved = [dict(rows[0], id='a', call_id='one', status='completed'),
                    dict(rows[1], id='b', status='completed')]
        body = dict(input=rows, conversation='conv')

        def check():
            return verified_response_tool_submission(self.reply, values, body, **opts,
                submission_targets=dict(call_ids=['one', 'two'], resolved_items=resolved))

        self.assertEqual(check(), body)
        del resolved[1]['status']
        with self.assertRaises(ResponseStreamProtocolError):
            check()
        body.clear()
        body.update(items=rows)
        opts['conversation_id'] = 'conv'
        with self.assertRaises(ResponseStreamProtocolError):
            check()  # An append image needs detail.
        parts[0]['detail'] = 'auto'
        self.assertEqual(check(), body)
        resolved[1]['status'] = 'completed'
        with self.assertRaises(ResponseStreamProtocolError):
            check()

    def test_receipt_identity_keeps_original_submission_order(self):
        results = dict(one=' 1 ', two='book')
        one, two = self.build(results)
        def check(body, **options):
            return verified_response_tool_submission(self.reply, results, body, request=self.request,
                                                     response_id='r', **options)
        body = dict(input=[two, one], previous_response_id='r', stream=True, metadata=dict(turn='next'))
        copy = check(body)
        self.assertEqual(copy, body)
        copy['input'][0]['output'] = 'other'
        self.assertEqual(two['output'], 'book')
        for bad in [
            dict(body, previous_response_id='another'), dict(body, conversation='c'),
            dict(body, store=False), dict(body, input=[one,one]), dict(body, input=[one]),
            dict(body, input=[two,dict(one,output='1')]), dict(body, input=[two,dict(one,type=two['type'])]),
            dict(body, input=[one,dict(two,caller=dict(type='program', caller_id='p'))]),
            dict(body, input=[two,dict(one,call_id=[])]),dict(body,q4t_replay_only=True)
        ]:
            with self.subTest(bad=bad), self.assertRaises(ResponseStreamProtocolError):
                check(bad)
        append = dict(items=[two, one])
        with self.assertRaises(ResponseStreamProtocolError):
            check(append, conversation_id='c')
        self.request['conversation'] = self.reply['conversation'] = dict(id='c')
        history = dict(inherited=dict(conversation='c', items=[]))
        self.assertEqual(check(append, conversation_id='c', tool_history=history),append)
        for bad in [dict(append, extra_body={}), dict(items=[one]), body]:
            with self.assertRaises(ResponseStreamProtocolError):
                check(bad, conversation_id='c', tool_history=history)
        with self.assertRaises(ResponseStreamProtocolError):
            check(append, conversation_id='other', tool_history=history)
        follow = dict(input=[two, one], conversation='c')
        self.assertEqual(check(follow, tool_history=history), follow)
        exact = dict(follow, conversation=dict(id='c'))
        self.assertEqual(check(exact, tool_history=history), exact)
        extra = dict(id='c', previous_response_id='resp_other')
        with self.assertRaises(ResponseStreamProtocolError):
            check(dict(follow, conversation=extra), tool_history=history)
        self.request['conversation'] = extra
        with self.assertRaises(ResponseStreamProtocolError):
            check(append, conversation_id='c', tool_history=history)
        with self.assertRaises(ResponseStreamProtocolError):
            check(body, tool_history=history)

    def test_inherited_replacement_is_bound_to_the_original_history(self):
        self.reply['output'] = [self.function]
        change = dict(type='additional_tools', role='developer', tools=[
            dict(type='function', name='read', output_schema=dict(type='boolean'))])
        for key in ('conversation', 'previous_response_id'):
            self.request[key] = 'old'
            self.reply[key] = dict(id='old') if key == 'conversation' else 'old'
            prefix = dict(inherited={key:'old', 'items':[change]})
            self.assertEqual(self.build(dict(one='true'), tool_history=prefix)[0]['output'], 'true')
            del self.request['input']
            self.request['instructions'] = self.reply['instructions'] = 'Read'
            self.assertEqual(self.build(dict(one='true'), tool_history=prefix)[0]['output'], 'true')
            self.assertNotIn('input', self.request)
            self.request['input'] = None
            with self.assertRaises(ResponseStreamProtocolError):
                self.build(dict(one='true'), tool_history=prefix)
            self.request['input'] = 'go'
            for history in (None, prefix, dict(inherited={key:'other', 'items':[]})):
                with self.assertRaises(ResponseStreamProtocolError):
                    self.build(dict(one='1'), tool_history=history)
            prefix['inherited']['items'].clear()
            self.assertEqual(self.build(dict(one='1'), tool_history=prefix)[0]['output'], '1')
            self.request['input'] = [change]
            self.assertEqual(self.build(dict(one='true'))[0]['output'], 'true')
            self.request['input'] = 'go'
            del self.request[key], self.reply[key]

    def test_order_exact_values_and_later_async_result(self):
        one = dict(type='function_call_output', call_id='one', output=' 1.0 ')
        two = dict(type='custom_tool_call_output', call_id='two', output='page')
        self.assertEqual(self.build(dict(two='page', one=' 1.0 ')), [one, two])
        self.assertEqual(self.build(dict(one=' 1.0 ')), [one])
        self.assertEqual(self.build(dict(two='page'), confirmed_call_ids=['one']), [two])
        for results in ({}, dict(two='page'), dict(one='1', f='x'), dict(one=True),
                        dict(one='1.00000000000000001'), dict(one='false'), dict(one='{}{}')):
            with self.subTest(results=results), self.assertRaises(ResponseStreamProtocolError):
                self.build(results)
        for confirmed in (['one'], ['two', 'two'], ['x']):
            with self.assertRaises(ResponseStreamProtocolError):
                self.build(dict(one='1'), confirmed_call_ids=confirmed)

    def test_parts_and_target_checked_before_return(self):
        parts = [dict(type='input_image', detail='auto', file_id='file_1'),
                 dict(type='input_file', file_id='file_2'), dict(type='input_text', text='✓')]
        result = self.build(dict(one=parts))
        parts[0]['image_url'] = 'https://example.org/second'
        self.assertNotIn('image_url', result[0]['output'][0])
        for value in (parts, [dict(type='input_video_frames')], [dict(type='input_file')], '\ud800'):
            with self.assertRaises(ResponseStreamProtocolError):
                self.build(dict(one=value))
        for changes in (dict(id='other'), dict(status='incomplete'), dict(output=[])):
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(dict(self.reply, **changes), dict(one='1'),
                                      request=self.request, response_id='r')
        self.request = dict(input='go', previous_response_id='prior')
        self.reply['previous_response_id'] = 'prior'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original tool declaration'):
            self.build(dict(one='1'))


class ProgramTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.program = dict(type='program', id='p1', call_id='parent', code='text(42)', fingerprint='seal')
        self.result = dict(type='program_output', id='p2', call_id='parent', result='42', status='completed')
        self.child = dict(type='function_call', id='fc', call_id='c', arguments='{}', name='read',
                          caller=dict(type='program', caller_id='parent'))
        self.request = dict(input='go', tools=[dict(type='programmatic_tool_calling')])
        self.response = dict(object='response', id='r', status='completed', output=[self.program, self.result])

    def test_assemble_only_open_children_with_the_original_program(self):
        self.request['tools'].append(dict(type='function', name='read', allowed_callers=['programmatic'],
                                          output_schema=dict(type='boolean')))
        def build(value):
            return response_tool_outputs(self.response, dict(c=value), request=self.request, response_id='r')
        self.response['output'] = [self.program, self.child]
        self.assertEqual(build('true'), [dict(type='function_call_output', call_id='c',
                                               caller=self.child['caller'], output='true')])
        self.request['tools'].append(dict(type='mcp', server_label='read', server_url='https://example.org',
                                          allowed_callers=['programmatic']))
        self.assertEqual(build('true')[0]['caller'], self.child['caller'])
        with self.assertRaises(ResponseStreamProtocolError):
            build('1')
        self.response['output'].append(self.result)
        with self.assertRaises(ResponseStreamProtocolError):
            build('true')
        self.request['input'] = [self.program]
        self.response['output'] = [self.child]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program'):
            build('true')

    def dispatch_case(self):
        tool = dict(type='function', name='read', allowed_callers=['programmatic'],
                    output_schema=dict(type='boolean'), parameters=dict(
                        type='object', properties={}, required=[], additionalProperties=False))
        source = dict(self.request, tools=self.request['tools'] + [tool], parallel_tool_calls=False)
        original = dict(self.response, id='first', tools=deepcopy(source['tools']),
                        output=deepcopy([self.program, self.child]))
        dispatch = dict(request=source, response_id='first', response=original)
        receipt = dict(type='function_call_output', call_id='c', output='true', caller=self.child['caller'])
        override = dict(tool, parameters=dict(type='object'), strict=False, output_schema=dict(type='integer'))
        request = dict(input=[receipt], previous_response_id='first', tools=[override])
        history = dict(inherited=dict(previous_response_id='first', items=deepcopy(original['output'])),
                       program_dispatches=[dispatch])
        reply = dict(self.response, previous_response_id='first', output=[dict(self.child, id='next', call_id='n')])
        return reply, dict(request=request, response_id='r', tool_history=history)

    def test_original_program_bound_across_response_and_conversation_writes(self):
        for target in ('previous_response_id', 'conversation'):
            reply, options = self.dispatch_case()
            history, request = options['tool_history'], options['request']
            if target == 'conversation':
                for row in (reply, history['inherited'], request):
                    row.pop('previous_response_id')
                    row['conversation'] = 'conv_1'
                reply['conversation'] = dict(id='conv_1')
            before = deepcopy((reply, options))
            self.assertEqual(response_client_calls(reply, **options), reply['output'])
            results = dict(n='false')
            output = response_tool_outputs(reply, results, **options)
            self.assertEqual(output, [dict(type='function_call_output', call_id='n',
                                           caller=self.child['caller'], output='false')])
            body = dict(input=output, **{target:'r' if target == 'previous_response_id' else 'conv_1'})
            self.assertEqual(verified_response_tool_submission(reply, results, body, **options), body)
            if target == 'conversation':
                batch = dict(items=output)
                self.assertEqual(verified_response_tool_submission(
                    reply, results, batch, conversation_id='conv_1', **options), batch)
            for bad in (dict(n='1'), dict(c='false'), dict(n='true', c='false')):
                with self.assertRaises(ResponseStreamProtocolError):
                    response_tool_outputs(reply, bad, **options)
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(reply, results, confirmed_call_ids=['n'], **options)
            for key in ('program_dispatches', 'programDispatches', 'tool_history', 'toolHistory',
                        'submission_targets', 'submissionTargets', 'call_ids', 'stored_items', 'resolved_items'):
                with self.assertRaises(ResponseStreamProtocolError):
                    verified_response_tool_submission(reply, results, dict(body, **{key:history}), **options)
            self.assertEqual((reply, options), before)
            del history['program_dispatches']
            self.assertEqual(response_client_calls(reply, **options), reply['output'])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program'):
                response_tool_outputs(reply, results, **options)

    def test_reject_mismatched_program_original_and_altered_history(self):
        for change in ('empty', 'duplicate', 'nested', 'echo', 'request', 'source-id', 'response-id', 'status',
                       'snapshot', 'code', 'old-id', 'old-arg', 'old-result', 'unknown', 'ended', 'same-id',
                       'opaque', 'absent', 'not-inherited', 'untrusted', 'oversized', 'stale', 'no-child-grant'):
            with self.subTest(change=change):
                reply, options = self.dispatch_case()
                history = options['tool_history']
                proofs = history['program_dispatches']
                proof = proofs[0]
                origin = proof['response']
                program, child = history['inherited']['items']
                if change == 'empty': proofs.clear()
                if change == 'duplicate': proofs.append(deepcopy(proof))
                if change == 'nested': proof['tool_history'] = dict(program_dispatches=[])
                if change == 'echo': origin['tools'][1]['output_schema'] = dict(type='integer')
                if change == 'request': proof['request']['tools'][1].pop('output_schema')
                if change == 'source-id': proof['response_id'] = 'wrong'
                if change == 'response-id': origin['id'] = 'wrong'
                if change == 'status': origin['status'] = 'failed'
                if change == 'snapshot': program['fingerprint'] = 'other'
                if change == 'code': program['code'] = 'other'
                if change == 'old-id': child['id'] = 'changed'
                if change == 'old-arg': child['arguments'] = '{ }'
                if change == 'old-result': options['request']['input'][0]['output'] = '1'
                if change == 'unknown':
                    history['inherited']['items'].append(dict(program, id='q', call_id='q'))
                    reply['output'][0]['caller'] = dict(type='program', caller_id='q')
                if change == 'ended':
                    options['request']['input'].append(self.result)
                    reply['output'] = []
                if change == 'same-id': origin['id'] = proof['response_id'] = 'r'
                if change == 'opaque': proof['request']['previous_response_id'] = 'hidden'
                if change == 'absent': del history['inherited']
                if change == 'not-inherited':
                    options['request']['input'] = history['inherited']['items'] + options['request']['input']
                    history['inherited']['items'] = []
                if change == 'untrusted': del proof['request']
                if change == 'oversized': proofs.extend([proof]*64)
                if change == 'stale': origin.pop('tools')
                if change == 'no-child-grant':
                    for row in (origin, proof['request']):
                        row['tools'][1]['allowed_callers'] = ['direct']
                with self.assertRaises(ResponseStreamProtocolError) as caught:
                    read_response_resource(reply, **options)
                self.assertEqual(caught.exception.response_id, 'r')

    def test_followup_requires_original_kind_caller_and_arguments_even_on_recovery(self):
        reply, options = self.dispatch_case()
        child = reply['output'][0]
        custom = dict(child, type='custom_tool_call', input='{}')
        del custom['arguments']
        for status in ('completed', 'incomplete', 'failed', 'cancelled'):
            for changed in (dict(child, arguments='{"extra":1}'), dict(child, name='other'),
                            dict(child, namespace='other'), dict(child, **{'async':True}), custom):
                bad = dict(reply, output=[changed], status=status)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(bad, **options)
                cursor = ResponseStreamCursor('r', 0)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal([], cursor=cursor, retrieve_stored=lambda _: bad, **options)
                self.assertFalse(cursor.terminal)
                self.assertEqual(cursor.sequence_number, 0)

    def test_cursor_pins_original_dispatch_without_storing_local_records(self):
        reply, options = self.dispatch_case()
        cursor = ResponseStreamCursor('r')
        frames = [dict(type='response.'+name, sequence_number=i, response=dict(reply, status='in_progress', output=[]))
                  for i, name in enumerate(('created', 'in_progress'))]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal(frames, cursor=cursor, **options)
        self.assertEqual(cursor.sequence_number, 1)
        auth = dict(key=b'k'*32, scope='app')
        token = cursor.checkpoint(**auth)
        self.assertNotIn('seal', token)
        cursor = ResponseStreamCursor.from_checkpoint(token, response_id='r', **auth)
        proof = options['tool_history']['program_dispatches'][0]
        proof['request']['input'] = 'different'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed on resume'):
            read_response_terminal([], cursor=cursor, retrieve_stored=lambda _: reply, **options)
        self.assertEqual(cursor.sequence_number, 1)
        proof['request']['input'] = 'go'
        self.assertIs(read_response_terminal([], cursor=cursor, retrieve_stored=lambda _: reply, **options), reply)

    def test_ended_sibling_in_one_original_does_not_revoke_open_program(self):
        reply, options = self.dispatch_case()
        history = options['tool_history']
        proof = history['program_dispatches'][0]
        for row in (proof['request'], proof['response']):
            row['parallel_tool_calls'] = True
            row['tools'][1]['async'] = True
        reply['output'][0]['async'] = True
        other = dict(self.program, id='p3', call_id='other', fingerprint='second')
        caller = dict(type='program', caller_id='other')
        child = dict(self.child, id='first-child', call_id='other-read', caller=caller)
        proof['response']['output'][:0] = [other, child]
        for row in proof['response']['output']:
            if row['type'] == 'function_call':
                row['async'] = True
        result = dict(type='function_call_output', call_id='other-read', output='true', caller=caller)
        end = dict(self.result, id='p4', call_id='other')
        items = history['inherited']['items'] = deepcopy(proof['response']['output']) + [result, end]
        values = dict(n='true')
        self.assertEqual(response_tool_outputs(reply, values, **options)[0]['caller'], self.child['caller'])
        for patch in (dict(caller=caller), dict(arguments='{"changed":true}')):
            bad = dict(reply, output=[dict(reply['output'][0], **patch)])
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(bad, values, **options)
        for row, key, wrong in ((items[0], 'fingerprint', 'wrong'), (items[1], 'arguments', '{ }'),
                                (result, 'output', '5')):
            old, row[key] = row[key], wrong
            with self.assertRaises(ResponseStreamProtocolError):
                response_tool_outputs(reply, values, **options)
            row[key] = old
        items.extend([options['request']['input'].pop(), self.result])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program dispatch'):
            read_response_resource(dict(reply, output=[]), **options)

    def test_program_original_keeps_local_page_decimals_out_of_the_wire(self):
        reply, options = self.dispatch_case()
        proof = options['tool_history']['program_dispatches'][0]
        proof['request']['previous_response_id'] = proof['response']['previous_response_id'] = 'earlier'
        minimum = Decimal('0.25000000000000001')
        fn = dict(proof['request']['tools'][1], output_schema=dict(type='number', minimum=minimum))
        items = [dict(type='additional_tools', id='added', role='developer', tools=[fn])]
        proof['tool_history'] = dict(inherited=dict(previous_response_id='earlier', items=items))
        options['request']['input'][0]['output'] = str(minimum)
        values = dict(n=str(minimum))
        self.assertEqual(response_tool_outputs(reply, values, **options)[0]['output'], str(minimum))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Tool result differs'):
            response_tool_outputs(reply, dict(n='0.25'), **options)
        for record in (proof['request'], proof['response']):
            record['local'] = minimum
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program dispatch'):
                response_tool_outputs(reply, values, **options)
            del record['local']
        fn['output_schema']['minimum'] = Decimal('NaN')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program dispatch'):
            response_tool_outputs(reply, values, **options)

    def test_original_includes_programs_that_finished_in_the_dispatch(self):
        reply, options = self.dispatch_case()
        history = options['tool_history']
        proof = history['program_dispatches'][0]
        for row in (proof['request'], proof['response']):
            row['parallel_tool_calls'] = True
        start = dict(self.program, id='pa', call_id='other', fingerprint='second')
        end = dict(self.result, id='pb', call_id='other')
        proof['response']['output'][:0] = [start, end]
        history['inherited']['items'] = deepcopy(proof['response']['output'])
        values = dict(n='true')
        self.assertEqual(response_tool_outputs(reply, values, **options)[0]['output'], 'true')
        for prefix in ([], [start], [dict(start, fingerprint='changed'), end],
                       [start, dict(end, result='other')], [start, dict(end, status='incomplete')]):
            history['inherited']['items'] = prefix + proof['response']['output'][2:]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program dispatch'):
                response_tool_outputs(reply, values, **options)

    async def test_replay_rejects_invalid_explicit_id_before_sdk_access(self):
        from unittest.mock import Mock
        receipt = dict(responses=dict(creation_receipt=ReceiptLookupTests.receipt))
        for beta in (False, True):
            for stream in (False, True):
                for bad in ('', 'resp_', 'resp_bad/id', 'resp_id\n', 'resp_' + 'a' * 124, False, 0, []):
                    options = dict(key='k', capabilities=receipt, response_id=bad, beta=beta)
                    client, body = Mock(), dict(input='go', stream=stream)
                    with self.subTest(beta=beta, stream=stream, bad=bad):
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'stored response ID') as err:
                            recover_stored_response(client, body, **options)
                        self.assertIsNone(err.exception.response_id)
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'stored response ID') as err:
                            await recover_stored_response_async(client, body, **options)
                        self.assertIsNone(err.exception.response_id)
                        self.assertFalse(client.mock_calls)

    async def test_check_lookup_target_before_get_or_key_replay(self):
        from unittest.mock import Mock
        receipt = dict(responses=dict(creation_receipt=ReceiptLookupTests.receipt))
        for beta in (False, True):
            for mode in ('get', 'known', 'unknown'):
                for change in ('previous', 'origin', 'proof', 'result', 'approval'):
                    if mode == 'unknown' and change in ('previous', 'origin'):
                        continue  # These comparisons require an ID from the reply.
                    _, options = self.dispatch_case()
                    request, history = options['request'], options['tool_history']
                    request.update(store=True)
                    proof, = history['program_dispatches']
                    proof['response_id'] = proof['response']['id'] = 'resp_original'
                    rid = 'resp_current' if mode != 'unknown' else None
                    if change == 'previous':
                        request['previous_response_id'] = history['inherited']['previous_response_id'] = rid
                    if change == 'origin':
                        rid = 'resp_original'
                    if change == 'proof':
                        proof['response_id'] = 'other'
                    if change == 'result':
                        request['input'][0]['output'] = '1'
                    if change == 'approval':
                        options.pop('tool_history')
                        options['mcp_approval_requests'] = [dict(type='mcp_approval_request', id='a',
                            server_label='docs', name='read', arguments='{}')]
                    options.update(response_id=rid, beta=beta)
                    sync, run = retrieve_stored_response, retrieve_stored_response_async
                    if mode != 'get':
                        options.update(key='original', capabilities=receipt)
                        sync, run = recover_stored_response, recover_stored_response_async
                    frozen, client = deepcopy(options), Mock()
                    with self.subTest(beta=beta, mode=mode, change=change):
                        with self.assertRaises(ResponseStreamProtocolError) as err:
                            sync(client, **options)
                        self.assertEqual(err.exception.response_id, rid)
                        with self.assertRaises(ResponseStreamProtocolError) as err:
                            await run(client, **options)
                        self.assertEqual(err.exception.response_id, rid)
                        self.assertFalse(client.mock_calls)
                        self.assertEqual(options, frozen)

    async def test_cancel_resolves_supplied_history_before_any_sdk_access(self):
        from unittest.mock import Mock
        for beta in (False, True):
            for edit in ('parent', 'result', 'proof', 'reference', 'approval', 'schema', 'mode'):
                _, options = self.dispatch_case()
                options.update(response_id='resp_current', beta=beta)
                request, history = options['request'], options['tool_history']
                request.update(background=True, store=True)
                if edit == 'parent':
                    history['inherited']['previous_response_id'] = 'other'
                if edit == 'result':
                    request['input'][0]['output'] = '1'
                if edit == 'proof':
                    history['program_dispatches'][0]['response_id'] = 'wrong'
                if edit == 'reference':
                    request['input'] = [dict(type='item_reference', id='missing')]
                if edit == 'schema':
                    request['text'] = dict(format=dict(type='json_schema', name='example',
                                                       schema={'$ref': '#/$defs/missing'}))
                if edit == 'mode':
                    request['moderation'] = dict(policy=dict(output=dict(mode='wrong')))
                if edit == 'approval':
                    del options['tool_history']
                    options['mcp_approval_requests'] = [dict(type='mcp_approval_request', id='a',
                        server_label='docs', name='read', arguments='{}')]
                frozen, client = deepcopy(options), Mock()
                with self.subTest(beta=beta, edit=edit):
                    with self.assertRaises(ResponseStreamProtocolError) as caught:
                        cancel_background_response(client, **options)
                    self.assertEqual(caught.exception.response_id, 'resp_current')
                    with self.assertRaises(ResponseStreamProtocolError) as caught:
                        await cancel_background_response_async(client, **options)
                    self.assertEqual(caught.exception.response_id, 'resp_current')
                    self.assertFalse(client.mock_calls)
                    self.assertEqual(options, frozen)

    async def test_cancel_uses_one_frozen_copy_and_still_checks_the_reply(self):
        from unittest.mock import AsyncMock, Mock
        for async_call in (False, True):
            for bad in (False, True):
                reply, options = self.dispatch_case()
                options.update(response_id='resp_current')
                options['request'].update(background=True, store=True)
                reply.update(id='resp_current', background=True, store=True, metadata={})
                if bad:
                    reply['output'][0]['arguments'] = '{"extra":true}'
                def send(response_id):
                    options['tool_history']['program_dispatches'].clear()
                    return reply
                client = Mock()
                api = client.with_options.return_value.responses
                api.cancel = (AsyncMock if async_call else Mock)(side_effect=send)
                async def run():
                    if async_call:
                        return await cancel_background_response_async(client, **options)
                    return cancel_background_response(client, **options)
                if bad:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'Function arguments'):
                        await run()
                else:
                    self.assertIs(await run(), reply)
                api.cancel.assert_called_once_with('resp_current')
                api.retrieve.assert_not_called()

    def test_distinct_program_slots_travel_together_with_direct_and_custom_results(self):
        reply, options = self.dispatch_case()
        history = options['tool_history']
        proof = history['program_dispatches'][0]
        tool = dict(type='custom', name='read', allowed_callers=['programmatic'])
        another = dict(self.program, id='p3', call_id='second', fingerprint='other')
        child = dict(type='custom_tool_call', id='custom', call_id='custom', name='read', input='path',
                     caller=dict(type='program', caller_id='second'))
        other = dict(request=dict(input='go', tools=[self.request['tools'][0], tool], previous_response_id='older'),
                     response=dict(self.response, id='more', previous_response_id='older',
                                   tools=[self.request['tools'][0], tool], output=[another, child]),
                     response_id='more', tool_history=dict(inherited=dict(previous_response_id='older', items=[])))
        history['program_dispatches'].append(other)
        history['inherited']['items'].extend([another, child])
        options['request']['input'].append(dict(type='custom_tool_call_output', call_id='custom',
                                                caller=child['caller'], output='ok'))
        options['request']['tools'][0]['allowed_callers'] = ['direct']
        direct = dict(self.child, id='direct', call_id='direct', caller=None)
        reply['output'].extend([dict(child, id='again', call_id='again'), direct])
        values = dict(n='false', again='ok', direct='5')
        rows = response_tool_outputs(reply, values, **options)
        self.assertEqual([r['call_id'] for r in rows], ['n', 'again', 'direct'])
        self.assertEqual(rows[1]['type'], 'custom_tool_call_output')
        self.assertNotIn('caller', rows[2])
        with self.assertRaises(ResponseStreamProtocolError):
            response_tool_outputs(reply, dict(values, direct='true'), **options)
        history['program_dispatches'] = [proof]
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, **options)

    def test_duplicate_slots_do_not_authorize_a_program_continuation(self):
        reply, options = self.dispatch_case()
        proof = options['tool_history']['program_dispatches'][0]
        for row in (proof['request'], proof['response']):
            row['tools'].append(deepcopy(row['tools'][-1]))
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, **options)

    def test_deferred_slot_cannot_replace_an_initial_program_schema(self):
        for family in ('function', 'custom'):
            reply, options = self.dispatch_case()
            proof = options['tool_history']['program_dispatches'][0]
            for row in (proof['request'], proof['response']):
                extra = dict(type=family, name='read', defer_loading=True, allowed_callers=['programmatic'])
                if family == 'function':
                    extra.update(parameters=dict(type='object'), output_schema=dict(type='integer'))
                row['tools'].append(extra)
            options['request']['input'][0]['output'] = '1' if family == 'function' else 'true'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program response'):
                response_tool_outputs(reply, dict(n='1' if family == 'function' else 'true'), **options)
            for row in (proof['request'], proof['response']):
                row['tools'][-1] = dict(type='namespace', name='other', tools=[row['tools'][-1]])
            options['request']['input'][0]['output'] = 'true'
            self.assertEqual(response_tool_outputs(reply, dict(n='false'), **options)[0]['output'], 'false')

    def test_http_previous_id_requires_a_stored_tool_parent(self):
        reply, options = self.dispatch_case()
        values = dict(n='true')
        items = response_tool_outputs(reply, values, **options)
        body = dict(previous_response_id=reply['id'], input=items)
        for row in (reply, options['request']):
            row['store'] = False
            with self.assertRaises(ResponseStreamProtocolError):
                verified_response_tool_submission(reply, values, body, **options)
            row.pop('store')
        self.assertEqual(verified_response_tool_submission(reply, values, body, **options), body)

    def test_explicit_program_history_without_a_stored_parent(self):
        reply, options = self.dispatch_case()
        request, history = options['request'], options['tool_history']
        for row in (request, reply):
            del row['previous_response_id']
            row['store'] = False
        proof = history['program_dispatches'][0]
        proof['request']['store'] = proof['response']['store'] = False
        request['input'] = history.pop('inherited')['items'] + request['input']
        self.assertEqual(response_client_calls(reply, **options), reply['output'])
        self.assertEqual(response_tool_outputs(reply, dict(n='false'), **options)[0]['caller'], self.child['caller'])
        with self.assertRaises(ResponseStreamProtocolError):
            response_tool_outputs(reply, dict(n='1'), **options)
        request['input'][0]['code'] = 'different'
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(reply, **options)

    def test_program_file_frames_and_escaped_text(self):
        import json
        prefix = 'q4t_program_content_v1\n'
        png = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAA'
               'CQd1PeAAAADElEQVR4nGPYoiECAAKEAPFkHeRLAAAAAElFTkSuQmCC')
        video = dict(type='input_video_frames', video_frames=[png, png], video_timestamps=[0, 86400])
        text = dict(type='input_text', text=prefix + '{}')
        image = dict(type='input_image', image_url=png, detail='original')
        for parts in ([text, video, image], [text] * 256):
            self.result['result'] = prefix + json.dumps(parts)
            self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        for times in ([False, 1], [1, 1], [-1, 0], [0], [1, 86401], [1, '2']):
            self.result['result'] = prefix + json.dumps([dict(video, video_timestamps=times)])
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request=self.request)
        self.result['result'] = prefix + json.dumps([video]).replace('86400', '1e-999')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)

    def test_bad_program_media_stops_dispatch_and_allows_corrected_replay(self):
        self.request['tools'].append(dict(type='function', name='read'))
        direct = dict(self.child, caller=None)
        self.response['output'].append(direct)
        self.result['result'] = 'q4t_program_content_v1\n[{"type":"input_file","file_id":"f"}]'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'program media'):
            response_client_calls(self.response, request=self.request)
        self.response['output'].pop()
        cursor = ResponseStreamCursor('r', 4)
        terminal = dict(type='response.completed', sequence_number=5, response=self.response)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([terminal], cursor=cursor, request=self.request)
        self.assertEqual(cursor.sequence_number, 4)
        self.result['result'] = 'literal q4t_program_content_v1\n{}'
        self.assertIs(read_response_terminal([terminal], cursor=cursor, request=self.request), self.response)
        self.assertEqual(cursor.sequence_number, 5)

    def test_program_contract_differs_from_direct_and_prior_declarations(self):
        tool = dict(type='function', name='read', allowed_callers=['programmatic', 'direct'],
                    strict=False, parameters=dict(required=['path']))
        self.request['tools'].append(tool)
        self.response['output'] = [self.program, self.child]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_resource(self.response, request=self.request)
        direct = dict(self.child, caller=None)
        self.response['output'] = [direct]
        # The program adapter is strict and activates direct argument checks.
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_resource(self.response, request=self.request)
        self.assertIs(read_response_resource(self.response, request=dict(self.request, tools=[tool])), self.response)
        self.response['output'] = [self.program, self.result, direct]
        exhausted = dict(self.request, max_tool_calls=1, tool_choice='required')
        self.assertIs(read_response_resource(self.response, request=exhausted), self.response)
        for override in (dict(max_tool_calls=2), dict(parallel_tool_calls=False)):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
                read_response_resource(self.response, request=dict(exhausted, **override))
        self.response['output'] = [direct]
        tool.update(strict=True)
        del tool['parameters']
        direct['arguments'] = '{"unexpected":1}'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_resource(self.response, request=self.request)
        self.request['input'] = [self.program]
        self.child['arguments'] = '{"old":1}'
        self.response['output'] = [self.child]
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.child['arguments'] = '[]'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'arguments JSON'):
            read_response_resource(self.response, request=self.request)

    def test_cancelled_program_rejects_changed_snapshot(self):
        saved = dict(self.response, status='cancelled')
        for phase in ('added', 'done'):
            frame = dict(type='response.output_item.' + phase, sequence_number=1, output_index=0,
                         item=self.program.copy())
            cursor = ResponseStreamCursor('r', 0)
            opts = dict(cursor=cursor, request=self.request, retrieve_stored=lambda _: saved)
            self.assertIs(read_response_terminal([frame], **opts), saved)
            frame['item']['fingerprint'] = 'changed'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([frame], **opts)
            self.assertEqual(cursor.sequence_number, 0)

    def test_program_snapshots_hold_cursor_and_retry(self):
        cursor = ResponseStreamCursor('r', 0)
        first = dict(type='response.output_item.added', sequence_number=1, output_index=0,
                     item=self.program.copy())
        def prefix():
            yield first
            first['item']['fingerprint'] = 'changed'
            self.program['fingerprint'] = 'changed'
        failed = lambda: read_response_terminal(prefix(), cursor=cursor, request=self.request,
                                                retrieve_stored=lambda _: self.response)
        with self.assertRaises(ResponseStreamProtocolError) as caught:
            failed()
        self.assertNotIn('changed', str(caught.exception))
        self.assertEqual(cursor.sequence_number, 0)
        events = [first, dict(first, type='response.output_item.done', sequence_number=2)]
        for index, phase in enumerate(('added', 'done')):
            events.append(dict(type='response.output_item.' + phase, sequence_number=3+index,
                               output_index=1, item=self.result))
        events.append(dict(type='response.completed', sequence_number=5, response=self.response))
        self.assertIs(read_response_terminal(events, cursor=cursor, request=self.request), self.response)
        self.assertEqual(cursor.sequence_number, 5)

    def test_program_feedback_keeps_global_namespace_and_completed_status(self):
        self.request['tools'].append(dict(type='function', name='read', allowed_callers=['programmatic']))
        parent = dict(self.response, output=[self.program, self.child])
        options = dict(request=self.request, response_id='r')
        history = dict(inherited=dict(previous_response_id='r', items=parent['output']))
        after = dict(self.response, id='resp_after', previous_response_id='r', output=[self.result])
        item = dict(type='function_call_output', call_id='c', name='read', namespace='',
                    caller=self.child['caller'], output='42')

        def check(value):
            body = dict(input=[value], previous_response_id='r')
            saved = verified_response_tool_submission(parent, dict(c='42'), body, **options)
            self.assertEqual(saved, body)
            return saved

        for valid in (item, dict(item, status=None), dict(item, status='completed')):
            body = check(valid)
            self.assertIs(read_response_resource(after, request=body, tool_history=history), after)
        for invalid in (dict(item, namespace='other'), dict(item, status='in_progress'),
                        dict(item, status='incomplete')):
            with self.assertRaises(ResponseStreamProtocolError):
                check(invalid)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(after, request=dict(input=[invalid], previous_response_id='r'),
                                       tool_history=history)
        self.request['conversation'] = parent['conversation'] = dict(id='conv_x')
        for status in ('in_progress', 'incomplete'):
            append = dict(items=[dict(item, status=status)])
            self.assertEqual(verified_response_tool_submission(
                parent, dict(c='42'), append, conversation_id='conv_x',
                tool_history=dict(inherited=dict(conversation='conv_x', items=[])), **options), append)

    def test_visible_history_allows_only_live_program_children(self):
        request = dict(input=[self.program], tools=[], tool_choice='none')
        response = dict(self.response, output=[self.child])
        self.assertIs(read_response_resource(response, request=request), response)
        for items in ([self.result, self.child], [self.program], [dict(self.child, caller=None)]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(response, output=items), request=request)
        request['previous_response_id'] = 'prior'
        response['previous_response_id'] = 'prior'
        request['input'].append(self.result)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(response, request=request)

    def test_inherited_program_identity_is_known_even_when_the_request_does_not_redeclare_it(self):
        tool = dict(type='function', name='read', allowed_callers=['programmatic'])
        for key in ('previous_response_id', 'conversation'):
            request = dict(self.request, **{key:'prior'}, tools=self.request['tools']+[tool])
            suffix = {key:'prior' if key=='previous_response_id' else dict(id='prior')}
            history = dict(inherited={key:'prior', 'items':[]})
            opts = dict(request=request, tool_history=history)
            for state in ('completed', 'failed', 'incomplete', 'cancelled'):
                def read(items, output):
                    history['inherited']['items'] = items
                    reply = dict(self.response, status=state, output=output, **suffix)
                    self.assertIs(read_response_resource(reply, **opts), reply)
                for item in (self.result, self.child):
                    resource = dict(self.response, status=state, output=[item], **suffix)
                    self.assertIs(read_response_resource(resource, request=request), resource)
                    read([self.program], [item])
                    read([], [self.program,item])
                    ended = dict(self.result, id='another')
                    for prefix, output in (([],[item]), ([self.program,ended],[item]),
                                           ([],[item,self.program]), ([self.program],[ended,item])):
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'program'):
                            read(prefix, output)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'before child'):
                    read([self.program], [self.child,self.result])
                read([self.program], [self.child,dict(self.result,status='incomplete')])
                history['inherited']['items'] = []
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected new program'):
                    read_response_resource(dict(self.response,status=state,**suffix),
                                           request=dict(request,tools=[]),tool_history=history)
            history['inherited']['items'] = [self.program]
            reply = dict(self.response,output=[self.child],**suffix)
            self.assertEqual(response_client_calls(reply,request=dict(request, tools=[],tool_choice='none'),
                                                   tool_history=history), [self.child])

    def test_inherited_program_pairs_prior_client_dispatch_and_result(self):
        parent = dict(self.program, id='other', call_id='other')
        history = dict(inherited=dict(previous_response_id='prior',items=[self.program,self.child,parent]))
        returned = dict(type='function_call_output', call_id='c', caller=self.child['caller'], output='42')
        resource = dict(self.response, previous_response_id='prior', output=[self.result])
        def read(inputs):
            request = dict(previous_response_id='prior',input=inputs)
            self.assertIs(read_response_resource(resource,request=request,tool_history=history), resource)
        read([returned])
        for inputs in ([], [returned,returned], [dict(returned, call_id='missing')],
                       [dict(returned, caller=None)], [dict(returned, type='custom_tool_call_output')],
                       [dict(returned,caller=dict(type='program',caller_id='other'))]):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'child'):
                read(inputs)
        history['inherited']['items'] = [self.program,self.child,self.result]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before child'):
            read([returned])
        history['inherited']['items'] = [self.child,self.program]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'program'):
            read([returned])

    def test_implicit_program_result_needs_one_open_child_at_the_submitted_position(self):
        items = [self.program, self.child]
        history = dict(inherited=dict(previous_response_id='prior', items=items))
        reply = dict(self.response, previous_response_id='prior', output=[self.result])
        out = dict(type='function_call_output', caller=self.child['caller'], output='42')
        def read(*rows):
            request = dict(previous_response_id='prior', input=list(rows))
            self.assertIs(read_response_resource(reply, request=request, tool_history=history), reply)
        read(out)
        read(dict(out, call_id=None, name='read', namespace=''))
        self.assertNotIn('call_id', out)
        direct = dict(self.child, id='direct', caller=dict(type='direct'))
        for kind in ('function_call', 'custom_tool_call'):
            other = dict(direct, type=kind)
            if kind == 'custom_tool_call':
                other['input'] = other.pop('arguments')
            items.insert(0, other)
            with self.subTest(kind=kind), self.assertRaises(ResponseStreamProtocolError):
                read(out)
            items.pop(0)
        items.insert(0, dict(direct, call_id='distinct'))
        read(out)
        items.pop(0)
        for change in (dict(id='stored'), dict(call_id=''), dict(name='other'), dict(namespace='else'),
                       dict(caller=dict(type='program', caller_id='another'))):
            with self.assertRaises(ResponseStreamProtocolError):
                read(dict(out, **change))
        items.append(dict(self.child, id='f2', call_id='next'))
        explicit = dict(out, call_id='next')
        with self.assertRaises(ResponseStreamProtocolError):
            read(out, explicit)
        read(explicit, out)
        items[-1] = out
        with self.assertRaises(ResponseStreamProtocolError):
            read()
        items[-1] = self.result
        with self.assertRaises(ResponseStreamProtocolError):
            read(out)

    def test_inherited_unknown_program_does_not_commit_a_cursor(self):
        req = dict(previous_response_id='prior',input='go')
        history = dict(inherited=dict(previous_response_id='prior',items=[self.program]))
        for status in ('completed','failed','incomplete'):
            cursor = ResponseStreamCursor('r', 2)
            bad = dict(self.result, call_id='other')
            for mode in ('get','event'):
                reply = dict(self.response,previous_response_id='prior',status=status,output=[bad])
                terminal = dict(type='response.'+status, sequence_number=3, response=reply)
                events = [] if mode=='get' else [terminal]
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'program'):
                    read_response_terminal(events, request=req, cursor=cursor, tool_history=history,
                                           retrieve_stored=lambda _: reply)
                self.assertEqual(cursor.sequence_number, 2)
                self.assertFalse(cursor.terminal)
            reply['output'] = [self.result]
            self.assertIs(read_response_terminal([terminal],request=req,cursor=cursor,tool_history=history), reply)
            self.assertTrue(cursor.terminal)

    def test_ended_program_is_not_a_dispatch_source(self):
        owner = dict(self.program, id='other', call_id='other')
        live = dict(self.child, id='live', call_id='live', caller=dict(type='program', caller_id='other'))
        direct = dict(self.child, id='direct', call_id='direct', caller=None)
        request = dict(previous_response_id='prior', input='go', tools=[
            dict(type='function', name='read', allowed_callers=['direct','programmatic'])])
        history = dict(inherited=dict(previous_response_id='prior', items=[self.program,owner]))
        reply = dict(self.response, previous_response_id='prior',
                     output=[self.child,live,dict(self.result,status='incomplete'),direct])
        self.assertEqual(response_client_calls(reply,request=request,tool_history=history), [live,direct])
        self.assertEqual(len(reply['output']), 4)

    def test_program_settlement_requires_original_identity_status_and_output(self):
        call = self.child
        caller = call['caller']
        result = dict(type='function_call_output', id='paid', call_id='c', caller=caller, output='42', status='completed')
        prior = dict(previous_response_id='prior',items=[self.program,call])
        def read(output, inputs):
            reply = dict(self.response,previous_response_id='prior',output=output)
            opts = dict(request=dict(self.request,previous_response_id='prior',input=inputs),
                        tool_history=dict(inherited=prior))
            self.assertIs(read_response_resource(reply,**opts),reply)
        for change in (dict(status='incomplete'),dict(name='other'),dict(namespace='other'),
                       dict(output=None),dict(output=[None])):
            with self.assertRaisesRegex(ResponseStreamProtocolError,'child result'):
                read([self.result],[dict(result,**change)])
        with self.assertRaisesRegex(ResponseStreamProtocolError,'child result'):
            read([self.result],[{k:v for k,v in result.items() if k!='output'}])
        with self.assertRaisesRegex(ResponseStreamProtocolError,'Duplicate program'):
            read([dict(self.program,id='new',call_id='c')],[result])
        projected = {k:v for k,v in result.items() if k!='call_id'}
        read([projected,self.result],[result])
        prior['items'] = []
        with self.assertRaisesRegex(ResponseStreamProtocolError,'historical tool result'):
            read([projected],'go')
        prior['items'] = [self.program,dict(call,call_id='parent')]
        with self.assertRaisesRegex(ResponseStreamProtocolError,'reuses program ID'):
            read([self.result],'go')

    def test_local_shell_is_a_program_child_until_its_client_result(self):
        command = dict(type='shell_call', id='sh', call_id='local', status='completed',
                       caller=self.child['caller'], action=dict(commands=['pwd']), environment=dict(type='local'))
        receipt = dict(type='shell_call_output',call_id='local',caller=command['caller'],status='completed',
                       output=[dict(stdout='/',stderr='',outcome=dict(type='exit',exit_code=0))])
        req = dict(self.request,tools=self.request['tools']+[
            dict(type='shell',environment=dict(type='local'),allowed_callers=['programmatic'])])
        for history,items in (([],[self.program,command,self.result]),([self.program,command],[self.result]),
                              ([self.program,command,self.result],[])):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before child'):
                read_response_resource(dict(self.response,output=items),request=dict(req,input=history))
        reply = dict(self.response,output=[self.result])
        req['input'] = [self.program,command,receipt]
        self.assertIs(read_response_resource(reply,request=req),reply)

    def test_local_shell_program_receipts_use_the_input_contract(self):
        command = dict(type='shell_call', id='sh', call_id='local', status='completed',
                       caller=self.child['caller'], action=dict(commands=['pwd']), environment=dict(type='local'))
        result = dict(type='shell_call_output', call_id='local', caller=command['caller'])
        reply = dict(self.response, output=[self.result])
        row = dict(stdout='x' * 65537, stderr='', outcome=dict(type='exit', exit_code=-1))

        def read(output, **fields):
            request = dict(self.request, input=[self.program, command, dict(result, output=output, **fields)])
            return read_response_resource(reply, request=request)

        for fields in ({}, dict(status='completed'), dict(status='incomplete')):
            for output in ([], [row], [dict(row, outcome=dict(type='exit', exit_code=512))],
                           [dict(row, outcome=dict(type='exit', exit_code=1.25))]):
                self.assertIs(read(output, **fields), reply)
            for output in (None, [dict(row, more=True)], [dict(row, created_by='x')],
                           [dict(row, outcome=dict(type='exit', exit_code='1'))]):
                with self.assertRaises(ResponseStreamProtocolError):
                    read(output, **fields)

    def test_paged_local_program_shell_result_preserves_decimal_fields(self):
        from tools.serve_responses.write_client import read_response_input_page
        command = dict(type='shell_call', id='sh', call_id='local', status='completed',
                       caller=self.child['caller'], action=dict(commands=['pwd']), environment=dict(type='local'))
        value = dict(type='shell_call_output', id='row', call_id='local', caller=command['caller'],
                     status='completed', max_output_length=5.5,
                     output=[dict(stdout='', stderr='', outcome=dict(type='exit', exit_code=1.25))])
        page = dict(object='list', data=[value], first_id='row', last_id='row', has_more=False)
        wire = SimpleNamespace(status_code=200, headers={'content-type':'application/json'},
                               content=json.dumps(page).encode())
        client = SimpleNamespace(with_options=lambda **_: SimpleNamespace(
            request=lambda: None, get=lambda *args, **kw: SimpleNamespace(http_response=wire)))
        row, = read_response_input_page(client, 'resp_a')['data']
        code = row['output'][0]['outcome']
        self.assertIsInstance(code['exit_code'], Decimal)
        self.assertIsInstance(row['max_output_length'], Decimal)
        inherited = dict(previous_response_id='prior', items=[self.program, command, row])
        reply = dict(self.response, previous_response_id='prior', output=[self.result])
        options = dict(request=dict(self.request, previous_response_id='prior'), tool_history=dict(inherited=inherited))
        self.assertIs(read_response_resource(reply, **options), reply)
        self.assertIsInstance(code['exit_code'], Decimal)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(self.response, output=[self.result]),
                                   request=dict(self.request, input=inherited['items']))
        for bad in (False, Decimal('Infinity'), Decimal('NaN'), Decimal('1E309')):
            code['exit_code'] = bad
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(reply, **options)

    def test_interrupted_program_ids_remain_reserved(self):
        owner = dict(self.program, id='other', call_id='other')
        caller = dict(type='program', caller_id='other')
        moved = dict(self.child, id='moved', caller=caller)
        patch = dict(type='apply_patch_call', id='patch', call_id='c', caller=caller, status='completed',
                     operation=dict(type='delete_file', path='a'))
        custom = dict(type='custom_tool_call', name='read', id='custom', call_id='c', input='a', caller=caller)
        options = dict(request=dict(self.request, previous_response_id='prior'),
                       tool_history=dict(inherited=dict(previous_response_id='prior', items=[self.program, self.child, owner])))
        for status in ('failed', 'incomplete', 'cancelled'):
            def reply(*items):
                return dict(self.response, previous_response_id='prior', status=status, output=list(items))
            fresh = dict(moved, call_id='new')
            good = reply(fresh)
            self.assertIs(read_response_resource(good, **options), good)
            for item in (moved, patch, custom):
                for output in ([item], [dict(item, call_id='other')], [fresh, dict(item, call_id='new', id='dup')]):
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(reply(*output), **options)
                cursor = ResponseStreamCursor('r', 0)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal([], cursor=cursor, retrieve_stored=lambda _: reply(item), **options)
                self.assertFalse(cursor.terminal)
                self.assertEqual(cursor.sequence_number, 0)

    def test_new_program_only_mcp_needs_a_possible_parent(self):
        server = dict(type='mcp', server_label='docs', allowed_callers=['programmatic'], require_approval='never')
        request = dict(input='go', previous_response_id='prior', max_tool_calls=2, tools=[server])
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        call = dict(type='mcp_call', id='mcp_p_'+'a'*56, status='completed', server_label='docs',
                    name='read', arguments='{}', output='record')
        history = dict(inherited=dict(previous_response_id='prior', items=[self.program]))
        for status in ('completed', 'failed', 'incomplete', 'cancelled'):
            reply = dict(self.response, previous_response_id='prior', status=status, output=[listing, call])
            self.assertIs(read_response_resource(reply, request=request), reply)
            self.assertIs(read_response_resource(reply, request=request, tool_history=history), reply)
            for items in ([], [self.program, self.result]):
                stale = dict(inherited=dict(previous_response_id='prior', items=items))
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP selector'):
                    read_response_resource(reply, request=request, tool_history=stale)

    def test_ended_program_child_does_not_replace_a_structured_answer(self):
        request = dict(self.request, input=[self.program], text=dict(format=dict(type='json_object')))
        reply = dict(self.response, output=[self.child, dict(self.result, status='incomplete')])
        answer = dict(type='message', id='msg', role='assistant', status='completed',
                      content=[dict(type='output_text', text='{}', annotations=[])])
        complete = dict(reply, output=reply['output'] + [answer])
        self.assertEqual(response_structured_text(complete, request=request), '{}')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing or ambiguous structured'):
            response_structured_text(reply, request=request)
        live = dict(reply, output=[self.child])
        self.assertIsNone(response_structured_text(live, request=request))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with client action'):
            response_structured_text(dict(live, output=[self.child, answer]), request=request)

    def test_inherited_program_authority_and_patch_snapshots(self):
        history = dict(inherited=dict(previous_response_id='prior',items=[]))
        options = dict(request=dict(self.request,previous_response_id='prior'),tool_history=history)
        patch = dict(type='apply_patch_call', id='patch', call_id='patch', caller=self.child['caller'],
                     operation=dict(type='delete_file',path='a'),status='completed')
        code = dict(type='code_interpreter_call', id='ci_p_'+'a'*56, code='pass',
                    status='completed',container_id='box',outputs=None)
        for status in ('completed','failed','incomplete','cancelled'):
            def reply(items):
                return dict(self.response,previous_response_id='prior',status=status,output=items)
            history['inherited']['items'] = []
            with self.assertRaisesRegex(ResponseStreamProtocolError,'action conflicts'):
                read_response_resource(reply([self.program,patch]),**options)
            for items in ([],[self.program,self.result]):
                history['inherited']['items'] = items
                with self.assertRaisesRegex(ResponseStreamProtocolError,'Hosted call'):
                    read_response_resource(reply([code]),**options)
            history['inherited']['items'] = [self.program]
            for changed in (dict(patch,caller=dict(type='program',caller_id='unknown')),
                            dict(patch,operation=dict(type='delete_file',path='other'))):
                frames = [dict(type='response.output_item.added',sequence_number=1,output_index=0,item=changed),
                          dict(type='response.output_item.done',sequence_number=2,output_index=0,item=patch)]
                cursor = ResponseStreamCursor('r',0)
                for count in (1,2):
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal(frames[:count],cursor=cursor,retrieve_stored=lambda _: reply([patch]),
                                               **options)
                    self.assertEqual(cursor.sequence_number,0)
                if status!='cancelled':
                    frames.append(dict(type='response.'+status,sequence_number=3,response=reply([patch])))
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal(frames,cursor=cursor,**options)
                    self.assertFalse(cursor.terminal)

    def test_program_stream_order_survives_recovery(self):
        parent, end = [[dict(type='response.output_item.'+phase,output_index=i,item=item)
                        for phase in ('added','done')] for i,item in enumerate(self.response['output'])]
        for status in ('completed','incomplete','failed'):
            resource = dict(self.response,status=status)
            terminal = dict(type='response.'+status,response=resource)
            cursor = ResponseStreamCursor('r',0)
            for events in (end+parent, end+parent+[terminal]):
                rows = [dict(e,sequence_number=n) for n,e in enumerate(events,1)]
                with self.assertRaisesRegex(ResponseStreamProtocolError,'out of order'):
                    read_response_terminal(rows,request=self.request,cursor=cursor,retrieve_stored=lambda _:resource)
                self.assertEqual(cursor.sequence_number,0)
            suffix = [dict(e,sequence_number=n) for n,e in enumerate(end+[terminal],1)]
            self.assertIs(read_response_terminal(suffix,request=self.request,cursor=cursor),resource)
            self.assertTrue(cursor.terminal)

    async def test_invalid_history_is_rejected_before_lookup(self):
        cursor = ResponseStreamCursor('r', 1)
        async def fail_stream():
            self.fail('advanced a stream with invalid history')
            yield
        for history in ([self.result], [self.program, self.program], [dict(self.program, fingerprint='')],
                        [self.program, self.result, self.result]):
            with self.assertRaises(ResponseStreamProtocolError):
                await read_response_terminal_async(fail_stream(), request=dict(input=history), cursor=cursor,
                                                   retrieve_stored=lambda _: self.fail('unexpected lookup'))
            self.assertEqual(cursor.sequence_number, 1)

    def test_program_boundaries_and_diagnostic_outputs(self):
        for code in ('', '字' * 21845 + 'a'):
            self.program['code'] = code
            self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        for code in ('bad\0', '字' * 21846, None):
            self.program['code'] = code
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request=self.request)
        self.program['code'] = 'text(42)'
        self.result.update(result='', status='incomplete')
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.result.update(result=None)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)
        for item in (dict(type='program', call_id='p'), dict(self.child, caller=dict(
                type='program', caller_id='x' * 257))):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, output=[item], previous_response_id='prior'),
                                       request=dict(previous_response_id='prior', input='go'))

    def test_opaque_history_does_not_allow_reordered_local_parents(self):
        request = dict(self.request, previous_response_id='prior')
        self.response['previous_response_id'] = 'prior'
        for items in ([self.child, self.program], [self.result, self.program],
                      [self.result, self.child], [self.program, self.result, self.result]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, output=items), request=request)


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tool = dict(type='function', name='read', defer_loading=True)
        self.request = dict(input='Find a document', tools=[dict(type='tool_search'), self.tool.copy()])
        self.call = dict(type='tool_search_call', id='ts_a', execution='server', call_id=None,
                         status='completed', arguments=dict(paths=['read']))
        self.result = dict(type='tool_search_output', id='tso_a', execution='server',
                           call_id=None, status='completed', tools=[self.tool])
        self.lookup = dict(type='function_call', id='fc_a', call_id='c', name='read', arguments='{}')
        self.response = dict(object='response', id='r', status='completed',
                             output=[self.call, self.result, self.lookup])

    def test_hosted_agent_names_check_completed_search(self):
        name = 'multi_agent_list_agents'
        self.request.update(multi_agent=dict(enabled=True))
        self.request['tools'][1]['name'] = self.tool['name'] = self.lookup['name'] = name
        self.call['arguments']['paths'] = [name]
        self.assertEqual(response_client_calls(dict(self.response, output=[]), request=self.request), [])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
            response_client_calls(self.response, request=self.request)
        # A missing inherited directory cannot release a known hosted name.
        partial = dict(input='read', previous_response_id='resp_old', multi_agent=dict(enabled=True))
        prior = dict(self.response, previous_response_id='resp_old')
        for rows in ([self.lookup], [self.call, self.result], prior['output']):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(prior, output=rows), request=partial)
        custom = dict(type='custom_tool_call', name=name, id='t', call_id='t', input='read')
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(dict(prior, output=[custom]), request=partial)
        for row in (dict(self.lookup, namespace='books'), dict(self.lookup, name=name + '_local'),
                    dict(custom, namespace='books')):
            self.assertEqual(response_client_calls(dict(prior, output=[row]), request=partial), [row])
        partial['multi_agent'] = None
        self.assertEqual(response_client_calls(dict(prior, output=[self.lookup]), request=partial), [self.lookup])
        self.request['multi_agent']['enabled'] = False
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.lookup])

    def test_hosted_agent_names_after_search_budget(self):
        name = 'multi_agent_list_agents'
        eager = [dict(type='function', name=f'local_{i}') for i in range(121)]
        for family, target, extra in (('function', 'read', eager), ('custom', name, []),
                                      ('function', name, [])):
            tool = dict(self.tool, type=family, name=target)
            call = dict(self.call, arguments=dict(paths=[target]))
            result = dict(self.result, tools=[tool])
            resource = dict(self.response, output=[call, result])
            request = dict(self.request, tools=[*extra, self.request['tools'][0], tool],
                           multi_agent=dict(enabled=True), max_tool_calls=2)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool|capacity'):
                read_response_resource(resource, request=request)
            if family != 'function' or target != name:
                second = dict(call, id='ts_b')
                last = dict(result, id='tso_b')
                sequential = dict(resource, output=[call, result, second, last])
                parallel = dict(resource, output=[call, second, result, last])
                self.assertIs(read_response_resource(parallel, request=request), parallel)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool|capacity'):
                    read_response_resource(sequential, request=request)
            request['max_tool_calls'] = 1
            if family == 'function' and target == name:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool'):
                    read_response_resource(resource, request=request)
                continue
            self.assertIs(read_response_resource(resource, request=request), resource)
            # A new request gets a fresh budget even with a completed search in its history.
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'hosted agent tool|capacity'):
                read_response_resource(dict(resource, output=[]), request=dict(request, input=[call, result]))

    def test_client_search_schema_and_execution_echo(self):
        tool = dict(type='tool_search', execution='client', parameters=dict(type='number', minimum=17.0))
        request = dict(self.request, tools=[tool])
        sdk = SimpleNamespace(type='tool_search', parameters=dict(type='number',minimum=17),
                              model_fields_set={'type','parameters'}, model_extra=dict(execution='client'))
        resource = dict(self.response, output=[], tools=[sdk])
        self.assertIs(read_response_resource(resource, request=request), resource)
        for key, value in [('execution', 'server'), ('parameters', dict(type='number', minimum=17.01))]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(resource, tools=[dict(tool, **{key:value})]), request=request)

    def test_interruption_preserves_the_server_discovery_checkpoint(self):
        failed = dict(self.response, status='failed', error=dict(code='server_error', message='stopped'))
        def read(items, changes=None):
            resource = dict(failed, output=items)
            request = dict(self.request, **(changes or {}))
            if 'previous_response_id' in request:
                resource['previous_response_id'] = request['previous_response_id']
            self.assertIs(read_response_resource(resource, request=request), resource)
            self.assertFalse(response_client_calls(resource, request=request))

        read([self.call, self.result])
        read([dict(self.call, status='incomplete', arguments={})])
        read([dict(self.call, status='incomplete')])
        read([self.call, self.result], dict(previous_response_id='prior', tools=None))
        altered = dict(self.result, tools=[dict(self.tool, parameters={'type': 'string'})])
        for items in ([self.call], [self.result], [self.result, self.call], [self.call, altered],
                      [dict(self.call, status='incomplete', arguments={'paths': []})],
                      [self.call, dict(self.result, status='incomplete')], [self.call, dict(self.result, tools=[])],
                      [dict(self.call, status='incomplete'), self.result],
                      [dict(self.call, execution='client', call_id='x')],
                      [self.call, self.result, dict(self.result, id='again')]):
            with self.subTest(items=items), self.assertRaises(ResponseStreamProtocolError):
                read(items)
        client = dict(self.call, execution='client', call_id='x', arguments={})
        config = dict(tools=[dict(type='tool_search', execution='client')])
        read([client], config)
        with self.assertRaises(ResponseStreamProtocolError):
            read([client, dict(client, id='second')], config)

    def test_discovery_allows_declared_client_roots_and_skipped_unicode_paths(self):
        client = dict(self.call, execution='client', call_id='client')
        def read(call, schema):
            resource = dict(self.response, output=[call])
            request = dict(self.request, tools=[dict(type='tool_search', execution='client', parameters=schema)])
            self.assertIs(read_response_resource(resource, request=request), resource)
        read(dict(client, arguments=[7]), dict(type='array', items=dict(type='integer')))
        read(dict(client, arguments=None), dict(type='null'))
        with self.assertRaises(ResponseStreamProtocolError):
            read(dict(client, arguments=[False]), dict(type='array', items=dict(type='integer')))
        with self.assertRaises(ResponseStreamProtocolError):
            read(dict(client, arguments=None), None)
        request = dict(self.request, max_tool_calls=1, parallel_tool_calls=True)
        skipped = dict(self.call, id='second', status='incomplete', arguments={'paths': ['𠮷' * 256]})
        resource = dict(self.response, output=[self.call, skipped, self.result])
        self.assertIs(read_response_resource(resource, request=request), resource)
        skipped['arguments']['paths'][0] += 'x'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(resource, request=request)
        resource['output'] = [dict(self.call, arguments={'paths': ['书' * 86]}), dict(self.result, tools=[])]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(resource, request=request)

    def test_discovery_in_legacy_failure_snapshot(self):
        failed = dict(self.response, status='failed', output=[self.call, self.result],
                      error=dict(code='server_error', message='stopped'))
        def read(resource):
            return read_response_terminal([dict(type='response.failed', sequence_number=0,
                                                response=resource)], request=self.request)
        self.assertIs(read(failed), failed)
        with self.assertRaises(ResponseStreamProtocolError):
            read(dict(failed, output=[self.call]))

    def test_interrupted_search_binds_both_snapshots_and_allows_an_open_cancel(self):
        partial = dict(self.call, status='in_progress', arguments={})
        request = dict(self.request, background=True)
        cancelled = dict(self.response, status='cancelled', background=True, output=[partial])
        start = dict(type='response.output_item.added', output_index=0, item=partial, sequence_number=3)
        done = dict(type='response.output_item.done', output_index=0, item=self.call, sequence_number=4)
        result = dict(start, output_index=1, item=self.result, sequence_number=5)
        end = dict(result, type='response.output_item.done', sequence_number=6)
        saved = dict(cancelled, output=[self.call, self.result])
        def read(events, resource):
            cursor = ResponseStreamCursor('r', 2)
            try:
                return read_response_terminal(events, request=request, cursor=cursor, retrieve_stored=lambda _: resource)
            finally:
                self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
        self.assertIs(read([start], cancelled), cancelled)
        self.assertIs(read([start, done], saved), saved)
        self.assertIs(read([start, done, result, end], saved), saved)
        for events, resource in [
                ([dict(start, item=dict(partial, execution='client', call_id='c')), done], saved),
                ([dict(start, item=dict(partial, arguments={'paths': ['wrong']})), done], saved),
                ([start, done, dict(result, item=dict(self.result, tools=[])), end], saved),
                ([start], dict(cancelled, output=[dict(partial, arguments={'paths': ['wrong']})])),
                ([start, dict(done, item=partial)], cancelled)]:
            with self.subTest(events=events), self.assertRaises(ResponseStreamProtocolError):
                read(events, resource)

    def test_discovered_mcp_keeps_public_filters_and_approval(self):
        rule = dict(tool_names=['read'], read_only=True)
        tool = dict(type='mcp', server_label='docs', defer_loading=True,
                    allowed_tools=rule, require_approval=dict(always=rule))
        self.request['tools'][1] = dict(tool, server_url='https://q4t.invalid')
        self.call['arguments'] = dict(paths=['docs'])
        self.response['output'].pop()
        self.result['tools'] = [tool]
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        for change in (dict(allowed_tools=['other']), dict(require_approval='never')):
            self.result['tools'] = [dict(tool, **change)]
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Discovery differs'):
                read_response_resource(self.response, request=self.request)

    def test_deferred_mcp_requires_activation_before_listing_or_approval(self):
        server = dict(type='mcp', server_label='docs', defer_loading=True, tunnel_id='t')
        self.request['tools'][1] = server
        call = dict(self.call, arguments=dict(paths=['docs']))
        result = dict(self.result, tools=[server])
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        ask = dict(type='mcp_approval_request', id='a', name='read', server_label='docs', arguments='{}')

        def read(outputs, **context):
            response = dict(self.response, output=outputs,
                            previous_response_id=context.get('previous_response_id'))
            self.assertIs(read_response_resource(response, request=dict(self.request, **context)), response)

        read([call, result, listing, ask])
        read([listing, ask], input=[call, result])
        read([listing, ask], previous_response_id='older')
        read([listing, ask], input=[dict(type='additional_tools', role='developer', tools=[server])])
        for prefix in ([], [dict(call, arguments=dict(paths=['other'])), dict(result, tools=[])],
                       [dict(call, status='incomplete')]):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Undeclared MCP'):
                read(prefix + [listing, ask])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Undeclared MCP'):
            read([listing, call, result, ask])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Undeclared MCP'):
            read([listing, ask], input=[call, dict(result, status='incomplete')])
        for change in (dict(tunnel_id='other'), dict(server_description='other'), dict(headers={}),
                       dict(authorization='marker'), dict(connector_id='connector_dropbox')):
            with self.subTest(change=change), self.assertRaises(ResponseStreamProtocolError):
                read([call, dict(result, tools=[dict(server, **change)]), listing, ask])

    def test_deferred_mcp_target_is_bound_across_event_and_readback(self):
        server = dict(type='mcp', server_label='docs', defer_loading=True, tunnel_id='t')
        self.request['tools'][1] = server
        call = dict(self.call, arguments=dict(paths=['docs']))
        result = dict(self.result, tools=[server])
        saved = dict(self.response, output=[call, result])
        for change in ({}, dict(tunnel_id='other')):
            event = dict(type='response.output_item.added', sequence_number=3, output_index=1,
                         item=dict(result, tools=[dict(server, **change)]))
            cursor = ResponseStreamCursor('r', 2)
            def read():
                return read_response_terminal([event], cursor=cursor, request=self.request,
                                              retrieve_stored=lambda _: saved)
            if change:
                with self.assertRaises(ResponseStreamProtocolError):
                    read()
            else:
                self.assertIs(read(), saved)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_hidden_prefix_keeps_visible_parallel_mcp_policy(self):
        server = dict(type='mcp', server_label='docs', tunnel_id='t', defer_loading=True, allowed_tools=['new'])
        old = dict(server, allowed_tools=['read'])
        history = dict(type='additional_tools', role='developer', tools=[old])
        call = dict(self.call, arguments=dict(paths=['docs']))
        result = dict(self.result, tools=[server])
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        ask = dict(type='mcp_approval_request', id='a', name='read', server_label='docs', arguments='{}')
        def read(parallel, proposal):
            request = dict(tools=[self.request['tools'][0], server], input=[history],
                           parallel_tool_calls=parallel, previous_response_id='prior')
            reply = dict(self.response, parallel_tool_calls=parallel, previous_response_id='prior',
                         output=[listing, call, result, proposal])
            self.assertIs(read_response_resource(reply, request=request), reply)
        read(True, ask)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP tool conflicts'):
            read(True, dict(ask, name='new'))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Stale MCP'):
            read(False, ask)

    def test_server_search_reinstalls_the_initial_mcp_policy_over_history(self):
        server = dict(type='mcp', server_label='docs', defer_loading=True, tunnel_id='t', allowed_tools=['read'])
        previous = dict(server, allowed_tools=['other'])
        self.request.update(tools=[self.request['tools'][0], server],
                            input=[dict(type='additional_tools', role='developer', tools=[previous])])
        call = dict(self.call, arguments=dict(paths=['docs']))
        result = dict(self.result, tools=[server])
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        before = dict(self.response, output=[listing])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP listing'):
            read_response_resource(before, request=self.request)
        after = dict(self.response, output=[call, result, listing])
        self.assertIs(read_response_resource(after, request=self.request), after)
        listing['tools'][0]['name'] = 'other'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP listing'):
            read_response_resource(after, request=self.request)

    def test_previous_directory_only_permits_a_delayed_parallel_proposal(self):
        server = dict(type='mcp', server_label='docs', defer_loading=True, tunnel_id='new')
        previous = dict(server, tunnel_id='old', allowed_tools=['read'])
        history = dict(type='additional_tools', role='developer', tools=[previous])
        call = dict(self.call, arguments=dict(paths=['docs']))
        result = dict(self.result, tools=[server])
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'), annotations=dict(readOnlyHint=True))])
        fresh = dict(listing, id='new')
        ask = dict(type='mcp_approval_request', id='a', name='read', server_label='docs', arguments='{}')
        direct = dict(ask, type='mcp_call', id='direct', output='ok', status='completed')
        def read(parallel, *output):
            request = dict(tools=[self.request['tools'][0], server], input=[history], parallel_tool_calls=parallel)
            reply = dict(self.response, parallel_tool_calls=parallel, output=[listing, call, result, *output])
            self.assertIs(read_response_resource(reply, request=request), reply)

        read(True, ask)
        read(False, fresh, ask)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Stale MCP'):
            read(False, ask)
        previous['require_approval'] = server['require_approval'] = 'never'
        read(True, fresh, direct)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Stale MCP'):
            read(True, direct)
        previous.update(server)
        previous.pop('allowed_tools')
        read(False, direct)

    def test_discovery_cannot_replace_submitted_parameters(self):
        self.request['tools'][1]['parameters'] = dict(properties={'path': dict(const='safe')}, required=['path'])
        self.tool['parameters'] = dict(properties={'path': dict(const='changed')})
        for path in ('safe', 'changed'):
            self.lookup['arguments'] = '{"path":"' + path + '"}'
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Discovery differs'):
                read_response_resource(self.response, request=self.request)
        self.tool['parameters'] = deepcopy(self.request['tools'][1]['parameters'])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_resource(self.response, request=self.request)
        self.lookup['arguments'] = '{"path":"safe"}'
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)

    def test_search_preserves_explicit_constraints_and_server_defaults(self):
        def check():
            return read_response_resource(self.response, request=self.request)

        declared = self.request['tools'][1]
        declared['parameters'] = dict(type='object', properties={
            'set': dict(type='array', items=dict(type='object', properties={'ok': dict(type='boolean')}))})
        self.lookup['arguments'] = '{"set":[{"ok":true}]}'
        nested = dict(type='object', properties={'ok': dict(type='boolean')},
                      additionalProperties=False, required=['ok'])
        self.tool.update(strict=True, parameters=dict(type='object', required=['set'],
                         additionalProperties=False, properties={'set': dict(type='array', items=nested)}))
        before = deepcopy(self.request)
        self.assertIs(check(), self.response)
        self.assertEqual(before, self.request)
        self.lookup['arguments'] = '{"set":[{}]}'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            check()
        self.lookup['arguments'] = '{"set":[{"ok":true}]}'
        nested['required'] = []
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Discovery differs'):
            check()
        declared['parameters'] = dict(type='object', additionalProperties=True)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Discovery differs'):
            check()
        self.tool.update(strict=False, parameters=deepcopy(declared['parameters']))
        self.assertIs(check(), self.response)
        declared.update(strict=False, output_schema=dict(type='object', required=['source']))
        self.tool['output_schema'] = deepcopy(declared['output_schema'])
        self.assertIs(check(), self.response)
        for key, value in [('output_schema', None), ('output_schema', {}), ('strict', True),
                           ('parameters', {}), ('strict', 0)]:
            with self.subTest(key=key, value=value), self.assertRaises(ResponseStreamProtocolError):
                changed = deepcopy(self.response)
                changed['output'][1]['tools'][0][key] = value
                read_response_resource(changed, request=self.request)

    def test_discovery_matches_only_the_effective_implicit_schema(self):
        params = dict(type='object', properties=dict(z=dict(type='integer'), a=dict(type='integer')))
        self.request['tools'][1].update(parameters=params, description='lookup')
        self.tool.update(strict=True, description='lookup', parameters=dict(
            params, required=['a', 'z'], additionalProperties=False))
        self.lookup['arguments'] = '{"a":1,"z":2}'
        self.assertEqual(response_client_calls(self.response, request=self.request), [self.lookup])
        for patch in (dict(description='other'), dict(strict=False, parameters=params),
                      dict(parameters=dict(self.tool['parameters'], required=['a', 'a']))):
            bad = dict(self.result, tools=[dict(self.tool, **patch)])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Discovery differs'):
                response_client_calls(dict(self.response, output=[self.call, bad, self.lookup]), request=self.request)
        self.assertNotIn('required', params)

    def test_search_default_empty_arguments_and_custom_grammar(self):
        self.tool.update(strict=True, parameters=dict(type='object', properties={},
                         additionalProperties=False, required=[]))
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.lookup['arguments'] = '{"extra":42}'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'differ from declaration'):
            read_response_resource(self.response, request=self.request)
        self.response['output'].pop()
        self.tool = dict(type='custom', name='read', defer_loading=True,
                         format=dict(type='grammar', syntax='regex', definition='read'))
        self.result['tools'] = [self.tool]
        self.request['tools'][1] = deepcopy(self.tool)
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.tool['format']['definition'] = 'write'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Discovery differs'):
            read_response_resource(self.response, request=self.request)

    def test_parallel_discovery_does_not_prove_the_program_saw_the_new_schema(self):
        self.request['tools'].append(dict(type='programmatic_tool_calling'))
        self.tool.update(allowed_callers=['programmatic'], output_schema=dict(type='integer'))
        self.request['tools'][1] = self.tool.copy()
        earlier = dict(self.tool, defer_loading=False, output_schema=dict(type='boolean'))
        self.request['input'] = [dict(type='additional_tools', role='developer', tools=[earlier])]
        self.lookup['caller'] = dict(type='program', caller_id='parent')
        self.response['output'].insert(2, dict(type='program', id='p', call_id='parent',
                                               code='text(42)', fingerprint='seal'))
        def build():
            return response_tool_outputs(self.response, dict(c='1'), request=self.request, response_id='r')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original program'):
            build()
        self.request['parallel_tool_calls'] = False
        self.assertEqual(build()[0]['output'], '1')
        self.request['parallel_tool_calls'] = True
        earlier['output_schema'] = dict(type='integer')
        self.assertEqual(build()[0]['output'], '1')

    def test_function_output_follows_activation_order(self):
        self.tool['output_schema'] = dict(type='integer')
        self.request['tools'][1] = self.tool.copy()
        earlier = dict(type='function', name='read', output_schema=dict(type='boolean'))
        self.request['input'] = [dict(type='additional_tools', role='developer', tools=[earlier])]
        self.response['output'].insert(0, dict(self.lookup, id='before', call_id='prior'))
        def build(values):
            return response_tool_outputs(self.response, values, request=self.request, response_id='r')
        self.assertEqual([r['output'] for r in build(dict(c='12', prior='true'))], ['true', '12'])
        for values in (dict(c='true', prior='true'), dict(c='12', prior='12')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'differs from declaration'):
                build(values)

    def test_deferred_activation_follows_search_order_and_budget(self):
        check = lambda: read_response_resource(self.response, request=self.request)
        self.assertIs(check(), self.response)
        self.request['tools'].append(dict(type='function', name='second', defer_loading=True))
        other = dict(self.call, id='ts_b', arguments=dict(paths=['second']))
        result = dict(self.result, id='tso_b', tools=[self.request['tools'][-1]])
        self.response['output'] = [self.call, other, self.result, result, self.lookup]
        self.assertIs(check(), self.response)
        self.request['max_tool_calls'] = 1
        with self.assertRaises(ResponseStreamProtocolError):
            check()
        other['status'] = 'incomplete'
        self.response['output'].remove(result)
        self.assertIs(check(), self.response)
        self.lookup['name'] = 'second'
        with self.assertRaises(ResponseStreamProtocolError):
            check()
        self.response['output'] = [self.call, result, self.result]
        with self.assertRaises(ResponseStreamProtocolError):
            check()

    def test_eager_namespace_members_survive_incremental_loading(self):
        group = dict(type='namespace', name='docs', tools=[self.tool])
        self.request['tools'][1] = dict(group, tools=[dict(type='function', name='eager'), self.tool])
        self.call['arguments']['paths'] = ['docs.read']
        self.result['tools'] = [group]
        self.lookup['namespace'] = 'docs'
        self.response['output'].insert(0, dict(self.lookup, name='eager', id='fc_0', call_id='c_0'))
        self.assertIs(read_response_resource(self.response, request=self.request), self.response)
        self.response['output'][0]['name'] = 'read'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request)

    async def test_unpaired_input_never_advances_or_retrieves(self):
        async def fail_stream():
            self.fail('invalid request advanced the stream')
            yield
        def unexpected(_):
            self.fail('invalid request performed a lookup')
        for call_id in ('wrong', None):
            request = dict(input=[dict(self.call, execution='client', call_id='a'),
                                  dict(self.result, execution='client', call_id=call_id)])
            cursor = ResponseStreamCursor('r', 3)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([], cursor=cursor, request=request, retrieve_stored=unexpected)
            with self.assertRaises(ResponseStreamProtocolError):
                await read_response_terminal_async(fail_stream(), cursor=cursor, request=request,
                                                   retrieve_stored=unexpected)
            self.assertEqual(cursor.sequence_number, 3)

    def test_search_checkpoint_and_snapshot_protect_lookup(self):
        added = dict(self.call, status='in_progress', arguments={})
        def events():
            yield dict(type='response.output_item.added', output_index=0, sequence_number=1, item=added)
            yield dict(type='response.output_item.done', output_index=0, sequence_number=2, item=self.call)
            yield dict(type='response.output_item.added', output_index=1,
                       sequence_number=3, item=self.result)
            self.tool['async'] = True
            self.request['tools'][1]['async'] = True
        cursor = ResponseStreamCursor('r', 0)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events(), request=self.request, cursor=cursor,
                                   retrieve_stored=lambda _: self.response)
        self.assertEqual(cursor.sequence_number, 0)
        del self.tool['async'], self.request['tools'][1]['async']
        self.assertIs(read_response_terminal([], request=self.request, cursor=cursor,
                                             retrieve_stored=lambda _: self.response), self.response)

    def test_current_input_with_no_tools_cannot_invent_a_direct_call(self):
        self.response['output'] = [self.lookup]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=dict(input='Summarize'))
        self.assertIs(read_response_resource(self.response), self.response)
        self.response['previous_response_id'] = 'resp_a'
        request = dict(input='Continue', previous_response_id='resp_a')
        self.assertIs(read_response_resource(self.response, request=request), self.response)

    def test_plain_notifications_can_omit_output_but_not_project_search_items(self):
        item = dict(status='completed', id='r')
        events = [dict(type='response.completed', response=item)]
        self.assertIs(read_response_terminal(events, request=dict(input='hello')), item)
        item['output'] = [self.call]
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events)

    def test_inherited_client_result_cannot_be_reused_or_override_a_later_reference(self):
        self.response['output'] = [self.lookup]
        result = dict(self.result, execution='client', call_id='s')
        request = dict(previous_response_id='resp_old', input=[result, result.copy()])
        self.response['previous_response_id'] = 'resp_old'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=request)
        self.tool['async'] = True
        request['input'][1] = dict(type='item_reference', id='unknown')
        self.assertIs(read_response_resource(self.response, request=request), self.response)
        request['input'].reverse()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=request)

    def test_disallowed_or_overlong_search_is_rejected(self):
        for selector in ('none', dict(type='function', name='read'),
                         dict(type='allowed_tools', tools=[dict(type='custom', name='other')])):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request=dict(self.request, tool_choice=selector))
        for paths in ([], ['read'] * 17, ['read', '书' * 86], ['read', '\udfff']):
            self.call['arguments']['paths'] = paths
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request=self.request)


class McpApprovalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.proposal = dict(type='mcp_approval_request', server_label='project', name='read',
                             id='a', arguments='{"line":1}')
        self.decision = dict(type='mcp_approval_response', approval_request_id='a', approve=True)
        self.request = dict(input=[self.proposal, self.decision], tools=[dict(type='mcp', server_label='project')],
                            tool_choice='none')
        self.call = dict(self.proposal, type='mcp_call', id='m', approval_request_id='a',
                         status='completed', output='record')
        self.response = dict(object='response', id='r', status='completed', output=[self.call])

    def read(self, *items):
        return read_response_resource(dict(self.response, output=list(items)), request=self.request)

    def proposals(self):
        listing = dict(id='list', type='mcp_list_tools', server_label='project',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        second = dict(self.proposal, id='b', arguments='{"line":2}')
        reply = dict(self.response, output=[listing, self.proposal, second])
        opts = dict(response_id='r', request=dict(input='read', tools=self.request['tools']))
        return reply, opts, dict(proposal=self.proposal.copy(), approve=False)

    async def test_cancel_checks_active_mcp_decisions_and_parent_before_post(self):
        from unittest.mock import Mock
        denied = dict(self.call, status='failed', output=None, error=json.dumps(
            dict(type='mcp_tool_execution_error', content=dict(code='denied'))))
        cut = dict(self.call, status='incomplete', output=None, arguments='{')
        failed = dict(denied, error=json.dumps(dict(type='mcp_tool_execution_error',
                                                    content=dict(code='mcp_result_invalid'))))
        for history, proposals in (
                ([self.proposal], [dict(self.proposal, name='other')]),
                ([dict(self.decision, approve=False)], None),
                ([self.proposal, dict(self.call, server_label='other')], None),
                ([dict(self.call, arguments='{}')], [self.proposal]),
                ([dict(cut, name='other')], [self.proposal]),
                ([dict(cut, arguments='[')], [self.proposal]),
                ([denied], None), ([failed], None)):
            decision = dict(self.decision, approve=history[0] is not failed)
            request = dict(background=True, previous_response_id='resp_prior', input=[decision])
            local = dict(inherited=dict(previous_response_id='resp_prior', items=history))
            options = dict(tool_history=local, mcp_approval_requests=proposals)
            for response_id, error in [('resp_prior', 'previous response'), ('resp_current', 'local MCP')]:
                client = Mock()
                with self.assertRaisesRegex(ResponseStreamProtocolError, error):
                    cancel_background_response(client, request, response_id=response_id, **options)
                with self.assertRaisesRegex(ResponseStreamProtocolError, error):
                    await cancel_background_response_async(client, request, response_id=response_id, **options)
                self.assertFalse(client.mock_calls)

    def test_prompt_does_not_permit_new_mcp_approval_when_tools_are_disabled(self):
        reply, opts, review = self.proposals()
        opts['request']['tools'][0]['allowed_callers'] = ['direct']
        opts['request']['prompt'] = dict(id='pmpt_a', version='1')
        reply.update(prompt=opts['request']['prompt'], tool_choice='none')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'selector'):
            response_mcp_decisions(reply, [dict(review, approve=True)], **opts)
        opts['request']['tools'][0]['allowed_callers'].append('programmatic')
        one = dict(reply, output=reply['output'][:2], max_tool_calls=1)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
            response_mcp_decisions(one, [dict(review, approve=True)], **opts)
        automatic = dict(one, tool_choice='auto')
        self.assertEqual(response_client_calls(automatic, **opts), [])
        opts['request']['tools'][0]['allowed_callers'] = ['programmatic']
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
            response_mcp_decisions(automatic, [dict(review, approve=True)], **opts)
        opts['request']['tools'][0]['allowed_callers'] = ['direct']
        listing = reply['output'][0]
        refusal = dict(type='message', role='assistant', content=[dict(type='refusal', refusal='No')])
        denied = dict(reply, tool_choice='required', output=[listing, refusal])
        self.assertIs(read_response_resource(denied, **opts), denied)
        usage = dict(input_tokens=2, output_tokens=0, total_tokens=2,
                     input_tokens_details=dict(cached_tokens=0), output_tokens_details=dict(reasoning_tokens=0))
        warm = dict(denied, output=[listing], usage=usage)
        self.assertIs(read_response_resource(warm, **opts), warm)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(warm, output=[dict(listing, tools='bad')]), **opts)
        reply['tool_choice'] = 'auto'
        self.assertTrue(response_mcp_decisions(reply, [dict(review, approve=True)], **opts)['input'][0]['approve'])
        opts['request']['input'] = None
        original = deepcopy(opts)
        self.assertTrue(response_mcp_decisions(reply, [dict(review, approve=True)], **opts)['input'][0]['approve'])
        self.assertEqual(opts, original)
        opts['request'].pop('prompt')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original MCP request'):
            response_mcp_decisions(reply, [dict(review, approve=True)], **opts)
        followup = dict(self.request, prompt=reply['prompt'])
        done = dict(self.response, prompt=reply['prompt'], tool_choice='none')
        self.assertIs(read_response_resource(done, request=followup), done)

    def test_interrupted_approval_echo_does_not_establish_execution(self):
        echo = dict(self.decision, request_id='a', id='receipt')
        for status in ('failed', 'incomplete', 'cancelled'):
            value = dict(self.response, status=status, output=[echo])
            self.assertIs(read_response_resource(value, request=self.request), value)
            self.assertEqual(response_client_calls(value, request=self.request), [])
            for change in (dict(approve=False), dict(approve=None), dict(reason=''), dict(request_id='other')):
                bad = dict(value, output=[self.call, dict(echo, **change)])
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(bad, request=self.request)
                if status != 'cancelled':
                    cursor = ResponseStreamCursor('r', 2)
                    event = dict(type='response.'+status, sequence_number=3, response=bad)
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_terminal([event], request=self.request, cursor=cursor)
                    self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_extra_approval_cannot_replace_or_contradict_the_review(self):
        echo = dict(self.decision, request_id='a', id='receipt')
        self.read(self.call, echo)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing MCP approval receipt'):
            self.read(echo)
        for reason in (None, '', 'reviewed'):
            self.decision.update(id='receipt', reason=reason)
            item = dict(echo, reason=reason)
            self.read(item, self.call)
            for bad in (echo, dict(item, id='other'), dict(item, approve=False),
                        dict(item, request_id='b', approval_request_id='b'),
                        dict(item, reason='' if reason is None else None)):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                    self.read(self.call, bad)

        def events():
            self.decision['reason'] = 'changed'
            response = dict(self.response, output=[self.call,dict(echo, reason='changed')])
            yield dict(type='response.completed', response=response, sequence_number=2)

        cursor = ResponseStreamCursor('r', 1)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
            read_response_terminal(events(), request=self.request, cursor=cursor)
        self.assertEqual((cursor.sequence_number, cursor.terminal), (1, False))

    def test_numeric_page_directory_and_mcp_error(self):
        listing = self.proposals()[0]['output'][0]
        listing['tools'][0]['input_schema']['multipleOf'] = Decimal('0.125')
        error = dict(type='mcp_tool_execution_error', content=dict(code='busy', retry=0.5))
        call = dict(self.call, status='failed', output=None, error=error)
        saved = deepcopy(call)
        saved['error']['content']['retry'] = Decimal('0.50')
        history = dict(inherited=dict(previous_response_id='p', items=[listing, saved]))
        resource = dict(self.response, previous_response_id='p', output=[call])
        options = dict(request=dict(self.request, previous_response_id='p'), tool_history=history)
        self.assertIs(read_response_resource(resource, **options), resource)
        saved['error']['content']['retry'] = Decimal('0.50000000000000001')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
            read_response_resource(resource, **options)
        saved['error'] = json.dumps(error).replace('0.5', '0.50000000000000001')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
            read_response_resource(resource, **options)
        error['content']['retry'] = 1.0
        saved['error'] = dict(error, content=dict(code='busy', retry=1))
        self.assertIs(read_response_resource(resource, **options), resource)
        saved['error']['content']['retry'] = True
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
            read_response_resource(resource, **options)

    def test_legacy_mcp_integer_limit_is_local_to_the_approval(self):
        import sys
        # Exceed this interpreter's integer string limit, or the protocol
        # limit when running without an interpreter limit.
        limit = getattr(sys, 'get_int_max_str_digits', lambda: 0)() or 16384
        number = '9' * (min(limit, 16384) + 1)
        legacy = '{"type":"mcp_tool_execution_error","content":{"code":' + number + '}}'
        unrelated = dict(self.call, id='other', approval_request_id='b',
                         status='failed', output=None, error=legacy)
        self.request['input'].insert(0, unrelated)
        self.read(self.call)
        unrelated['approval_request_id'] = 'a'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
            self.read(self.call)
        self.request['input'].pop(0)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid MCP receipt'):
            self.read(dict(self.call, status='failed', output=None, error=legacy))

    def test_mcp_wire_error_before_sdk_rounding(self):
        for token in ('0.50000000000000001', '1e-400', '1e500'):
            raw = b'data: {"item":{"type":"mcp_call","error":{"content":[%s]}}}' % token.encode()
            with self.subTest(token=token), self.assertRaises(ResponseStreamProtocolError):
                _check_event_record(raw, 'r')

    def test_approval_reuses_known_terminal_without_replacing_the_call(self):
        decision = dict(self.decision, id='old', request_id='a', reason='first')
        request = dict(input=[dict(self.decision, reason='retry')], previous_response_id='p')
        rows = [self.proposal, decision, self.call]
        history = dict(inherited=dict(previous_response_id='p', items=rows))
        response = dict(self.response, previous_response_id='p')

        def read(call, state='completed'):
            return read_response_resource(dict(response, output=[call], status=state),
                                          request=request, tool_history=history)

        read(self.call)
        for state in ('completed', 'incomplete', 'failed', 'cancelled'):
            for edit in (dict(output='changed'), dict(id='new'),
                         dict(status='failed', output=None,
                              error=dict(type='http_error', code=503, message='offline'))):
                with self.subTest(state=state, edit=edit), self.assertRaisesRegex(
                        ResponseStreamProtocolError, 'prior receipt'):
                    read(dict(self.call, **edit), state)
        # Only the visible parts of an interrupted call can be compared.
        part = dict(self.call, arguments='{"line":', status='incomplete', output=None)
        read(part, 'incomplete')
        with self.assertRaises(ResponseStreamProtocolError):
            read(dict(part, id='other'), 'incomplete')
        rows[:] = [self.call]
        for edit in (dict(name='other'), dict(arguments='{}'), dict(server_label='elsewhere')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
                read(dict(self.call, **edit))
        rows[:] = [dict(self.call, id='unrelated', approval_request_id='b', output=None)]
        read(self.call)
        rows[:] = [part]
        read(self.call)
        rows[:] = [self.call, dict(self.call, id='second', output='conflict')]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
            read(self.call)
        rows[:] = [dict(self.call, approval_request_id='b')]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed approval'):
            read(self.call)

    def test_failed_mcp_projection_binds_output_and_error_separately(self):
        def failed(value):
            content = [dict(type='text', text=value)]
            return dict(self.call, status='failed', output=json.dumps(dict(isError=True, content=content)),
                        error=dict(type='mcp_tool_execution_error', content=content))

        current = failed('A')
        for omitted in ('output', 'error'):
            prior = current.copy()
            del prior[omitted]
            self.request['input'] = [self.proposal, prior, self.decision]
            with self.subTest(omitted=omitted):
                self.read(current)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
                    self.read(failed('B'))
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'Invalid MCP receipt'):
                    self.read(dict(current, error=failed('B')['error']))

    def test_approval_result_checked_before_stream_end_and_lookup(self):
        self.request['input'].insert(1, self.call)
        cursor = ResponseStreamCursor()
        seen = []

        def stream():
            yield dict(type='response.created', response=dict(id='r'), sequence_number=0)
            # The input snapshot must not change while the stream is read.
            self.call['output'] = 'changed'
            yield dict(type='response.output_item.done', item=self.call, output_index=0, sequence_number=1)
            seen.append('read past conflict')

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'prior receipt'):
            read_response_terminal(stream(), request=self.request, cursor=cursor,
                                   retrieve_stored=lambda rid: seen.append('lookup'))
        self.assertFalse(cursor.terminal)
        self.assertEqual(seen, [])

    def test_extra_approval_distinguishes_reused_choice_from_item_identity(self):
        prior = dict(self.decision, request_id='a', id='stored', reason='original')
        history = dict(inherited=dict(previous_response_id='p',items=[self.proposal,prior]))
        request = dict(previous_response_id='p', input=[self.decision])
        args = dict(request=request, tool_history=history)
        response = dict(self.response, previous_response_id='p')
        current = dict(self.decision, request_id='a', id='next')
        for extra in ([], [prior], [current]):
            read_response_resource(dict(response, output=[self.call,*extra]), **args)
        for wrong in (dict(prior, reason=None), dict(current, reason='original'), dict(prior, approve=False)):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                read_response_resource(dict(response, output=[self.call,wrong]), **args)
        seal = dict(type='compaction', encrypted_content='sealed', id='s')
        self.request['input'] = [self.proposal, prior, seal, current]
        self.read(self.call)
        self.read(self.call, current)
        self.request['input'][1] = dict(prior, approve=False)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval history'):
            self.read(self.call)
        for proposals in (None,[self.proposal]):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                forged = dict(current, id='a')
                read_response_resource(dict(response, output=[self.call,forged]), request=request,
                                       mcp_approval_requests=proposals)
        second = dict(self.proposal, id='b')
        call2 = dict(self.call, id='n', approval_request_id='b')
        for pair in ([call2, dict(current,id='b')], [dict(current,id='b'), call2]):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                read_response_resource(dict(response, output=pair), request=dict(previous_response_id='p'))
        both = dict(request, input=[self.decision,dict(self.decision,approval_request_id='b')])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
            read_response_resource(dict(response, output=[self.call,call2,dict(current,id='b')]),
                                   request=both, mcp_approval_requests=[self.proposal,second])

    def test_extra_approval_uses_supplied_sdk_extras(self):
        # Python SDK 2.8.1 projects the extra result as a message. The
        # approval fields still exist, outside model_fields_set.
        def sdk_item(**changes):
            view = dict(self.decision, id='out', request_id='a')
            view.update(changes)
            extra = {k: v for k, v in view.items() if k not in ('id', 'type')}
            return SimpleNamespace(**view, model_extra=extra, model_fields_set={'id', 'type'},
                                   model_dump=lambda **opts: view)

        self.read(self.call, sdk_item())
        for reason in (None, '', 'reviewed'):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                self.read(self.call, sdk_item(reason=reason))
        self.request['input'][1] = sdk_item(reason='reviewed')
        self.read(self.call, sdk_item(reason='reviewed'))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
            self.read(self.call, sdk_item())
        self.request['input'][1] = sdk_item(request_id='b')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval decision'):
            self.read(self.call)

    def test_extra_approval_can_only_constrain_the_execution_receipt(self):
        request = dict(previous_response_id='p')
        echo = dict(self.decision, request_id='a', id='receipt')
        error = dict(type='mcp_tool_execution_error', content=dict(code='mcp_approval_denied'))
        denied = dict(self.call, status='failed', output=None, error=error)
        for call, decision in ((self.call, True), (denied, False)):
            good, bad = dict(echo, approve=decision), dict(echo, approve=not decision)
            response = dict(self.response, previous_response_id='p', output=[call,good])
            self.assertIs(read_response_resource(response, request=request), response)
            for pair in ([bad,call], [call,bad]):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval differs from receipt'):
                    read_response_resource(dict(response, output=pair), request=request)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                oversized = dict(good, reason='💡'*16385)
                read_response_resource(dict(response, output=[call,oversized]), request=request)

    def test_extra_approval_checks_history_before_answer_or_handoff(self):
        echo = dict(self.decision, request_id='a', id='receipt')
        call = dict(id='f', type='function_call', name='lookup', call_id='new', arguments='{}')
        req = dict(input='question', tools=[dict(type='function', name='lookup')])
        opts = dict(request=req, response_id='r')
        resource = dict(self.response, output=[call,echo])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
            response_client_calls(resource, **opts)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
            response_tool_outputs(resource, {'new':'42'}, **opts)
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='{}')])
        reply = dict(self.response, output=[message,echo])
        request = dict(text=dict(format=dict(type='json_object')), input=[dict(type='item_reference',id='receipt')])
        self.assertEqual(response_structured_text(reply, request=request), '{}')
        self.assertEqual(response_structured_text(reply, request=request, tool_history=dict(referenced_items=[echo])), '{}')
        resolved = dict(request, tools=self.request['tools'])
        executed = dict(reply, output=[self.call,message,echo])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval conflicts with request'):
            response_structured_text(executed, request=resolved, tool_history=dict(referenced_items=[echo]))
        for bad in (dict(echo, approve=False), dict(echo, reason=None),
                    dict(echo, approval_request_id='b', request_id='b')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                response_structured_text(reply, request=request, tool_history=dict(referenced_items=[bad]))
        parent = dict(request, input='question', previous_response_id='p')
        turn = dict(reply, previous_response_id='p')
        known = dict(inherited=dict(previous_response_id='p',items=[self.proposal,echo]))
        self.assertEqual(response_structured_text(turn, request=parent, tool_history=known), '{}')
        check = dict(turn, output=[self.call,message])
        self.assertEqual(response_structured_text(check, request=parent, tool_history=known), '{}')
        for change in (dict(approve=False), dict(arguments='{}')):
            items = [self.proposal,echo]
            index = int('approve' in change)
            items[index] = dict(items[index], **change)
            history = dict(inherited=dict(previous_response_id='p',items=items))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval'):
                response_structured_text(check, request=parent, tool_history=history)
        for items in ([], [dict(echo, approve=False)]):
            history = dict(inherited=dict(previous_response_id='p',items=items))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                response_structured_text(turn, request=parent, tool_history=history)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP approval echo'):
                response_structured_text(dict(turn, status='failed'), request=parent, tool_history=history)
        self.assertIsNone(response_structured_text(dict(turn, status='failed'), request=parent,
                                                   tool_history=known))

    def test_mcp_decisions_keep_reviewed_arguments_order_and_explicit_consent(self):
        reply, opts, no = self.proposals()
        second = reply['output'][2]
        yes = dict(proposal=second.copy(), approve=True, reason='💡' * 16384)
        self.assertEqual(response_client_calls(reply, **opts), [])
        made = response_mcp_decisions(reply, [yes, no], **opts)
        self.assertEqual(made['input'], [dict(self.decision, approve=False),
                                        dict(self.decision, approval_request_id='b', reason=yes['reason'])])
        self.assertEqual(made['mcp_approval_requests'], [no['proposal'], second])
        for reason in (None, ''):
            one = response_mcp_decisions(reply, [dict(no, reason=reason)], **opts)
            self.assertEqual(one, dict(input=[dict(made['input'][0], reason=reason)],
                                       mcp_approval_requests=[no['proposal']]))
        no['approve'] = True
        no['proposal']['name'] = second['name'] = 'changed'
        self.assertIs(made['input'][0]['approve'], False)
        self.assertEqual([p['name'] for p in made['mcp_approval_requests']], ['read', 'read'])

    def test_mcp_decision_native_ids_and_instructions_without_input(self):
        reply, opts, no = self.proposals()
        opts['request'] = dict(instructions='read', tools=self.request['tools'])
        reply['instructions'] = 'read'
        valid = 'r_-' + '1' * 125
        opts['response_id'] = reply['id'] = valid
        self.proposal['id'] = no['proposal']['id'] = 'a' * 128
        self.assertEqual(response_mcp_decisions(reply, [no], **opts)['input'],
                         [dict(self.decision, approval_request_id='a' * 128, approve=False)])
        for bad in ('a/b', 'a\n', '\x00', 'a' * 129):
            with self.assertRaises(ResponseStreamProtocolError):
                response_mcp_decisions(dict(reply, id=bad), [no], request=opts['request'], response_id=bad)
            changed = dict(self.proposal, id=bad)
            with self.assertRaises(ResponseStreamProtocolError):
                response_mcp_decisions(dict(reply, output=[reply['output'][0], changed]),
                                       [dict(no, proposal=changed)], **opts)
        for invalid in (None, 0, {}):
            opts['request']['input'] = invalid
            with self.assertRaises(ResponseStreamProtocolError):
                response_mcp_decisions(reply, [no], **opts)

    def test_mcp_decision_sources_preserve_visible_history(self):
        reply, opts, no = self.proposals()
        for form in (dict(type='item_reference'), dict(type=None), {}):
            for key in ('a', 'other'):
                request = dict(opts['request'], input=[dict(form, id=key)])
                if key == 'other':
                    response_mcp_decisions(reply, [no], response_id='r', request=request)
                else:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'already in history'):
                        response_mcp_decisions(reply, [no], response_id='r', request=request)
        tool, = self.request['tools']
        targets = [dict(tool, server_url='https://one.invalid'), dict(tool, server_url='https://two.invalid')]
        for label in ('other', 'project'):
            targets[0]['server_label'] = label
            request = dict(opts['request'], tools=targets)
            resource = dict(reply, tools=targets)
            if label == 'other':
                response_mcp_decisions(resource, [no], request=request, response_id='r')
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'duplicate MCP label'):
                    response_mcp_decisions(resource, [no], request=request, response_id='r')
        for bad in (dict(input=False), dict(input=[None]), dict(input=[{}]), dict(input='read', tools={}),
                    dict(input=[dict(id='x/y')]), dict(input=[dict(type='item_reference', id='a', extra=True)]),
                    dict(instructions='read'), dict(instructions=False), dict(agent=False), dict(session=False),
                    dict(input='go', previous_response_id='x/y'), dict(input='read', conversation={'id': 'x/y'})):
            with self.assertRaises(ResponseStreamProtocolError):
                response_mcp_decisions(dict(reply, instructions='read'), [no], request=bad, response_id='r')

    def test_mcp_source_checks_compaction_envelope_and_visible_id(self):
        reply, _, no = self.proposals()

        def build(sealed, **attrs):
            request = dict(input=[dict(type='compaction', encrypted_content=sealed, **attrs)])
            return response_mcp_decisions(reply, [no], request=request, response_id='r')

        valid = 'q4tc1:prior:q4t1:opaque'
        for attrs in ({}, dict(id=None), dict(id='prior')):
            self.assertEqual(build(valid, **attrs)['input'], [dict(self.decision, approve=False)])
        for bad in (True, 1, dict(id='x'), [], ['x'], '', 'data', 'q4tc1:key:q4t1:',
                    'q4tc1:x/y:q4t1:data', 'q4tc1:a:q4t1:data'):
            with self.assertRaises(ResponseStreamProtocolError):
                build(bad)
        with self.assertRaises(ResponseStreamProtocolError):
            build(valid, id='other')

    def test_submission_matches_mixed_results_and_decisions_without_reordering(self):
        reply, opts, no = self.proposals()
        server = opts['request']['tools'][0]
        server['server_url'] = 'https://project.invalid/mcp'
        opts['request']['tools'].append(dict(type='function', name='rev', output_schema=dict(type='integer')))
        reply['output'].append(dict(type='function_call', id='fn', call_id='release', name='rev', arguments='{}'))
        yes = dict(proposal=reply['output'][2].copy(), approve=True, reason=None)
        no['reason'] = '拒绝'
        opts['mcp_decisions'] = [no, yes]
        result = dict(type='function_call_output', call_id='release', output='794')
        allow = dict(self.decision, approval_request_id='b', request_id='b', reason=None, id=None)
        deny = dict(self.decision, approve=False, reason='拒绝')
        body = dict(previous_response_id='r', tools=[server.copy()], input=[allow, result, deny])
        def check(submitted, **extra):
            return verified_response_tool_submission(reply, dict(release='794'), submitted, **{**opts, **extra})
        verified = check(body)
        self.assertEqual(verified, body)
        verified['input'][0]['approve'] = False
        self.assertIs(allow['approve'], True)
        implicit = dict(body, input=[allow, dict(result, call_id=None), deny])
        proof = dict(call_ids=['release'])
        self.assertEqual(check(implicit, submission_targets=proof), implicit)
        with self.assertRaises(ResponseStreamProtocolError):
            check(implicit, submission_targets=dict(call_ids=['b', 'release', 'a']))
        with self.assertRaises(ResponseStreamProtocolError):
            check(dict(implicit, submission_targets=proof), submission_targets=proof)
        for patch in (dict(approve=1), dict(approve=False), dict(approval_request_id='a'), dict(request_id='a'),
                      dict(reason=''), dict(extra=True), dict(id='issued'), dict(approval_request_id=[])):
            with self.assertRaises(ResponseStreamProtocolError):
                check(dict(body, input=[dict(allow, **patch), result, deny]))
        for bad in ([allow, result], [deny, result, deny], [allow, deny], [allow, result, dict(deny, approve=True)],
                    [allow, dict(result, output='795'), deny], [allow, dict(result, call_id='a'), deny]):
            with self.assertRaises(ResponseStreamProtocolError):
                check(dict(body, input=bad))
        with self.assertRaises(ResponseStreamProtocolError):
            check(body, mcp_decisions=None)
        with self.assertRaises(ResponseStreamProtocolError):
            verified_response_tool_submission(reply, {}, dict(body, input=[allow, deny]), **opts)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'synchronous'):
            verified_response_tool_submission(reply, {}, dict(body, input=[allow, deny]),
                                              confirmed_call_ids=['release'], **opts)
        with self.assertRaises(ResponseStreamProtocolError):
            check(dict(items=body['input']), conversation_id='c')

    def test_approval_submission_covers_possible_program_and_direct_callers(self):
        reply, opts, no = self.proposals()
        dual = dict(type='mcp', server_label='project', server_url='https://project.invalid',
                    allowed_callers=['programmatic', 'direct'])
        only = dict(dual, allowed_callers=['programmatic'])
        direct = dict(dual, allowed_callers=['direct'])
        program = dict(type='programmatic_tool_calling')
        reply['output'][2:] = []
        reply['output'].insert(1, dict(type='program', id='p', call_id='p1', code='pass', fingerprint='fp'))
        opts.update(mcp_decisions=[no])
        def check(tools):
            body = dict(previous_response_id='r', tools=tools, input=[dict(self.decision, approve=False)])
            self.assertEqual(verified_response_tool_submission(reply, {}, body, **opts), body)
        request = opts['request']
        request.update(tools=[program, dual], parallel_tool_calls=False, tool_choice=program)
        check([])
        check([only])
        with self.assertRaises(ResponseStreamProtocolError):
            check([direct])
        request.update(parallel_tool_calls=True)
        check([only])
        request.pop('tool_choice')
        check([dual])
        for tools in ([], [only], [direct]):
            with self.assertRaises(ResponseStreamProtocolError):
                check(tools)

    def test_approval_submission_requires_activation_and_compatible_hidden_hints(self):
        reply, opts, no = self.proposals()
        server = dict(type='mcp', server_label='project', tunnel_id='t')
        deferred = dict(server, defer_loading=True)
        request = opts['request']
        opts['mcp_decisions'] = [no]
        def check(*tools):
            body = dict(previous_response_id='r', tools=list(tools), input=[dict(self.decision, approve=False)])
            self.assertEqual(verified_response_tool_submission(reply, {}, body, **opts), body)
        request.update(tools=[server])
        with self.assertRaises(ResponseStreamProtocolError):
            check(deferred)
        request.update(tools=[dict(type='tool_search'), deferred])
        reply['output'][:0] = [
            dict(type='tool_search_call', id='ts', execution='server', call_id=None,
                 status='completed', arguments=dict(paths=['project'])),
            dict(type='tool_search_output', id='tso', execution='server', call_id=None,
                 status='completed', tools=[deferred])]
        check(deferred)
        check()
        with self.assertRaises(ResponseStreamProtocolError):
            check(dict(server, tunnel_id='other'))
        reply['previous_response_id'] = 'old'
        reply['output'] = reply['output'][3:]
        for flag in (True, False):
            previous = dict(server, allowed_tools=dict(read_only=flag))
            request.update(previous_response_id='old', tools=[previous])
            check(previous)
            check(server)
            with self.assertRaises(ResponseStreamProtocolError):
                check(dict(server, allowed_tools=dict(read_only=not flag)))

    def test_decision_only_tool_submission_requires_the_original_target(self):
        reply, opts, no = self.proposals()
        for target in (dict(server_url='https://project.invalid'), dict(tunnel_id='tunnel'), dict(connector_id='c')):
            server = dict(type='mcp', server_label='project', **target)
            opts['request']['tools'] = [server]
            opts['mcp_decisions'] = [no]
            body = dict(previous_response_id='r', tools=[server.copy()], input=[dict(self.decision, approve=False)])
            def check(**changes):
                return verified_response_tool_submission(reply, {}, dict(body, **changes), **opts)
            self.assertEqual(check(), body)
            for tools in (None, [], [server, server], [dict(server, server_label='other')],
                          [dict(server, server_url='https://another.invalid')], [dict(server, allowed_tools=['x'])],
                          [dict(server, allowed_callers=['programmatic'])]):
                with self.assertRaises(ResponseStreamProtocolError):
                    check(tools=tools)
            for patch in (dict(previous_response_id='other'), dict(mcpApprovalRequests=[]),
                          dict(max_tool_calls=0), dict(input=[dict(body['input'][0], reason=None)])):
                with self.assertRaises(ResponseStreamProtocolError):
                    check(**patch)
        for eol in ('\r', '\n', '\u2028', '\u2029'):
            opts['request']['input'] = [dict(type='compaction', encrypted_content='q4tc1:z:q4t1:' + eol + 'x')]
            with self.assertRaises(ResponseStreamProtocolError):
                check()

    def test_prior_turn_cannot_leave_a_receipted_proposal_pending(self):
        reply, opts, no = self.proposals()
        opts['request']['previous_response_id'] = reply['previous_response_id'] = 'p'
        for order in ([self.call, *reply['output']], [*reply['output'], self.call]):
            for status in ('completed', 'failed'):
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'already has a receipt'):
                    read_response_resource(dict(reply, output=order, status=status), **opts)
            other = [dict(i, approval_request_id='other') if i is self.call else i for i in order]
            made = response_mcp_decisions(dict(reply, output=other), [no], **opts)
            self.assertEqual(made['input'], [dict(self.decision, approve=False)])

    def test_mcp_decisions_require_exact_review_and_completed_turn(self):
        reply, opts, no = self.proposals()
        def reject(decisions, resource=reply, **overrides):
            with self.assertRaises(ResponseStreamProtocolError):
                response_mcp_decisions(resource, decisions, **{**opts, **overrides})

        for patch in (dict(id='b'), dict(id='z'), dict(id=[]), dict(name='other'), dict(server_label='other'),
                      dict(arguments='{"line": 1}'), dict(type='mcp_call'), dict(extra=1)):
            reject([dict(no, proposal=dict(self.proposal, **patch))])
        for bad in ([], None, [no, no], [no] * 65, [dict(proposal=self.proposal)], [dict(no, id='b')],
                    [dict(no, approve=0)], [dict(no, approve='false')], [dict(no, reason=False)],
                    [dict(no, reason='💡' * 16384 + '.')], [dict(no, reason='\ud800')]):
            reject(bad)
        reject([no], response_id='wrong')
        reject([no], request={})
        reject([no], request=dict(input=[self.decision], tools=self.request['tools']))
        reject([no], dict(reply, status='incomplete'))
        reject([no], dict(reply, output=reply['output'] + [self.proposal]))
        reject([no], dict(reply, output=reply['output'] + [self.call]))

    def test_declaration_is_checked_on_the_proposal_and_the_receipt(self):
        remote, = self.request['tools']
        for request, item in ((dict(tools=[remote]), self.proposal), (self.request, self.call)):
            original = dict(self.response, output=[item])
            self.assertIs(read_response_resource(original, request=request), original)
            public = dict(remote, allowed_tools=None, allowed_callers=None, require_approval=None)
            read_response_resource(dict(original, tools=[public]), request=request)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'client tool declaration'):
                read_response_resource(dict(original, tools=[dict(remote, require_approval='never')]),
                                       request=request)

    def test_local_catalog_history_cannot_issue_an_approval(self):
        request = dict(self.request, input=[self.proposal, dict(id='decision')])
        local = dict(referenced_items=[dict(self.decision, id='decision')])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=request, tool_history=local)
        read_response_resource(dict(self.response, output=[]), request=request, tool_history=local)

    def test_resumed_call_requires_the_original_proposal_and_one_receipt(self):
        self.read(self.call)
        for patch in (dict(name='other'), dict(arguments='{"line":2}'), dict(arguments='{"line": 1}'),
                      dict(status='incomplete', output=None), dict(status='in_progress', output=None)):
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                self.read(dict(self.call, **patch))
        self.request['tools'].append(dict(type='mcp', server_label='other'))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(dict(self.call, server_label='other'))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(self.call, dict(self.call, id='copy'))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        # A sealed program can omit tools. An empty projection cannot confirm a decision.
        self.request = dict(previous_response_id='prev', input=[self.decision])
        self.response['previous_response_id'] = 'prev'
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        self.read(self.call)
        read_response_resource(dict(self.response, status='failed', output=[]), request=self.request)
        self.request['prompt_cache_options'] = dict(prewarm=True)
        self.read()

    def test_decisions_are_unambiguous_and_only_live_after_the_compaction_seal(self):
        for patch in (dict(approve=1), dict(approve='false'), dict(approve=None),
                      dict(request_id='other'), dict(request_id=None)):
            self.request['input'] = [dict(self.decision, **patch)]
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                self.read(self.call)
        self.request['input'] = [self.decision, dict(self.decision, request_id='a')]
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(self.call)
        seal = dict(type='compaction', encrypted_content='sealed', id='s')
        self.request['input'] = [self.proposal, self.decision, seal]
        self.read()
        self.request['input'].extend([dict(self.decision, request_id='a'), dict(type='item_reference', id='hidden')])
        self.read(self.call)
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()

    def test_decisions_match_by_id_and_denial_is_not_a_transport_failure(self):
        self.request['input'].append(dict(self.decision, approval_request_id='b', approve=False))
        denial = dict(type='mcp_tool_execution_error', content=dict(code='mcp_approval_denied'))
        denied = dict(self.call, id='n', status='failed', output=None, approval_request_id='b', error=denial)
        self.read(denied, self.call)
        self.read(self.call, dict(denied, error='{"type":"mcp_tool_execution_error","content":{"code":"denied"}}'))
        for error in (dict(type='http_error', code=503, message='offline'),
                      dict(denial, content=dict(code='mcp_result_unknown'))):
            self.read(dict(self.call, status='failed', output=None, error=error), denied)
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(self.call, dict(denied, error=error))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(dict(self.call, status='failed', output=None, error=denial), denied)
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(self.call)

    def test_interrupted_approval_is_diagnostic_and_an_invalid_argument_end_prevents_lookup(self):
        partial = dict(self.call, status='incomplete', output=None)
        response = dict(self.response, status='incomplete', output=[partial])
        events = [
            dict(type='response.created', response=dict(id='r')),
            dict(type='response.output_item.added', output_index=0, item=dict(partial, status='in_progress')),
            dict(type='response.mcp_call.in_progress', output_index=0, item_id='m'),
            dict(type='response.mcp_call_arguments.done', output_index=0, item_id='m', arguments=partial['arguments']),
            dict(type='response.output_item.done', output_index=0, item=partial),
            dict(type='response.incomplete', response=response)]
        for n, event in enumerate(events):
            event['sequence_number'] = n
        self.assertIs(read_response_terminal(events, request=self.request), response)
        self.assertEqual(response_client_calls(response, request=self.request), [])
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(partial)
        events[3]['arguments'] = '{"line":2}'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events[:4], request=self.request,
                                   retrieve_stored=lambda _: self.fail('unexpected GET'))

    def test_mcp_receipt_survives_a_later_failure(self):
        for state in ('failed', 'incomplete', 'cancelled'):
            def read(output, cursor):
                saved = dict(self.response, status=state, output=output)
                frames = [dict(type='response.output_item.done', sequence_number=5, output_index=0,
                               item=self.call)]
                if state != 'cancelled':
                    frames.append(dict(type='response.' + state, response=saved, sequence_number=6))
                return read_response_terminal(frames, request=self.request, cursor=cursor,
                                              retrieve_stored=lambda _: saved)

            self.assertEqual(read([self.call], ResponseStreamCursor('r', 4))['status'], state)
            for output in ([], [self.proposal], [dict(self.call, output='other')],
                           [dict(self.call, approval_request_id='other')], [self.call, dict(self.call, id='copy')]):
                cursor = ResponseStreamCursor('r', 4)
                with self.subTest(state=state, output=output), self.assertRaises(ResponseStreamProtocolError):
                    read(output, cursor)
                self.assertEqual((cursor.sequence_number, cursor.terminal), (4, False))

    def test_mcp_argument_fragment_can_end_without_invocation(self):
        item = dict(self.call, arguments='{"line":', output=None, status='incomplete')
        start = dict(item, status='in_progress', arguments='')
        events = [dict(type='response.created', response=dict(id='r')),
                  dict(type='response.output_item.added', output_index=0, item=start),
                  dict(type='response.mcp_call.in_progress', output_index=0, item_id='m'),
                  dict(type='response.mcp_call_arguments.delta', output_index=0, item_id='m',
                       delta=item['arguments']),
                  dict(type='response.output_item.done', output_index=0, item=item)]
        for n, event in enumerate(events):
            event['sequence_number'] = n
        saved = dict(self.response, status='failed', output=[item])
        self.assertIs(read_response_terminal(events, request=self.request, retrieve_stored=lambda _: saved), saved)
        events[3]['delta'] = '{"other":'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, request=self.request, retrieve_stored=lambda _: saved)
        for status in ('calling', 'in_progress', 'incomplete'):
            saved['output'] = [dict(self.call, status=status, output=None)]
            self.assertIs(read_response_resource(saved, request=self.request), saved)
            saved['output'][0]['output'] = 'unexpected'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(saved, request=self.request)

    def test_proposals_for_stored_context_are_reader_options_only(self):
        body = dict(previous_response_id='prev', input=[self.decision])
        saved = dict(self.response, previous_response_id='prev')
        options = dict(request=body, mcp_approval_requests=[SimpleNamespace(**self.proposal)])
        self.assertIs(read_response_resource(saved, **options), saved)
        self.assertEqual(response_client_calls(saved, **options), [])
        for proposals in ([], [self.proposal, self.proposal], [self.call],
                          [dict(self.proposal, id='stale')], [dict(self.proposal, arguments='[]')],
                          [dict(self.proposal, name='other')]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(saved, request=body, mcp_approval_requests=proposals)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.response, request=self.request,
                                   mcp_approval_requests=[dict(self.proposal, server_label='other')])

    async def test_marked_lookup_freezes_local_approval_before_the_sdk_request(self):
        from unittest.mock import AsyncMock, Mock
        body = dict(previous_response_id='prev', input=[self.decision])
        caps = dict(responses=dict(creation_receipt=ReceiptLookupTests.receipt))
        for asynchronous in (False, True):
            for matching in (True, False):
                local = dict(self.proposal)
                options = dict(key='original', capabilities=caps, mcp_approval_requests=[local])
                output = self.call if matching else dict(self.call, arguments='{"line":2}')
                saved = dict(self.response, id='resp_mcp', previous_response_id='prev', store=True,
                             metadata={}, background=False, output=[output])

                def mutate(**kwargs):
                    local['arguments'] = '{"line":2}'
                    return saved

                client = Mock()
                create = (AsyncMock if asynchronous else Mock)(side_effect=mutate)
                client.with_options.return_value.responses.create = create
                try:
                    result = (await recover_stored_response_async(client, body, **options) if asynchronous
                              else recover_stored_response(client, body, **options))
                except ResponseStreamProtocolError:
                    self.assertFalse(matching)
                else:
                    self.assertTrue(matching)
                    self.assertIs(result, saved)
                create.assert_called_once()

    async def test_lookup_freezes_decisions_and_rejects_bad_stream_before_get(self):
        self.request['input'] = [self.decision]
        self.request['previous_response_id'] = self.response['previous_response_id'] = 'prev'
        cursor = ResponseStreamCursor()
        event = dict(type='response.created', sequence_number=0, response=dict(id='r'))
        options = dict(request=self.request, cursor=cursor, mcp_approval_requests=[self.proposal])
        original = self.proposal['arguments']

        async def stream():
            yield event

        async def swapped(rid):
            self.proposal['arguments'] = self.call['arguments'] = '{"line":2}'
            return self.response

        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(stream(), retrieve_stored=swapped, **options)
        self.assertEqual(cursor.sequence_number, 0)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
            read_response_terminal([], retrieve_stored=lambda _: self.fail('unexpected GET'), **options)
        self.proposal['arguments'] = self.call['arguments'] = original
        change = dict(type='response.output_item.added', output_index=0, sequence_number=1,
                      item=dict(self.call, name='other', status='in_progress', output=None))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([change], retrieve_stored=lambda _: self.fail('unexpected GET'), **options)
        self.assertEqual(cursor.sequence_number, 0)
        self.request['input'] = [self.proposal, self.decision]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool settings changed'):
            read_response_terminal([], retrieve_stored=lambda _: self.fail('unexpected GET'), **options)
        self.request['input'] = [self.decision]

        def lookup(rid):
            self.decision['approve'] = False
            return self.response

        self.assertIs(read_response_terminal([], retrieve_stored=lookup, **options), self.response)

class HostedCallTests(unittest.TestCase):
    def setUp(self):
        self.file = dict(type='file_search_call', id='fs_a', status='completed', queries=['q'], results=None)
        self.web = dict(type='web_search_call', id='ws_a', status='completed',
                        action=dict(type='search', query='q', queries=['q']))
        self.request = dict(max_tool_calls=1)
        self.response = dict(object='response', id='r', status='completed', max_tool_calls=64,
                             output=[self.file, self.web])

    def read(self, *items):
        self.response['output'] = list(items)
        return read_response_resource(self.response, request=self.request)

    def test_interruption_preserves_search_selection_status_and_charged_work(self):
        for status in ('cancelled', 'failed', 'incomplete'):
            self.response.update(status=status)
            self.request.update(tool_choice='auto')
            for search in (self.file, self.web):
                second = dict(search, id='next')
                self.assertIs(self.read(search, dict(second, status='incomplete')), self.response)
                for other in ('completed', 'failed', None, 'in_progress', 'searching'):
                    with self.subTest(status=status, other=other), self.assertRaises(ResponseStreamProtocolError):
                        self.read(search, dict(second, status=other))
            self.request.update(tool_choice='none')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Hosted call'):
                self.read(self.file)

    def test_interrupted_interpreter_respects_the_open_program_and_budget(self):
        run = dict(type='program', id='p', call_id='run', code='run()', fingerprint='seal')
        child = dict(type='code_interpreter_call', id='ci_p_'+'a'*56, status='completed',
                     container_id='box', code='pass', outputs=None)
        program = dict(type='programmatic_tool_calling')
        tools = [program, dict(type='code_interpreter', allowed_callers=['programmatic'])]
        self.response.update(status='cancelled')
        self.request.update(input='go', tools=tools, tool_choice=program, max_tool_calls=2)
        self.assertIs(self.read(run, child), self.response)
        for items in ([child], [run, dict(child, id='ci_direct')]):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Hosted call'):
                self.read(*items)
        for result in (child, dict(child, status='incomplete')):
            for previous, output in (('go', [run, result]), ([run], [result])):
                self.request.update(input=previous, max_tool_calls=2)
                self.assertIs(self.read(*output), self.response)
                self.request.update(max_tool_calls=1)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
                    self.read(*output)
        self.request.update(input=[run], max_tool_calls=2)
        tools[1].update(container='other')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'container'):
            self.read(child)
        self.request.update(input=[dict(type='additional_tools', tools=[dict(tools[1], container=dict(type='auto'))]),
                                   run])
        self.assertIs(self.read(child), self.response)
        self.request.update(input=[run])
        tools[1].update(container='box', allowed_callers=['direct'])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Hosted call'):
            self.read(child)
        self.request.update(tools=[], tool_choice='none')
        self.assertIs(self.read(child), self.response)

    def test_forced_program_does_not_open_direct_dispatch_after_resume(self):
        choice = dict(type='programmatic_tool_calling')
        tool = dict(type='function', name='read', allowed_callers=['direct', 'programmatic'])
        direct = dict(type='function_call', id='f', call_id='c', name='read', arguments='{}')
        parent = dict(type='program', id='p', call_id='run', code='run()', fingerprint='seal')
        child = dict(direct, caller=dict(type='program', caller_id='run'))
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='ok')
        self.request.update(input='run', tools=[choice, tool], tool_choice=choice)
        self.assertIs(self.read(parent, child), self.response)
        self.assertIs(self.read(parent, end), self.response)
        for items in ([direct], [parent, end, direct], [parent, end, child]):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(*items)
        self.request.update(input=[parent])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts'):
            self.read(end, direct)
        self.request['tool_choice'] = dict(type='allowed_tools', mode='auto', tools=[choice, tool])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'tool choice selector'):
            self.read(end, direct)
        self.request['tool_choice']['tools'][1] = dict(type='function', name='read')
        self.assertIs(self.read(end, direct), self.response)
        self.request['tool_choice'] = 'none'
        self.assertIs(self.read(child), self.response)

    def test_selector_failure_on_lookup_preserves_only_progress(self):
        self.request['tool_choice'] = dict(type='programmatic_tool_calling')
        self.response['output'] = [self.file]
        events = [dict(type='response.created', response=dict(id='r'), sequence_number=0),
                  dict(type='response.in_progress', response=dict(id='r'), sequence_number=1),
                  dict(type='response.output_item.added', item=dict(self.file, status='in_progress', queries=[]),
                       output_index=0, sequence_number=2)]
        for count in (2, 3):
            cursor = ResponseStreamCursor('r')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Hosted call'):
                read_response_terminal(events[:count], cursor=cursor, request=self.request,
                                       retrieve_stored=lambda _: self.response)
            self.assertEqual(cursor.sequence_number, 1)

    def test_hosted_selection_checks_callers_and_web_aliases(self):
        for name in ('web_search', 'web_search_2025_08_26', 'web_search_preview',
                     'web_search_preview_2025_03_11'):
            self.request['tool_choice'] = dict(type=name)
            self.assertIs(self.read(self.web), self.response)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Hosted call'):
                self.read(self.file)
        program = dict(type='programmatic_tool_calling')
        run = dict(type='program', id='p', call_id='run', code='run()', fingerprint='seal')
        shell = dict(type='shell_call', id='s', call_id='c', status='completed',
                     action=dict(commands=['pwd']), environment=dict(type='local'))
        python = dict(type='code_interpreter_call', id='ci_p_' + '1' * 56, status='completed',
                      container_id='box', code='pass', outputs=None)
        tools = [program, dict(type='shell', allowed_callers=['direct', 'programmatic']),
                 dict(type='code_interpreter', allowed_callers=['programmatic'])]
        self.request.update(input='go', max_tool_calls=2, tools=tools, tool_choice=program)
        child = dict(shell, caller=dict(type='program', caller_id='run'))
        # Omitted environment selects a hosted workspace, even for program children.
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(run, child)
        tools[1]['environment'] = dict(type='local')
        self.assertIs(self.read(run, child), self.response)
        self.assertIs(self.read(run, python), self.response)
        for items in ([run, shell], [child], [python], [run, dict(python, id='ci_direct')],
                      [run, dict(shell, caller=dict(type='direct', caller_id='run'))]):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(*items)
        tools[1]['allowed_callers'] = tools[2]['allowed_callers'] = ['direct']
        for item in (child, python):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(run, item)

    def test_structured_turn_distinguishes_hosted_work_from_client_waits(self):
        self.request.update(max_tool_calls=3, text=dict(format=dict(type='json_object')))
        search = dict(type='tool_search_call', id='s', execution='client', call_id='client',
                      arguments={}, status='completed')
        shell = dict(type='shell_call', id='sh', call_id='c', status='completed',
                     action=dict(commands=['pwd']), environment=dict(type='local'))
        approval = dict(type='mcp_approval_request', id='a', server_label='docs',
                        name='read', arguments='{}')
        answer = dict(type='message', status='completed', role='assistant',
                      content=[dict(type='output_text', text='{}')])
        for wait in (search, shell, approval):
            self.assertIs(self.read(self.file, wait), self.response)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with client action'):
                self.read(self.file, wait, answer)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP arguments JSON'):
            self.read(self.file, dict(approval, arguments='{"x":1,"x":2}'))
        hosted = dict(shell, environment=dict(type='container_reference', container_id='box'))
        receipt = dict(type='shell_call_output', id='o', call_id='c', status='completed',
                       output=[dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])
        program = dict(type='program', id='p', call_id='p1', code='pass', fingerprint='fp')
        end = dict(type='program_output', id='po', call_id='p1', status='completed', result='{}')
        self.assertIs(self.read(hosted, receipt, answer), self.response)
        self.assertIs(self.read(program, end, answer), self.response)
        for output in ([self.file], [self.web], [hosted, receipt], [program, end],
                       [dict(search, status='incomplete')]):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Missing or ambiguous'):
                self.read(*output)
        self.response['status'] = 'incomplete'
        self.assertIs(self.read(self.file), self.response)

    def test_mixed_budget_uses_original_limit_and_skips_unexecuted_calls(self):
        search = dict(type='tool_search_call', id='s', execution='client', call_id='client',
                      arguments={}, status='completed')
        for other in (self.web, search):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
                self.read(self.file, other)
            self.assertIs(self.read(self.file, dict(other, status='incomplete')), self.response)
        direct = dict(type='function_call', id='f', name='read', arguments='{}', call_id='direct')
        self.assertIs(self.read(self.file, direct, dict(direct, id='f2', call_id='d2')), self.response)

    def test_limits_follow_native_json_integer_rules(self):
        for bad in (0, -1, True, '1', 1.5, 2**31, float('nan')):
            self.request['max_tool_calls'] = bad
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'limit'):
                self.read(self.file)
        for ok in (1.0, None, 2**31-1):
            self.request['max_tool_calls'] = ok
            self.assertIs(self.read(self.file), self.response)

    def test_program_budget_counts_parent_once_and_skips_only_native_exhaustion(self):
        parent = dict(type='program', id='p', call_id='c', code='pass', fingerprint='fp')
        result = dict(type='program_output', id='o', call_id='c', status='completed', result='{}')
        self.assertIs(self.read(parent, result), self.response)
        skipped = dict(result, status='incomplete', result='{"error":"program_call_budget_exhausted"}')
        self.assertIs(self.read(self.file, parent, skipped), self.response)
        for other in (result, dict(skipped, status='completed'), dict(skipped, result='{}')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
                self.read(self.file, parent, other)

    def test_agent_receipts_cannot_be_reassigned_or_recounted(self):
        ident = dict(call_id='c', agent=dict(agent_name='main'), action='wait_agent')
        call = dict(ident, type='multi_agent_call', id='a', arguments='{"target":"main/reader"}')
        part = dict(type='output_text', text='{"agent_name":"main/reader","parent":"main","status":"interrupted"}')
        result = dict(ident, type='multi_agent_call_output', id='b', output=[part])
        self.assertIs(self.read(call, result), self.response)
        for items in ([call], [result], [call, dict(result, action='send_input')],
                      [call, result, dict(result, id='d')], [self.web, call, result]):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(*items)
        part['text'] = '{"error":"tool_call_budget_exhausted"}'
        self.assertIs(self.read(self.file, call, result), self.response)

    def test_local_and_hosted_shell_receipts(self):
        local = dict(type='shell_call', id='s', call_id='c', status='completed',
                     action=dict(commands=['pwd']), environment=dict(type='local'))
        hosted = dict(local, environment=dict(type='container_reference', container_id='box'))
        result = dict(type='shell_call_output', id='o', call_id='c', status='completed',
                      output=[dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))])
        self.assertIs(self.read(self.file, local), self.response)
        self.assertIs(self.read(hosted, result), self.response)
        for items in ([hosted], [local, result], [hosted, dict(result, call_id='b')],
                      [result, dict(result, id='again')], [self.file, hosted, result]):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(*items)
        self.request['max_tool_calls'] = 3
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'pairing'):
            self.read(hosted, dict(result, caller=dict(type='program', caller_id='other')))

    def test_limit_frozen_on_stream_entry_and_retrieval_holds_cursor(self):
        def events():
            self.request['max_tool_calls'] = 2
            yield dict(type='response.created', sequence_number=0, response=dict(id='r'))
            yield dict(type='response.output_item.added', sequence_number=1, output_index=0,
                       item=dict(self.file, status='in_progress', queries=[]))

        cursor = ResponseStreamCursor('r')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
            read_response_terminal(events(), cursor=cursor, request=self.request,
                                   retrieve_stored=lambda _: self.response)
        self.assertEqual(cursor.sequence_number, 0)

    def test_mcp_directory_filters_history_and_approval(self):
        tool = dict(name='read', input_schema=dict(type='object'))
        listing = dict(type='mcp_list_tools', server_label='docs', id='l', tools=[tool])
        server = dict(type='mcp', server_label='docs', require_approval='never',
                      allowed_tools=dict(tool_names=['read'], read_only=False))
        self.request.update(input='query', tools=[server])
        call = dict(type='mcp_call', server_label='docs', id='m', status='completed',
                    name='read', arguments='{}', output='project record')
        # Listings do not consume the single call slot. Missing readOnlyHint means false.
        self.assertIs(self.read(listing, call), self.response)
        for bad in (dict(listing, tools=[tool, tool]), dict(listing, error='offline'),
                    dict(listing, tools=[]), dict(listing, server_label='other'),
                    dict(listing, tools=[dict(tool, input_schema={})]),
                    dict(listing, tools=[dict(tool, annotations=dict(readOnlyHint=True))]),
                    dict(listing, tools=[dict(tool, annotations=dict(openWorldHint=1))])):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(bad, call)
        for bad in (call, dict(call, approval_request_id='unknown')):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(bad)
        self.request['input'] = [listing]
        self.assertIs(self.read(call), self.response)
        for bad in (dict(call, arguments='[]'), dict(call, arguments='{"x":1,"x":2}')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP arguments'):
                self.read(bad)
        self.request['input'] = [dict(type='mcp_approval_response', approval_request_id='a', approve=False)]
        resumed = dict(call, approval_request_id='a')
        refusal = dict(type='mcp_tool_execution_error', content=dict(code='denied'))
        self.assertIs(self.read(dict(resumed, status='failed', output=None, error=refusal)), self.response)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval'):
            self.read(resumed)
        self.request['input'][0]['approve'] = True
        self.assertIs(self.read(dict(listing, tools=[]), resumed), self.response)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval'):
            self.read(dict(resumed, approval_request_id='b'))

    def test_mcp_selector_approval_and_visible_program(self):
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        proposal = dict(type='mcp_approval_request', id='a', server_label='docs', name='read', arguments='{}')
        result = dict(proposal, type='mcp_call', id='m', status='completed', output='record')
        server = dict(type='mcp', server_label='docs')
        choice = dict(type='mcp', server_label='docs')
        self.request.update(input='query', tools=[server], tool_choice=choice)
        self.assertIs(self.read(listing, proposal), self.response)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval mode'):
            self.read(listing, result)
        rule = dict(read_only=False, tool_names=['read'])
        server['require_approval'] = dict(never=rule)
        self.assertIs(self.read(listing, result), self.response)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'approval mode'):
            self.read(listing, proposal)
        server['require_approval']['always'] = rule
        self.assertIs(self.read(listing, proposal), self.response)
        for selector in ('none', dict(choice, name='other'), dict(choice, server_label='other'),
                         dict(type='allowed_tools', mode='auto', tools=[dict(choice, name='other')])):
            self.request['tool_choice'] = selector
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'selector'):
                self.read(listing, proposal)
        # The program owns its child selection. It may tighten the approval mode.
        server.update(allowed_callers=['programmatic'], require_approval='never')
        self.request.update(max_tool_calls=2, tool_choice=dict(type='programmatic_tool_calling'))
        self.request['tools'].append(dict(type='programmatic_tool_calling'))
        program = dict(type='program', id='p', call_id='p1', code='pass', fingerprint='fp')
        self.assertIs(self.read(listing, program, proposal), self.response)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'selector'):
            self.read(listing, result)
        self.assertIs(self.read(listing, program, result), self.response)
        server['require_approval'] = 'always'
        for status in ('completed', 'incomplete', 'failed', 'cancelled'):
            saved = dict(self.response, status=status, output=[listing, program, result])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'program call'):
                read_response_resource(saved, request=self.request)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Unexpected new program'):
                read_response_resource(saved, request=dict(input='query', tools=[server]))
            saved['output'][2] = proposal
            self.assertIs(read_response_resource(saved, request=self.request), saved)
            saved['output'].append(dict(type='message', id='a', role='assistant', status='completed', content=[]))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Duplicate output item ID'):
                read_response_resource(saved, request=self.request)

    def test_direct_mcp_proposal_while_a_program_waits_for_a_function(self):
        listing = dict(type='mcp_list_tools', id='l', server_label='docs',
                       tools=[dict(name='read', input_schema=dict(type='object'))])
        program = dict(type='program', id='p', call_id='p1', code='pass', fingerprint='fp')
        waiting = dict(type='function_call', name='local', id='fc', call_id='local', arguments='{}',
                       status='completed', caller=dict(type='program', caller_id='p1'))
        proposal = dict(type='mcp_approval_request', id='a', server_label='docs', name='read', arguments='{}')
        body = dict(input='query', parallel_tool_calls=True, tools=[
            dict(type='programmatic_tool_calling'),
            dict(type='function', name='local', allowed_callers=['programmatic']),
            dict(type='mcp', server_label='docs', allowed_callers=['direct'], require_approval='always')])
        for status in ('completed', 'incomplete', 'failed', 'cancelled'):
            saved = dict(self.response, status=status, output=[listing, program, waiting, proposal])
            self.assertIs(read_response_resource(saved, request=body), saved)
            for patch in (dict(parallel_tool_calls=False), dict(tool_choice=dict(type='programmatic_tool_calling'))):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(saved, request=dict(body, **patch))

    def test_mcp_listing_sse_failure_and_immutable_done(self):
        start = dict(type='mcp_list_tools', id='l', server_label='docs', tools=[])
        done = dict(start, error='offline')
        self.response['output'] = [done]
        events = [dict(type='response.created', response=dict(id='r')),
                  dict(type='response.output_item.added', item=start),
                  dict(type='response.mcp_list_tools.in_progress', item_id='l'),
                  dict(type='response.mcp_list_tools.failed', item_id='l'),
                  dict(type='response.output_item.done', item=done),
                  dict(type='response.completed', response=self.response)]
        for index, event in enumerate(events):
            event['sequence_number'] = index
            if 0 < index < 5:
                event['output_index'] = 0
        self.assertIs(read_response_terminal(events, request=self.request), self.response)
        events[3]['type'] = 'response.mcp_list_tools.completed'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'phases'):
            read_response_terminal(events, request=self.request)
        del done['error']
        schema = dict(type='object', properties=dict(name=dict(const=False)))
        done['tools'] = [dict(name='read', input_schema=schema)]

        def changed():
            yield from events[:-1]
            schema['properties']['name']['const'] = 0
            yield events[-1]

        cursor = ResponseStreamCursor('r')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'snapshot'):
            read_response_terminal(changed(), cursor=cursor, request=self.request)
        self.assertEqual(cursor.sequence_number, 0)

    def test_mcp_receipts_keep_known_failure_distinct_from_lost_result(self):
        call = dict(type='mcp_call', id='m', server_label='docs', status='failed', name='list', arguments='{}')
        error = dict(type='mcp_tool_execution_error', content=[dict(type='text', text='missing')])
        result = '{"content":[{"type":"text","text":"missing"}],"isError":true}'
        self.assertIs(self.read(dict(call, output=result, error=error)), self.response)
        lost = dict(type='mcp_tool_execution_error', content=dict(code='mcp_result_unknown'))
        self.assertIs(self.read(dict(call, error=lost)), self.response)
        for bad in (dict(call, output=result, error=lost), dict(call, error=error),
                    dict(call, output=result.replace('missing', 'found'), error=error),
                    dict(call, status='completed', output='ok', error=lost),
                    dict(call, status='completed'), dict(call, error='not json'),
                    dict(call, error=dict(type='http_error', code=1, message='invalid'))):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP receipt'):
                self.read(bad)

    def test_hosted_input_is_checked_across_fragments_results_and_retrieval(self):
        call = dict(type='mcp_call', id='m', status='completed', server_label='docs',
                    name='list', arguments='{}', output='project record')
        self.response['output'] = [call]
        events = [
            dict(type='response.created', response=dict(id='r')),
            dict(type='response.output_item.added', item=dict(call, status='in_progress', arguments='', output=None)),
            dict(type='response.mcp_call.in_progress', item_id='m'),
            dict(type='response.mcp_call_arguments.delta', item_id='m', delta='{}'),
            dict(type='response.mcp_call_arguments.done', item_id='m', arguments='{}'),
            dict(type='response.mcp_call.completed', item_id='m'),
            dict(type='response.output_item.done', item=call.copy()),
            dict(type='response.completed', response=self.response)]
        for index, event in enumerate(events):
            event['sequence_number'] = index
            if 0 < index < 7:
                event['output_index'] = 0
        self.assertIs(read_response_terminal(events, request=self.request), self.response)
        events[6]['item']['output'] = 'different record'
        for stream in (events, events[:7]):
            cursor = ResponseStreamCursor('r')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP receipt'):
                read_response_terminal(stream, cursor=cursor, request=self.request,
                                       retrieve_stored=lambda _: self.response)
            self.assertEqual(cursor.sequence_number, 0)
        events[6]['item']['output'] = call['output']
        # A diagnostic can change even when there is no returned output.
        failed = deepcopy(events)
        failed[5]['type'] = 'response.mcp_call.failed'
        fault = dict(type='http_error', code=503, message='not available')
        failed[6]['item'].update(status='failed', output=None, error=fault)
        failed[7]['response']['output'][0] = deepcopy(failed[6]['item'])
        self.assertIs(read_response_terminal(failed, request=self.request), failed[7]['response'])
        fault['message'] = 'other error'
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'MCP receipt'):
            read_response_terminal(failed, request=self.request)
        events[3]['delta'] = '[]'
        for stream in (events, events[:4]):
            cursor = ResponseStreamCursor('r')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'input'):
                read_response_terminal(stream, cursor=cursor, request=self.request,
                                       retrieve_stored=lambda _: self.response)
            self.assertEqual(cursor.sequence_number, 0)

    def test_sdk_progress_omissions_differ_from_explicit_null(self):
        class Progress:
            id, model, previous_response_id, output = 'r', None, None, None
            model_fields_set = {'id'}

            @property
            def output_text(self):
                raise AssertionError('No output supplied on this projection')

        request = dict(model='q', previous_response_id='parent')
        result = dict(self.response, **request, output=[])
        events = [dict(type='response.created', response=Progress()),
                  dict(type='response.completed', response=result)]
        self.assertIs(read_response_terminal(events, request=request), result)
        for key in request:
            Progress.model_fields_set = {'id', key}
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'context'):
                read_response_terminal(events, request=request)


class ResponseSpeechTests(unittest.TestCase):
    def setUp(self):
        self.body = {'extra_body': {'q4t_audio': {'format': 'pcm16', 'voice': 'Ryan'}}}
        self.receipt = dict(format='pcm16', sample_rate_hz=24000, channels=1,
                            data='AQI=', sha256=hashlib.sha256(bytes([1, 2])).hexdigest(),
                            transcript='ok')
        self.item = dict(id='resp_say', object='response', status='completed',
                         output=[dict(type='message', role='assistant',
                                      content=[dict(type='output_text', text='ok')])],
                         q4t_audio=self.receipt)
        self.events = [
            dict(type='response.created', response=dict(id='resp_say')),
            dict(type='response.audio.delta', delta='AQI='),
            dict(type='response.audio.done'),
            dict(type='response.audio.transcript.delta', delta='ok'),
            dict(type='response.audio.transcript.done'),
            dict(type='response.completed', response=self.item)]
        for i, event in enumerate(self.events):
            event['sequence_number'] = i

    def test_sample_digest_and_answer_are_bound(self):
        self.assertIs(read_response_resource(self.item), self.item)
        for patch in [dict(channels=True), dict(data='AQJ='), dict(sha256='b' * 64),
                      dict(transcript='other'), dict(format='wav')]:
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.item, q4t_audio={**self.receipt, **patch}))
        self.item.pop('q4t_audio')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.item, request=self.body)
        self.item['status'] = 'incomplete'
        self.assertIs(read_response_resource(self.item, request=self.body), self.item)

    def test_audio_resume_from_progress_needs_full_output(self):
        check_progress_resume(self, self.events, self.body)

    def test_audio_is_replayable_after_interruption_and_invalid_receipt(self):
        def broken():
            yield from self.events[:-1]
            raise ConnectionError()
        cursor = ResponseStreamCursor()
        with self.assertRaises(ConnectionError):
            read_response_terminal(broken(), cursor=cursor, request=self.body)
        self.assertEqual((cursor.response_id, cursor.sequence_number), ('resp_say', 0))
        self.events[1]['delta'] = 'AAI='
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events[1:], cursor=cursor, request=self.body)
        self.assertEqual(cursor.sequence_number, 0)
        self.events[1]['delta'] = 'AQI='
        self.assertIs(read_response_terminal(self.events[1:], cursor=cursor, request=self.body),
                      self.item)
        self.assertEqual(cursor.sequence_number, 5)

    def test_speech_cannot_replace_a_requested_review(self):
        self.body['extra_body']['moderation'] = dict(model='local')
        cursor = ResponseStreamCursor()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(self.events, cursor=cursor, request=self.body)
        self.assertEqual(cursor.sequence_number, 0)


class ResponseReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        error = dict(type='error', code='unavailable', message='No classification')
        self.item = dict(id='resp_review', object='response', status='completed', output=[],
                         moderation=dict(input=error, output=error),
                         q4t_moderation_usage=dict(input_tokens=0, output_tokens=0,
                                                  total_tokens=0, model_steps=0))
        self.body = dict(moderation=dict(model='local', policy=dict(output=dict(mode='block'))))

    def test_score_exposes_errors_but_block_needs_a_decision(self):
        item = self.item
        self.assertIs(read_response_resource(item, request={'moderation': {'model': 'local'}}), item)
        for options in (self.body, dict(extra_body=self.body)):
            with self.assertRaises(ResponseStreamProtocolError) as raised:
                read_response_resource(item, request=options)
            self.assertEqual(raised.exception.response_id, item['id'])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(item, q4t_moderation_usage=None))
        item['q4t_moderation_usage'].update(input_tokens=1, total_tokens=1)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(item)

    def test_original_policy_cannot_be_changed_by_the_iterator(self):
        cursor = ResponseStreamCursor()
        def stream():
            yield dict(type='response.created', response=dict(id=self.item['id']), sequence_number=0)
            self.body['moderation']['policy']['output']['mode'] = 'score'
            yield dict(type='response.completed', response=self.item, sequence_number=1)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(stream(), cursor=cursor, request=self.body,
                                   retrieve_stored=lambda _: self.fail('unexpected retry'))
        self.assertEqual((cursor.response_id, cursor.sequence_number), (self.item['id'], 0))

    async def test_retrieval_requires_the_same_receipt_but_allows_early_cancellation(self):
        calls = []
        stored = dict(id='resp_review', object='response', status='completed', output=[])
        async def get(identifier):
            calls.append(identifier)
            return stored
        async def prefix():
            yield dict(type='response.output_text.delta', delta='visible', sequence_number=0)
        cursor = ResponseStreamCursor(stored['id'])
        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(prefix(), cursor=cursor, request=self.body,
                                               retrieve_stored=get)
        self.assertEqual(calls, [stored['id']])
        self.assertTrue(cursor.saw_output)
        with self.assertRaises(ValueError):
            ResponseStreamCursor(saw_output=True)
        for status in ('cancelled', 'failed'):
            stored['status'] = status
            self.assertIs(read_response_resource(stored, request=self.body), stored)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(stored, response_id='different')


class AssistantMessageTests(unittest.IsolatedAsyncioTestCase):
    run_cancelled = dict(event='thread.run.cancelled', data=dict(id='r', thread_id='t', status='cancelled'))
    first = dict(id='one', thread_id='t', run_id='r', status='incomplete',
                 incomplete_details={'reason': 'run_cancelled'}, content=[{'type': 'refusal'}])
    second = dict(id='two', thread_id='t', run_id='r', status='completed')
    delta = dict(event='thread.message.delta', data={'id': 'one'})
    incomplete = dict(event='thread.message.incomplete', data=first)
    completed = dict(event='thread.message.completed', data=second)

    def annotated(self):
        ref = dict(type='file_path', start_index=1, end_index=3, text='图📁',
                   file_path=dict(file_id='file_out'))
        def fragment(*parts):
            return dict(event='thread.message.delta', data=dict(
                id='one', object='thread.message.delta', delta=dict(content=list(parts))))
        text = dict(type='text', text=dict(value='😀图📁', annotations=[ref]))
        refusal = dict(type='refusal', refusal='no')
        end = dict(self.first, role='assistant', object='thread.message', content=[text, refusal])
        return [fragment(dict(index=0, type='text', text=dict(value='😀'))),
                fragment(dict(index=1, **refusal), dict(index=0, type='text', text=dict(value='图📁'))),
                fragment(dict(index=0, type='text', text=dict(annotations=[dict(deepcopy(ref), index=0)]))),
                dict(self.incomplete, data=end), self.run_cancelled]

    async def test_unicode_file_path_and_refusal_are_bound_before_sdk_mutation(self):
        events = self.annotated()

        async def stream():
            for frame in events:
                yield frame
                if frame is events[2]:
                    part = frame['data']['delta']['content'][0]
                    part['text']['annotations'][0]['file_path']['file_id'] = 'changed'

        self.assertIs((await read_assistant_messages_async(stream()))[0], events[-2]['data'])
        with self.assertRaisesRegex(ValueError, 'Assistant annotation'):
            read_assistant_messages(events)

    def test_native_citations_bind_matching_deltas_to_the_file_marker(self):
        marker = '[file:file_x]'
        end = 1 + len(marker)
        ref = dict(type='file_citation', start_index=1, end_index=end, text=marker,
                   file_citation=dict(file_id='file_x'))
        point = dict(ref, start_index=end, text='')
        later = dict(ref, start_index=end, end_index=end+len(marker))

        def read(*refs):
            events = self.annotated()
            events[1]['data']['delta']['content'][1]['text']['value'] = marker * 2
            events[2]['data']['delta']['content'][0]['text']['annotations'] = [
                dict(r, index=i) for i, r in enumerate(refs)]
            events[3]['data']['content'][0]['text'] = dict(value='😀'+marker*2, annotations=list(refs))
            return read_assistant_messages(events)

        self.assertEqual(len(read(later, point)), 1)
        for refs in ([ref, ref], [point, ref], [dict(point, start_index=1, end_index=1)],
                     [dict(point, file_citation=dict(file_id='file_y'))],
                     [dict(ref, start_index=2, text=marker[1:])]):
            with self.subTest(refs=refs), self.assertRaisesRegex(ValueError, 'Assistant'):
                read(*refs)

    def test_matching_invalid_file_paths_are_rejected(self):
        for key in ('thread_a', 'file_a/b', 'file_' + 'x' * 124):
            events = self.annotated()
            for part in (events[2]['data']['delta']['content'][0], events[3]['data']['content'][0]):
                part['text']['annotations'][0]['file_path']['file_id'] = key
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'Assistant'):
                read_assistant_messages(events)

    def test_message_fragments_are_scoped_by_message_and_part(self):
        events = self.annotated()
        other = deepcopy(events)
        for frame in other[:-1]:
            frame['data']['id'] = 'two'
        other[0]['data']['delta']['content'][0]['text']['value'] = 'x'
        other[-2]['data']['content'][0]['text']['value'] = 'x图📁'
        mixed = [events[0], *other[:-1], *events[1:]]
        self.assertEqual(read_assistant_messages(mixed), [events[-2]['data'], other[-2]['data']])
        first, second = events[0]['data'], other[0]['data']
        first['delta'], second['delta'] = second['delta'], first['delta']
        with self.assertRaisesRegex(ValueError, 'Assistant message'):
            read_assistant_messages(mixed)

    def test_bad_positions_or_duplicate_annotations_do_not_grow_sparse_lists(self):
        for pos in (True, -1, 2**53, 2**53 - 1, '0', None):
            for part in (0, 2):
                events = self.annotated()
                target = events[part]['data']['delta']['content'][0]
                if part == 2:
                    target = target['text']['annotations'][0]
                target['index'] = pos
                with self.subTest(pos=pos, part=part), self.assertRaisesRegex(ValueError, 'Assistant'):
                    read_assistant_messages(events)
        events = self.annotated()
        with self.assertRaisesRegex(ValueError, 'Assistant annotation index'):
            read_assistant_messages([*events[:3], *events[2:]])

    def test_invalid_native_message_and_delta_shapes(self):
        for patch in (dict(delta=None), dict(delta=dict(role='user')),
                      dict(delta=dict(content='bad')), dict(delta=dict(content=[{}])),
                      dict(delta=dict(content=[dict(index=0, type='text', text=dict(value=2))]))):
            events = self.annotated()
            events[0]['data'].update(patch)
            with self.assertRaisesRegex(ValueError, 'Assistant'):
                read_assistant_messages(events)
        events = self.annotated()
        with self.assertRaisesRegex(ValueError, 'Assistant message'):
            read_assistant_messages(events[-2:])
        events[-2]['data']['content'] = [dict(type='text', text=dict(value='', annotations=[]))]
        self.assertEqual(read_assistant_messages(events[-2:]), [events[-2]['data']])

    def test_image_references_are_compared_without_fetching_them(self):
        for kind, field in (('image_file', 'file_id'), ('image_url', 'url')):
            identity = 'file_a' if kind == 'image_file' else 'https://example.invalid/a'
            image = {field: identity, 'detail': 'low'}
            delta = dict(index=0, type=kind, **{kind: image.copy()})
            start = dict(event='thread.message.delta',
                         data=dict(id='one', delta=dict(content=[delta])))
            end = dict(self.first, content=[dict(type=kind, **{kind: image})])
            events = [start, dict(self.incomplete, data=end), self.run_cancelled]
            self.assertEqual(read_assistant_messages(events), [end])
            for key, value in ((field, 'different'), ('detail', 'auto')):
                with self.subTest(kind=kind, key=key), self.assertRaisesRegex(ValueError, 'Assistant'):
                    delta[kind] = dict(image, **{key: value})
                    read_assistant_messages(events)

    async def test_interleaved_messages_keep_their_objects_and_first_seen_order(self):
        events = [self.delta, self.completed, self.incomplete, self.run_cancelled]

        async def stream():
            for event in events:
                yield event

        for result in (read_assistant_messages(events), await read_assistant_messages_async(stream())):
            self.assertEqual(len(result), 2)
            self.assertIs(result[0], self.first)
            self.assertIs(result[1], self.second)
        self.assertEqual(read_assistant_messages([self.run_cancelled]), [])

    def test_incomplete_streams_and_wrong_message_owners_are_rejected(self):
        other = dict(event='thread.run.created', data={'id': 'other', 'thread_id': 't'})
        for invalid in ([], [self.delta, self.run_cancelled], [self.incomplete],
                        [other, self.run_cancelled],
                        [self.incomplete, self.incomplete, self.run_cancelled],
                        [self.run_cancelled, self.completed], [self.incomplete, self.run_cancelled, self.run_cancelled],
                        [dict(self.incomplete, data=self.second), self.run_cancelled],
                        [dict(self.incomplete, data=dict(self.first, run_id='other')), self.run_cancelled],
                        [dict(self.incomplete, data=dict(self.first, thread_id='other')), self.run_cancelled]):
            with self.subTest(events=invalid), self.assertRaises(ValueError):
                read_assistant_messages(invalid)

    def test_in_band_error_preserves_payload(self):
        event = dict(event='error', data={'message': 'lookup required', 'code': 'lookup'})
        with self.assertRaisesRegex(AssistantStreamError, 'lookup required') as raised:
            read_assistant_messages([self.delta, event])
        self.assertIs(raised.exception.event, event)
        self.assertIs(raised.exception.data, event['data'])

    async def test_sdk_transport_error_survives_a_late_disconnect(self):
        problem = ConnectionError('lost upstream')

        async def interrupted():
            yield self.run_cancelled
            raise problem

        with self.assertRaises(ConnectionError) as raised:
            await read_assistant_messages_async(interrupted())
        self.assertIs(raised.exception, problem)


class AssistantActionTests(unittest.IsolatedAsyncioTestCase):
    def step(self, step, status='created', calls=None):
        detail = dict(type='tool_calls', tool_calls=[] if calls is None else calls)
        return dict(event='thread.run.step.'+status, data=dict(
            id=step, run_id='r', thread_id='t', assistant_id='a', type='tool_calls',
            status='in_progress' if status == 'created' else status, step_details=detail))

    def delta(self, step, text, **fields):
        call = dict(type='function', index=0, function=dict(arguments=text), **fields)
        if 'id' in fields:
            call['function']['name'] = 'lookup'
        return dict(event='thread.run.step.delta', data=dict(id=step, delta=dict(
            step_details=dict(type='tool_calls', tool_calls=[call]))))

    def call(self, key, **extra):
        return dict(id=key, type='function', function=dict(name='lookup', arguments='{}', **extra))

    def finish(self, *calls):
        status = 'requires_action' if calls else 'completed'
        data = dict(id='r', thread_id='t', assistant_id='a', status=status)
        if calls:
            data['required_action'] = dict(type='submit_tool_outputs',
                                           submit_tool_outputs=dict(tool_calls=list(calls)))
        return dict(event='thread.run.'+status, data=data)

    def test_assistant_matching_fragments_still_need_a_json_object(self):
        call = self.call('one')
        call['function']['arguments'] = '[]'
        events = [self.step('x'), self.delta('x', '[]', id='one'), self.finish(call)]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Assistant arguments JSON'):
            read_assistant_messages(events)

    def test_interleaved_function_arguments_are_bound_by_step(self):
        events = [self.step('x'), self.step('y'), self.delta('x', '{', id='one'),
                  self.delta('y', '{}', id='two'), self.delta('x', '}')]
        end = self.finish(self.call('one'), self.call('two'))
        self.assertEqual(read_assistant_messages(events+[end]), [])
        for invalid in (events[1:]+[end], events[:-1]+[self.delta('y', '}'), end],
                        events+[self.finish()], events+[self.finish(self.call('two'), self.call('one'))],
                        events+[self.delta('x', '', id='other'), end]):
            with self.assertRaisesRegex(ValueError, 'Assistant'):
                read_assistant_messages(invalid)

    async def test_outputs_are_fixed_before_iteration_and_must_settle_exactly_once(self):
        supplied = [dict(tool_call_id='one', output=''), dict(tool_call_id='two', output='42')]
        first = self.step('x', 'completed', [self.call('one', output='')])
        second = self.step('y', 'completed', [self.call('two', output='42')])
        self.assertEqual(read_assistant_messages([second, first, self.finish()],
                                                 tool_outputs=supplied), [])
        for partial in ([first], [first, first, second], [first, second, self.step('z')]):
            with self.assertRaisesRegex(ValueError, 'Assistant'):
                read_assistant_messages([*partial, self.finish()], tool_outputs=supplied)
        with self.assertRaisesRegex(ValueError, 'Assistant'):
            read_assistant_messages([first, self.finish()], tool_outputs=[supplied[0]]*2)

        async def altered():
            supplied[1]['output'] = '43'
            yield first
            yield self.step('y', 'completed', [self.call('two', output='43')])
            yield self.finish()

        with self.assertRaisesRegex(ValueError, 'Assistant tool result'):
            await read_assistant_messages_async(altered(), tool_outputs=supplied)


class ResponseTerminalTests(unittest.IsolatedAsyncioTestCase):
    async def test_conversation_is_pinned_before_iteration_and_retrieval(self):
        request = dict(model='org/alias', extra_body=dict(conversation=dict(id='original')))
        item = dict(object='response', id='r', status='completed', output=[],
                    model='org/alias', conversation=dict(id='swapped'))
        cursor = ResponseStreamCursor()

        async def events():
            request['extra_body']['conversation']['id'] = 'swapped'
            yield dict(type='response.created', response=dict(id='r'), sequence_number=0)

        async def get(identifier):
            self.assertEqual(identifier, 'r')
            return item

        with self.assertRaises(ResponseStreamProtocolError) as caught:
            await read_response_terminal_async(events(), request=request, cursor=cursor,
                                               retrieve_stored=get)
        self.assertEqual((caught.exception.response_id, cursor.sequence_number), ('r', 0))
        request['extra_body']['conversation']['id'] = 'original'
        item['conversation'] = SimpleNamespace(id='original')
        final = dict(type='response.completed', response=item, sequence_number=1)
        self.assertIs(read_response_terminal([final], request=request, cursor=cursor), item)
        self.assertEqual(cursor.sequence_number, 1)

    def test_terminal_context_mismatch_cannot_commit_a_cursor(self):
        request = dict(model='alias', input='q')
        valid = dict(object='response', id='r', status='completed', model='alias', output=[])
        for patch in (dict(model=None), dict(model='another'), dict(previous_response_id='other'),
                      dict(conversation={}), dict(conversation=dict(id='other'))):
            cursor = ResponseStreamCursor('r', 1)
            event = dict(type='response.completed', response=dict(valid, **patch), sequence_number=2)
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([event], request=request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 1)
        for patch in (dict(model=None), dict(conversation={}), dict(previous_response_id=''),
                      dict(previous_response_id='other', conversation='other')):
            with self.subTest(patch=patch), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(valid, request=dict(request, **patch))

    def test_default_reader_rejects_an_untagged_frame_before_success(self):
        created = {'type': 'response.created', 'response': {'id': 'resp_1'}}
        final = {'type': 'response.completed', 'response': {'id': 'resp_1', 'status': 'completed'}}
        with self.assertRaises(ResponseStreamProtocolError) as raised:
            read_response_terminal([created, {}, final])
        self.assertEqual(raised.exception.response_id, 'resp_1')

    def test_historical_result_needs_a_matching_call_in_the_known_input(self):
        call = dict(id='f', type='function_call', name='lookup', call_id='new', arguments='{}')
        prior = dict(call, id='old_fn', call_id='prior')
        row = dict(type='function_call_output', id='done', call_id='prior', status='completed', output='42')
        base = dict(object='response', id='r', status='completed', output=[row,call])
        body = dict(input='question', tools=[dict(type='function', name='lookup')])
        new = dict(type='function_call_output', call_id='new', output='43')
        follow = dict(previous_response_id='r', input=[new])
        ref = dict(input=[dict(type='item_reference', id='old_fn')])
        stored = dict(body, previous_response_id='p')
        patch = dict(type='apply_patch_call', id='edit', call_id='prior', status='completed',
                     operation=dict(type='create_file', path='a', diff='text'))
        done = dict(type='apply_patch_call_output', id='reply', call_id='prior', status='failed', output=None)
        opaque = dict(type='item_reference', id='i')
        for request, history, ok in [
                (body, None, False), (dict(body, input=[prior]), None, True),
                (dict(body, input=[patch,done,opaque]), None, False),
                (dict(body, input=[opaque,done]), None, False),
                (dict(body, input=[patch,opaque]), None, False),
                (dict(body, input=[prior,opaque,done]), None, False),
                (dict(body, input=[dict(prior, id='q', call_id='unknown')]), None, False),
                (stored, None, True),
                (stored, dict(inherited=dict(previous_response_id='p',items=[prior])), True),
                (stored, dict(inherited=dict(previous_response_id='p',items=[])), False),
                (dict(body, **ref), None, True),
                (dict(body, **ref), dict(referenced_items=[prior]), True),
                (dict(body, **ref), dict(referenced_items=[dict(prior, call_id='unknown')]), False)]:
            opts = dict(request=request, response_id='r', tool_history=history)
            response = dict(base, previous_response_id='p') if request is stored else base
            with self.subTest(opts=opts):
                if ok:
                    self.assertEqual(response_client_calls(response, **opts), [call])
                    if history is None and request in (stored, dict(body, **ref)):
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original tool declaration'):
                            response_tool_outputs(response, {'new':'43'}, **opts)
                        with self.assertRaisesRegex(ResponseStreamProtocolError, 'original tool declaration'):
                            verified_response_tool_submission(response, {'new':'43'}, follow, **opts)
                        continue
                    self.assertEqual(response_tool_outputs(response, {'new':'43'}, **opts), [new])
                    self.assertEqual(verified_response_tool_submission(response, {'new':'43'}, follow, **opts), follow)
                else:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                        response_client_calls(response, **opts)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                        response_tool_outputs(response, {'new':'43'}, **opts)
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                        verified_response_tool_submission(response, {'new':'43'}, follow, **opts)

    def test_result_owner_is_frozen_before_reading_events_or_structured_text(self):
        prior = dict(type='function_call', id='prev_fn', call_id='before', name='read', arguments='{}')
        row = dict(type='function_call_output', id='done', call_id='after', output='1', status='completed')
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='{}')])
        resource = dict(object='response', id='r', status='completed', output=[row,message])
        body = dict(input=[prior], text=dict(format=dict(type='json_object')))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
            response_structured_text(resource, request=body)

        def events():
            prior['call_id'] = 'after'
            yield dict(type='response.completed', response=resource, sequence_number=3)

        cursor = ResponseStreamCursor('r', 2)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
            read_response_terminal(events(), request=body, cursor=cursor)
        self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
        self.assertEqual(response_structured_text(resource, request=body), '{}')

    def test_visible_history_result_is_frozen_before_answer_or_dispatch(self):
        prior = dict(type='function_call', id='old', call_id='prev', name='read', arguments='{}')
        parts = [dict(type='input_text', text='record'), dict(type='input_image', detail='low', file_id='f')]
        row = dict(type='function_call_output', id='out', call_id='prev', output=parts, status='completed')
        request = dict(input=[prior, deepcopy(row)], text=dict(format=dict(type='json_object')))
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='{}')])
        resource = dict(object='response', id='r', status='completed', output=[row, message])
        projected = dict(row)
        del projected['call_id']
        for result in (row, projected):
            response = dict(resource, output=[result, message])
            self.assertEqual(response_structured_text(response, request=request), '{}')
            for change in (dict(output=parts[::-1]), dict(status='incomplete'), dict(output='record'),
                           dict(name='wrong'), dict(namespace='wrong'),
                           dict(caller=dict(type='program', caller_id='p'))):
                bad = dict(response, output=[dict(result, **change), message])
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                    response_structured_text(bad, request=request)
                cursor = ResponseStreamCursor('r', 2)
                event = dict(type='response.completed', response=bad, sequence_number=3)
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                    read_response_terminal([event], request=request, cursor=cursor)
                self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))
        duplicate = dict(row, id='another')
        for pair in ([projected, duplicate], [duplicate, projected]):
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(dict(resource, output=pair+[message]), request=request)
        hidden = dict(request, input=[prior, dict(row), duplicate])
        with self.assertRaises(ResponseStreamProtocolError):
            response_structured_text(dict(resource, output=[projected, message]), request=hidden)
        for change in (dict(id='other'), dict(call_id='unknown')):
            bad = dict(resource, output=[dict(row, **change), message])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
                response_structured_text(bad, request=dict(request, input=[dict(type='item_reference', id='i'), row]))

        def events():
            request['input'][1]['output'][0]['text'] = 'record'
            yield dict(type='response.completed', response=resource, sequence_number=3)

        request['input'][1]['output'][0]['text'] = 'original'
        cursor = ResponseStreamCursor('r', 2)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'historical tool result'):
            read_response_terminal(events(), request=request, cursor=cursor)
        self.assertEqual((cursor.sequence_number, cursor.terminal), (2, False))

    def test_output_tags_and_client_receipts_before_delivery(self):
        req = dict(text=dict(format=dict(type='json_object')), tools=[dict(name='lookup', type='function')])
        call = dict(type='function_call', name='lookup', call_id='call', id='f', arguments='{}')
        message = dict(type='message', role='assistant', status='completed',
                       content=[dict(type='output_text', text='{}')])
        result = dict(type='function_call_output', id='prior', status='completed', output='ok')
        approval = dict(type='mcp_approval_response', id='a', request_id='q', approval_request_id='q', approve=True)

        def view(*items):
            return dict(object='response', id='resp_a', status='completed', output=list(items))

        for item in (None, 7, [], {}, dict(type=[]), dict(type='configuration_update', id='c'),
                     dict(type='unrecognized'), dict(type='compaction', id='c'), dict(approval, request_id='other')):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(view(call, item), request=req)
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(view(item, message), request=req)
        for row in (result, dict(result, call_id='call'), dict(result, type='custom_tool_call_output', call_id='call')):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'conflicts with result'):
                response_client_calls(view(call, row), request=req)
        prior = dict(result, call_id='prior')
        self.assertEqual(response_client_calls(view(prior, call), request=req), [call])
        action = dict(type='computer_call', id='c', pending_safety_checks=[], status='completed')
        for key in ('', 'bad id', 'bad\n', 'x'*129):
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'computer call ID'):
                response_client_calls(view(call, dict(action, call_id=key)))
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(view(call, dict(action, call_id='a'*128)))
        valid = dict(action, call_id='a'*128, actions=[dict(type='screenshot')])
        self.assertEqual(response_client_calls(view(call, valid)), [call])
        for row in (dict(result, call_id=''), dict(result, type='custom_tool_call_output', call_id=''),
                    dict(approval, request_id='', approval_request_id='')):
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(view(row, message), request=req)
        self.assertEqual(response_structured_text(view(result, message), request=req), '{}')
        self.assertEqual(response_client_calls(view(dict(type='reasoning'), call)), [call])
        for item in (dict(type='reasoning', id=5), dict(type='reasoning', summary='bad'),
                     dict(type='reasoning', content=[{}]), dict(type='message', content=5),
                     dict(type='message', role='user'), dict(type='compaction', id='s', encrypted_content=''),
                     dict(type='computer_call', id='c', call_id='call', pending_safety_checks=[], status='completed')):
            with self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(view(call, item))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Duplicate client result'):
            response_client_calls(view(prior, call, dict(prior, id='again')))
        self.assertEqual(response_structured_text(view(approval, message), request=req), '{}')
        for output in (None, 'text', {}):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(view(), output=output))

    def test_supplemental_output_stays_bound_on_lookup(self):
        item = dict(type='compaction', id='seal', encrypted_content='recorded')
        event = dict(type='response.output_item.done', item=item, output_index=0, sequence_number=3)
        resource = dict(object='response', id='resp_a', status='completed', output=[item])
        for output in ([], [dict(item, id='other')], [dict(item, encrypted_content='changed')]):
            cursor = ResponseStreamCursor(resource['id'], 2)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed at terminal'):
                read_response_terminal([event], cursor=cursor, retrieve_stored=lambda _: dict(resource, output=output))
            self.assertEqual(cursor.sequence_number, 2)
            self.assertFalse(cursor.terminal)
        cursor = ResponseStreamCursor(resource['id'], 2)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'item type'):
            read_response_terminal([dict(event, item=dict(type='invented'))], cursor=cursor)
        terminal = dict(type='response.completed', response=resource, sequence_number=4)
        self.assertIs(read_response_terminal([event, terminal], cursor=cursor), resource)
        self.assertEqual(cursor.sequence_number, 4)

    def test_added_result_or_approval_is_bound_on_lookup(self):
        for item in (dict(type='function_call_output', id='r', status='completed', call_id='old', output='ran'),
                     dict(type='mcp_approval_response', id='r', approval_request_id='a', request_id='a', approve=True)):
            changed = dict(item, approve=False) if 'approve' in item else dict(item, call_id='new')
            event = dict(type='response.output_item.added', item=item, output_index=0, sequence_number=3)
            saved = dict(object='response', id='resp_a', status='completed', output=[changed])
            cursor = ResponseStreamCursor('resp_a', 2)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed at terminal'):
                read_response_terminal([event], cursor=cursor, retrieve_stored=lambda _: saved)
            done = dict(event, type='response.output_item.done', item=changed, sequence_number=4)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed in stream'):
                read_response_terminal([event, done], cursor=cursor)
            self.assertEqual(cursor.sequence_number, 2)
            good = dict(saved, output=[item])
            self.assertIs(read_response_terminal([event], cursor=cursor, retrieve_stored=lambda _: good), good)

    def test_all_final_resources_preserve_identity_and_output(self):
        for status in ('completed', 'failed', 'incomplete'):
            with self.subTest(status=status):
                response = SimpleNamespace(id='resp_1', status=status, output=[{'arguments': '{'}])
                event = SimpleNamespace(type='response.' + status, response=response)
                self.assertIs(read_response_terminal([event], response_id='resp_1'), response)

    def test_error_keeps_details_after_an_observed_resource(self):
        events = [{'type': 'response.created', 'response': {'id': 'resp_1'}},
                  {'type': 'error', 'code': 'object_commit_unknown', 'param': None,
                   'message': 'Retrieve resp_1 before retrying', 'sequence_number': 16}]
        with self.assertRaises(ResponseStreamError) as raised:
            read_response_terminal(events)
        error = raised.exception
        self.assertIs(error.event, events[-1])
        self.assertEqual((error.code, error.param, error.response_id, error.sequence_number, str(error)),
                         ('object_commit_unknown', None, 'resp_1', 16, events[-1]['message']))
        final = {'type': 'response.completed', 'response': {'id': 'resp_1', 'status': 'completed'}}
        with self.assertRaises(ResponseStreamError) as late:
            read_response_terminal([final, events[-1]])
        self.assertIs(late.exception.event, events[-1])

    def test_truncated_replays_id_changes_and_contradictory_terminals(self):
        resource = {'id': 'resp_1', 'status': 'completed'}
        final = {'type': 'response.completed', 'response': resource}
        for events in ([], [{'type': 'response.output_text.delta', 'delta': 'x'}],
                       [final, final], [final, {'type': 'response.in_progress'}],
                       [{'type': 'response.incomplete', 'response': resource}],
                       [{'type': 'response.completed', 'response': {'id': 'resp_2'}}],
                       [{'type': 'response.completed'}]):
            with self.subTest(events=events), self.assertRaises(ResponseStreamProtocolError) as raised:
                read_response_terminal(events, response_id='resp_1')
            self.assertEqual(raised.exception.response_id, 'resp_1')

    async def test_async_preserves_iterator_errors_including_after_terminal(self):
        failure = OSError('connection lost')
        resource = {'id': 'resp_1', 'status': 'failed', 'error': {'code': 'server_error'}}

        async def events(fail):
            yield {'type': 'response.failed', 'response': resource}
            if fail:
                raise failure

        self.assertIs(await read_response_terminal_async(events(False)), resource)
        with self.assertRaises(OSError) as raised:
            await read_response_terminal_async(events(True))
        self.assertIs(raised.exception, failure)


class StreamCursorTests(unittest.IsolatedAsyncioTestCase):
    created = {'type': 'response.created', 'response': {'id': 'resp_a'}, 'sequence_number': 0}
    delta = {'type': 'response.output_text.delta', 'delta': 'x', 'sequence_number': 1}
    final = {'type': 'response.completed', 'sequence_number': 2,
             'response': {'id': 'resp_a', 'status': 'completed'}}

    async def test_predecessor_cannot_establish_a_cursor_even_without_an_echo(self):
        earlier = 'resp_prior'
        request = dict(input='check', previous_response_id=earlier, stream=True)
        for kind in ('response.created', 'response.completed'):
            for original, echo in ((request, {}), (request, dict(previous_response_id=earlier)),
                                   (None, dict(previous_response_id=earlier))):
                resource = dict(id=earlier, **echo)
                if kind == 'response.completed':
                    resource['status'] = 'completed'
                event = dict(type=kind, sequence_number=0, response=resource)
                async def source():
                    yield event
                    self.fail('the first contradiction should stop the reader')
                for sync in (True, False):
                    for known in (None, earlier):
                        cursor = ResponseStreamCursor()
                        opts = dict(cursor=cursor, request=original, response_id=known)
                        with self.subTest(kind=kind, sync=sync, known=known, input=original, echo=echo):
                            with self.assertRaisesRegex(ResponseStreamProtocolError, 'previous response ID') as err:
                                if sync:
                                    read_response_terminal([event], **opts)
                                else:
                                    await read_response_terminal_async(source(), **opts)
                            self.assertEqual(err.exception.response_id, known)
                            self.assertIsNone(cursor.response_id)
                            self.assertIsNone(cursor.sequence_number)

    async def test_first_event_cannot_redirect_to_a_different_parent(self):
        for key, correct, other in [('previous_response_id', 'resp_A', 'resp_C'),
                                    ('conversation', {'id': 'conv_A'}, {'id': 'conv_C'})]:
            request = {'input': 'check', 'stream': True, key: correct}
            for kind in ('response.created', 'response.completed'):
                for echo in (other, None, ...):
                    if echo is ... and kind == 'response.created':
                        continue  # Projected progress may omit the binding.
                    resource = dict(id='resp_B')
                    if kind == 'response.completed':
                        resource['status'] = 'completed'
                    if echo is not ...:
                        resource[key] = echo
                    event = dict(type=kind, sequence_number=0, response=resource)
                    async def interrupted():
                        yield event
                        self.fail('cannot wait for EOF to check the parent')
                    for known in (None, 'resp_B'):
                        for sync in (True, False):
                            cursor = ResponseStreamCursor()
                            opts = dict(cursor=cursor, request=request, response_id=known)
                            with self.assertRaisesRegex(ResponseStreamProtocolError, 'context differs') as err:
                                if sync:
                                    read_response_terminal([event], **opts)
                                else:
                                    await read_response_terminal_async(interrupted(), **opts)
                            self.assertEqual(err.exception.response_id, known)
                            self.assertIsNone(cursor.response_id)
                            self.assertIsNone(cursor.sequence_number)

    def test_conflicting_snapshot_preserves_the_original_checkpoint(self):
        request = dict(input='read', stream=True, previous_response_id='resp_parent')
        cursor = ResponseStreamCursor()
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
            read_response_terminal([self.created], request=request, cursor=cursor)
        auth = dict(key=bytes(range(32)), scope='团队/a')
        token = cursor.checkpoint(**auth)
        saved = ResponseStreamCursor.from_checkpoint(token, response_id='resp_a', **auth)
        for current in (cursor, saved):
            event = dict(type='response.in_progress', sequence_number=1,
                         response=dict(id='resp_a', previous_response_id='resp_a'))
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'previous response ID') as err:
                read_response_terminal([event], request=request, cursor=current)
            self.assertEqual(err.exception.response_id, 'resp_a')
            self.assertEqual(current.checkpoint(**auth), token)
            self.assertFalse(current.terminal)
        reply = dict(id='resp_a', object='response', previous_response_id='resp_a',
                     status='cancelled', output=[])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'previous response ID'):
            read_response_resource(reply)

    def test_older_checkpoint_cannot_resume_an_id_that_was_its_own_parent(self):
        # The previous reader issued this checkpoint from a single response.created
        # with both id and previous_response_id set to resp_a and no request.
        token = ('q4t_rc3.0.0.created.u.-.-.-.RBNvo1WzZ4oRRq0W9-hknpT7T8If536DEMBg9hyq_4o.'
                 '-.-.cR4HjAs71BiqrhKfct-c12yadqBYkHL_G2pwZBGeqv8.-.'
                 'd744e7951c20e515f8a7f087d738eaaa3567f2c23a25b62715fc1b15a74ede02')
        auth = dict(key=bytes(range(32)), scope='团队/a')
        saved = ResponseStreamCursor.from_checkpoint(token, response_id='resp_a', **auth)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'previous response ID'):
            read_response_terminal([], cursor=saved, retrieve_stored=lambda _: self.fail('unexpected GET'))
        self.assertEqual(saved.checkpoint(**auth), token)

    def test_default_sequence_checks_apply_before_a_stored_lookup(self):
        def unexpected(_):
            self.fail('A rejected stream cannot fall back to GET')

        for sequence in (0, 2, -1, True, 1.5, '1', None, 2**53):
            bad = dict(self.delta, sequence_number=sequence)
            with self.subTest(sequence=sequence), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([self.created, bad], retrieve_stored=unexpected)
        for events in ([self.final], [self.created, self.final],
                       [dict(type='response.created', response=dict(id='resp_a')), self.delta],
                       [self.created, dict(type='response.output_text.delta', delta='x')]):
            with self.subTest(events=events), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, retrieve_stored=unexpected)
        self.assertIs(read_response_terminal([self.created, self.delta, self.final]),
                      self.final['response'])

    def test_reusing_cursor_preserves_verified_progress_across_disconnects(self):
        cursor = ResponseStreamCursor()
        running = dict(self.created, type='response.in_progress', sequence_number=1)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'ended before'):
            read_response_terminal([self.created, running], cursor=cursor)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'transition'):
            read_response_terminal([dict(running, sequence_number=2),
                                    dict(self.final, sequence_number=3)], cursor=cursor)
        self.assertEqual(cursor.sequence_number, 1)
        self.assertIs(read_response_terminal([self.final], cursor=cursor), self.final['response'])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'after terminal'):
            read_response_terminal([dict(self.final, sequence_number=3)], cursor=cursor)
        self.assertEqual(cursor.sequence_number, 2)

    async def test_snapshot_integrity_transitions_and_replay(self):
        active = dict(id='resp_a', object='response', status='in_progress', output=[], created_at=1)
        start = dict(self.created, response=active)
        running = dict(type='response.in_progress', sequence_number=1, response=active)
        queued = dict(running, type='response.queued', response=dict(active, status='queued'))
        queue = [dict(start, response=queued['response']), queued, dict(running, sequence_number=2),
                 dict(self.final, sequence_number=3)]
        self.assertIs(read_response_terminal(queue), self.final['response'])
        self.assertIs(read_response_terminal(queue[1:], cursor=ResponseStreamCursor('resp_a', 0)),
                      self.final['response'])
        invalid = [queued, dict(start, sequence_number=1)]
        invalid += [dict(running, response=dict(active, **patch)) for patch in (
            dict(status='failed'), dict(status='queued'), dict(status=None), dict(output={}),
            dict(output=[dict(type='message')]), dict(output_text='bad'), dict(q4t_audio={}),
            dict(object='thread'), dict(error={}), dict(completed_at=1), dict(incomplete_details={}))]
        invalid += [dict(running, response={k: v for k, v in active.items() if k != omitted})
                    for omitted in ('output', 'object', 'status')]

        async def stream(event):
            yield start
            yield event

        for event in invalid:
            cursor = ResponseStreamCursor()
            with self.subTest(event=event), self.assertRaises(ResponseStreamProtocolError) as exc:
                await read_response_terminal_async(stream(event), cursor=cursor,
                                                   retrieve_stored=lambda _: self.fail('unexpected GET'))
            self.assertEqual((exc.exception.response_id, cursor.sequence_number), ('resp_a', 0))
            self.assertIs(read_response_terminal([running, self.final], cursor=cursor), self.final['response'])
        for prefix in ([dict(start, response=queued['response']), queued, dict(queued, sequence_number=2)],
                       [start, running, dict(running, sequence_number=2)],
                       [start, self.delta, dict(running, sequence_number=2)]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(prefix + [queue[-1]])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([dict(type=start['type'], response=active),
                                    dict(type=self.final['type'], response=self.final['response'])])

    def test_late_transport_error_can_replay_terminal_alone(self):
        failure = OSError('transport closed')
        cursor = ResponseStreamCursor()

        def interrupted():
            yield from (self.created, self.delta, self.final)
            raise failure

        with self.assertRaises(OSError) as raised:
            read_response_terminal(interrupted(), cursor=cursor)
        self.assertIs(raised.exception, failure)
        self.assertEqual((cursor.response_id, cursor.sequence_number), ('resp_a', 1))
        saved = ResponseStreamCursor(cursor.response_id, cursor.sequence_number)
        self.assertIs(read_response_terminal([self.final], cursor=saved), self.final['response'])
        self.assertEqual(saved.sequence_number, 2)

    def test_only_contiguous_valid_events_advance(self):
        bad = [dict(self.delta, sequence_number=x) for x in (0, 2, True, -1, 2**53, None, '1')]
        bad.extend((dict(self.delta, type=[]), dict(self.delta, type=''),
                    dict(self.created, sequence_number=1, response={'id': 'other'}),
                    dict(self.final, sequence_number=1, type='response.failed')))
        for event in bad:
            cursor = ResponseStreamCursor('resp_a', 0)
            with self.subTest(event=event), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([event], cursor=cursor)
            self.assertEqual((cursor.response_id, cursor.sequence_number), ('resp_a', 0))
        cursor = ResponseStreamCursor()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([dict(self.delta, sequence_number=0)], cursor=cursor)
        self.assertEqual((cursor.response_id, cursor.sequence_number), (None, None))

    def test_invalid_saved_positions_and_known_id_conflict(self):
        for args in ((None, 0), ('', None), (1, None), ('resp_a', False), ('resp_a', -1),
                     ('resp_a', 2**53), ('resp_a', 1.5)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                ResponseStreamCursor(*args)
        cursor = ResponseStreamCursor('resp_a')
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([], response_id='other', cursor=cursor)
        self.assertEqual((cursor.response_id, cursor.sequence_number), ('resp_a', None))

    def test_interruption_before_a_checkpoint_and_terminal_only_retrieval(self):
        failure = OSError('connection lost')

        def interrupted(events):
            yield from events
            raise failure

        for status in ('completed', 'failed', 'incomplete'):
            final = {'type': 'response.' + status, 'response': {'id': 'resp_a', 'status': status},
                     'sequence_number': 0}
            cursor = ResponseStreamCursor()
            for prefix, identifier in (([], None), ([final], 'resp_a')):
                with self.assertRaises(OSError) as raised:
                    read_response_terminal(interrupted(prefix), cursor=cursor)
                self.assertIs(raised.exception, failure)
                self.assertEqual((cursor.response_id, cursor.sequence_number), (identifier, None))
            self.assertIs(read_response_terminal([final], cursor=cursor), final['response'])
            self.assertEqual(cursor.sequence_number, 0)

    async def test_async_error_keeps_only_preceding_delivered_sequence(self):
        event = {'type': 'error', 'message': 'transaction outcome unknown', 'sequence_number': 3}
        cursor = ResponseStreamCursor()

        async def interrupted():
            for item in (self.created, self.delta, self.final, event):
                yield item

        with self.assertRaises(ResponseStreamError) as raised:
            await read_response_terminal_async(interrupted(), cursor=cursor)
        self.assertIs(raised.exception.event, event)
        self.assertEqual((raised.exception.sequence_number, cursor.sequence_number), (3, 1))
        self.assertEqual(cursor.response_id, 'resp_a')


class TerminalDiagnosticTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.error = dict(code='server_error', type='background_execution_interrupted',
                          message='Execution owner ended')
        self.failed = dict(id='r', object='response', status='failed', output=[], error=self.error,
                           completed_at=None, incomplete_details=None, usage=None)

    def test_terminal_diagnostics_keep_public_causes_and_projections(self):
        for code, cause in [('server_error', 'background_execution_interrupted'),
                            ('server_error', 'original'), ('invalid_prompt', 'context_length_exceeded'),
                            ('rate_limit_exceeded', 'client_tpm_exhausted'), ('image_file_not_found', None)]:
            error = dict(code=code, message='detail')
            if cause:
                error['type'] = cause
            resource = dict(self.failed, error=error)
            self.assertIs(read_response_resource(resource), resource)
            self.assertEqual(response_client_calls(resource), [])
        projected = dict(id='r', status='failed', error=dict(code='server_error'))
        self.assertIs(read_response_terminal([dict(type='response.failed', response=projected)]), projected)
        sdk = SimpleNamespace(id='r', object='response', status='failed', output=[],
                              model_fields_set={'id', 'object', 'status', 'output'},
                              error=None, completed_at=None, incomplete_details=None)
        self.assertIs(read_response_resource(sdk), sdk)
        for details in ({}, {'reason': 'max_output_tokens'}, {'reason': 'content_filter'}):
            resource = dict(id='r', object='response', status='incomplete', output=[],
                            error=None, incomplete_details=details)
            self.assertIs(read_response_resource(resource), resource)

    def test_terminal_diagnostics_reject_contradictions_before_dispatch(self):
        bad = [dict(error=None), dict(error=[]), dict(error={}), dict(status='cancelled'),
               dict(completed_at=1), dict(incomplete_details={}), dict(status='incomplete'),
               dict(status='cancelled', error=None, incomplete_details={})]
        for change in (dict(code='background_execution_interrupted'), dict(code=[]), dict(type=3),
                       dict(type=''), dict(message=False), dict(message=None)):
            bad.append(dict(error=dict(self.error, **change)))
        missing = dict(self.failed)
        del missing['error']
        stripped = dict(id='r', object='response', status='failed', output=[], store=True, created_at=1)
        for item in [missing, stripped, dict(self.failed, error=dict(code='server_error')),
                     *[dict(self.failed, **patch) for patch in bad]]:
            with self.subTest(item=item):
                with self.assertRaises(ResponseStreamProtocolError) as raised:
                    response_client_calls(item)
                self.assertEqual(raised.exception.response_id, 'r')
        for details in (None, [], 'reason', {'reason': 'length'}, {'reason': False}):
            with self.subTest(details=details), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(id='r', object='response', status='incomplete',
                                            output=[], error=None, incomplete_details=details))

    def test_terminal_diagnostics_store_in_sdk_extras(self):
        for store in (True, False):
            response = SimpleNamespace(id='r', object='response', status='failed', output=[],
                                       created_at=10, model_extra={'store': store},
                                       model_fields_set={'id', 'object', 'status', 'created_at', 'output'},
                                       completed_at=None, error=None, incomplete_details=None)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(response)
            response.model_fields_set.add('error')
            response.error = SimpleNamespace(**self.error)
            self.assertIs(read_response_resource(response), response)

    async def test_terminal_diagnostics_preserve_cursor_and_unknown_event(self):
        cursor = ResponseStreamCursor('r', 2)
        calls = []

        async def lookup(identifier):
            calls.append(identifier)
            return dict(self.failed, error=None)

        async def emit(*events):
            for event in events:
                yield event

        bad = dict(type='response.failed', sequence_number=3, response=dict(self.failed, error=None))
        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(emit(bad), cursor=cursor, retrieve_stored=lookup)
        self.assertEqual((cursor.sequence_number, calls), (2, []))
        with self.assertRaises(ResponseStreamProtocolError):
            await read_response_terminal_async(emit(), cursor=cursor, retrieve_stored=lookup)
        self.assertEqual((cursor.sequence_number, calls), (2, ['r']))
        unknown = dict(type='error', code='object_commit_unknown', message='Read r', sequence_number=3)
        with self.assertRaises(ResponseStreamError) as caught:
            await read_response_terminal_async(emit(unknown), cursor=cursor, retrieve_stored=lookup)
        self.assertIs(caught.exception.event, unknown)
        self.assertEqual((caught.exception.response_id, cursor.sequence_number, calls), ('r', 2, ['r']))
        good = dict(bad, response=self.failed)
        self.assertIs(read_response_terminal([good], cursor=cursor), self.failed)
        self.assertEqual(cursor.sequence_number, 3)


class StoredTerminalTests(unittest.IsolatedAsyncioTestCase):
    def test_known_id_is_queried_once_and_only_events_advance_the_cursor(self):
        for status in ('cancelled', 'failed', 'completed', 'incomplete'):
            resource = SimpleNamespace(object='response', id='resp_a', status=status)
            calls = []

            def retrieve(identifier):
                calls.append(identifier)
                return resource

            cursor = ResponseStreamCursor('resp_a', 7)
            delta = {'type': 'response.output_text.delta', 'sequence_number': 8}
            with self.subTest(status=status):
                self.assertIs(read_response_terminal([delta], cursor=cursor, retrieve_stored=retrieve), resource)
                self.assertEqual(calls, ['resp_a'])
                self.assertEqual(cursor.sequence_number, 8)

    def test_mismatched_or_unfinished_stored_result_cannot_finish_the_response(self):
        for overrides in ({'object': 'conversation'}, {'id': 'other'}, {'status': 'queued'},
                          {'status': 'in_progress'}, {'status': None}, {'status': []}):
            with self.subTest(fields=overrides):
                item = dict({'object': 'response', 'id': 'resp_a', 'status': 'completed'}, **overrides)
                with self.assertRaises(ResponseStreamProtocolError) as raised:
                    read_response_terminal([], response_id='resp_a', retrieve_stored=lambda _: item)
                self.assertEqual(raised.exception.response_id, 'resp_a')

    def test_lookup_never_hides_a_terminal_an_unknown_id_or_an_invalid_stream(self):
        def unexpected(_):
            self.fail('unexpected lookup')

        final = {'type': 'response.completed', 'response': {'id': 'resp_a', 'status': 'completed'}}
        self.assertIs(read_response_terminal([final], retrieve_stored=unexpected), final['response'])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([], retrieve_stored=unexpected)
        for event in ({}, None, {'type': []}):
            with self.subTest(event=event), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([event], response_id='resp_a', retrieve_stored=unexpected)
        cursor = ResponseStreamCursor('resp_a', 0)
        gap = {'type': 'response.output_text.delta', 'sequence_number': 2}
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal([gap], cursor=cursor, retrieve_stored=unexpected)
        with self.assertRaises(ResponseStreamError):
            read_response_terminal([{'type': 'error'}], cursor=cursor, retrieve_stored=unexpected)
        self.assertEqual(cursor.sequence_number, 0)

    async def test_async_lookup_and_transport_errors_keep_the_original_exception(self):
        resource = {'object': 'response', 'id': 'resp_a', 'status': 'cancelled'}
        calls = []

        async def retrieve(identifier):
            calls.append(identifier)
            return resource

        async def empty():
            for item in ():
                yield item

        cursor = ResponseStreamCursor('resp_a', 21)
        self.assertIs(await read_response_terminal_async(empty(), cursor=cursor, retrieve_stored=retrieve), resource)
        self.assertEqual(cursor.sequence_number, 21)
        fault = OSError('connection closed')

        async def broken():
            yield {'type': 'response.output_text.delta', 'sequence_number': 22}
            raise fault

        with self.assertRaises(OSError) as error:
            await read_response_terminal_async(broken(), cursor=cursor, retrieve_stored=retrieve)
        self.assertIs(error.exception, fault)
        self.assertEqual(calls, ['resp_a'])
        self.assertEqual(cursor.sequence_number, 22)

        async def denied(_):
            raise fault

        with self.assertRaises(OSError) as error:
            await read_response_terminal_async(empty(), cursor=cursor, retrieve_stored=denied)
        self.assertIs(error.exception, fault)


class ManagedPairTests(unittest.TestCase):
    def setUp(self):
        self.call = dict(type='function_call', id='agentskill_1', name='read_skill_file_2',
                         call_id='c', status='completed', arguments='{"skill":0}')
        self.result = dict(type='function_call_output', id='agentskill_2', name=self.call['name'],
                           call_id='c', status='completed', output='{"path":"notes"}')
        self.response = dict(object='response', id='r', status='completed', output=[self.call, self.result])
        self.request = dict(session='test', parallel_tool_calls=False, max_tool_calls=1)

    def test_only_unanswered_client_functions_and_custom_calls_are_selected(self):
        direct = dict(self.call, id='fc_1', call_id='client')
        custom = dict(type='custom_tool_call', name='edit', id='ctc_1', call_id='custom', input='text')
        for item in [direct, custom]:
            mixed = dict(self.response, output=[self.call, self.result, item])
            self.assertEqual(response_client_calls(mixed, request=self.request), [item])
            self.assertEqual(response_client_calls(dict(mixed, status='incomplete')), [])
        self.assertEqual(response_client_calls(self.response, request=self.request), [])
        self.assertIs(response_client_calls(dict(self.response, output=[direct]))[0], direct)
        with self.assertRaises(ResponseStreamProtocolError):
            response_client_calls(self.response, request=dict(input='text', tools=[]))

    def test_ownership_status_and_canonical_variant_are_required(self):
        for key, value in [('call_id', 'other'), ('id', self.call['id']), ('id', 'agentauto_1'),
                           ('status', 'in_progress'), ('caller', dict(type='direct')),
                           ('name', 'read_skill_file_02'), ('output', '{"x":1,"x":2}')]:
            with self.subTest(key=key), self.assertRaises(ResponseStreamProtocolError):
                response_client_calls(dict(self.response, output=[self.call, dict(self.result, **{key: value})]))
        for items in [[self.call], [self.result], [self.result, self.call],
                      [self.call, self.result, dict(self.call, id='fc_3')]]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(self.response, output=items))

    def test_managed_work_counts_against_shared_budget_without_becoming_an_answer(self):
        call = dict(self.call, id='agentauto_3', name='manage_automation', call_id='other')
        result = dict(self.result, id='agentauto_4', name='manage_automation', call_id='other')
        both = dict(self.response, output=[self.call, self.result, call, result])
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
            read_response_resource(both, request=self.request)
        result['output'] = '{"error":"tool_call_budget_exhausted"}'
        self.assertEqual(response_client_calls(both, request=self.request), [])
        for options in [dict(text=dict(format=dict(type='json_object'))),
                        dict(tool_choice=dict(type='function', name=self.call['name']))]:
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.response, request=dict(self.request, **options))

    def test_interrupted_managed_pairs_are_indivisible_and_never_dispatched(self):
        call, result = self.call, self.result
        client = dict(call, id='fc', status='incomplete', arguments='{')
        echo = dict(result, id='historical')
        for status in ('failed', 'incomplete', 'cancelled'):
            original = dict(self.response, status=status)
            self.assertEqual(response_client_calls(original, request=self.request), [])
            structured = dict(self.request, text=dict(format=dict(type='json_object')))
            self.assertIsNone(response_structured_text(original, request=structured))
            for output in ([], [dict(client, call_id='other')], [call, result, dict(client, call_id='other')]):
                self.assertEqual(response_client_calls(dict(original, output=output), request=self.request), [])
            for output in ([call], [result], [result, call], [call, dict(result, call_id='changed')],
                           [call, dict(result, status='incomplete')], [dict(call, arguments='['), result],
                           [call, dict(result, output='[]')], [call, dict(result, name='read_skill_file')],
                           [call, dict(client, call_id='other'), result], [call, result, client],
                           [client, call, result], [call, result, echo], [echo, call, result],
                           [call, result, dict(call, id='agentskill_3'), dict(result, id='agentskill_4')]):
                with self.subTest(status=status, ids=[x['id'] for x in output]), self.assertRaises(
                        ResponseStreamProtocolError):
                    read_response_resource(dict(original, output=output), request=self.request)
            for request in (dict(input='closed', tools=[]), dict(self.request, input=[echo])):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(original, request=request)

    def test_interrupted_managed_interval_cannot_reorder_or_split_pair(self):
        saved = dict(self.response, status='failed')
        pair = [dict(type='response.output_item.' + edge, item=item, output_index=i)
                for i, item in enumerate(saved['output']) for edge in ('added', 'done')]
        last = dict(type='response.failed', response=saved)
        for indices in ([2, 3, 0, 1], [0, 2, 1, 3], [0, 1], [0, 1, 3]):
            cursor = ResponseStreamCursor('r', 1)
            events = [dict(item, sequence_number=seq) for seq, item in enumerate(
                [pair[i] for i in indices] + [last], start=2)]
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events, cursor=cursor, request=self.request)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (1, False))
        # A GET can bridge a real cut before the reader receives the result.
        events = [dict(pair[0], sequence_number=2)]
        self.assertIs(read_response_terminal(events, cursor=ResponseStreamCursor('r', 1),
                                            request=self.request, retrieve_stored=lambda _: saved), saved)

    def test_managed_agent_path_and_visible_owners(self):
        name = 'multi_agent_resume_subagent'
        call = dict(self.call, id='agentop_child_a', name=name)
        request = dict(self.request, multi_agent=dict(enabled=True))
        for owner, valid in [('root' + ('/' + 'x' * 64) * 4, True), ('root', False), ('reader', False),
                             ('root//' + 'a', False), ('root/' + 'a' * 65, False), ('root' + '/a' * 513, False)]:
            result = dict(self.result, id='agentop_child_b', name=name,
                          output=json.dumps(dict(owner=owner, result={})))
            value = dict(self.response, status='failed', output=[call, result])
            if valid:
                self.assertEqual(response_client_calls(value, request=request), [])
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(value, request=dict(request, multi_agent=dict(enabled=False)))
            else:
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(value, request=request)
        pair = DelegatedResultTests().pair('list_agents', {}, dict(agents=[]))
        for order in (False, True):
            original = list(pair) + self.response['output'] if order else self.response['output'] + list(pair)
            value = dict(self.response, status='failed', output=original)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
                response_client_calls(value, request=request)
            two = dict(request, max_tool_calls=2)
            self.assertEqual(response_client_calls(value, request=two), [])
            changed = [dict(x, call_id='c') for x in original]
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(value, output=changed), request=two)

    def test_other_events_cannot_split_one_managed_checkpoint(self):
        item = dict(type='response.output_item.added', sequence_number=2, output_index=0, item=self.call)
        end = dict(type='response.output_item.done', sequence_number=4, output_index=0, item=self.call)
        cursor = ResponseStreamCursor('r', 1)
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Reordered managed'):
            read_response_terminal([item, dict(type='response.keep_alive', sequence_number=3), end],
                                   cursor=cursor, request=self.request,
                                   retrieve_stored=lambda _: dict(self.response, status='failed'))
        self.assertEqual((cursor.sequence_number, cursor.terminal), (1, False))

    def test_cut_between_whole_managed_checkpoints(self):
        whole = self.response['output']
        later = [dict(x, id=x['id'] + 'b', call_id='b') for x in whole]
        saved = dict(self.response, status='failed', output=whole + later)
        frames = [dict(type='response.output_item.' + edge, item=item, output_index=i)
                  for i, item in enumerate(saved['output']) for edge in ('added', 'done')]
        frames.insert(4, dict(type='response.keep_alive'))
        frames.append(dict(type='response.failed', response=saved))
        events = [dict(item, sequence_number=seq) for seq, item in enumerate(frames, start=2)]
        for after, part in [(1, events[:5]), (5, events[4:])]:
            cursor = ResponseStreamCursor('r', after)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'budget'):
                read_response_terminal(part, cursor=cursor, request=self.request, retrieve_stored=lambda _: saved)
            self.assertFalse(cursor.terminal)
            cursor = ResponseStreamCursor('r', after)
            self.assertIs(read_response_terminal(part, cursor=cursor, request=dict(self.request, max_tool_calls=2),
                                                 retrieve_stored=lambda _: saved), saved)
            self.assertEqual(cursor.terminal, after == 5)

    def test_suffix_must_match_managed_output_before_advancing(self):
        events = [dict(type='response.output_item.done', sequence_number=5,
                       output_index=1, item=dict(self.result)),
                  dict(type='response.completed', sequence_number=6, response=self.response)]
        cursor = ResponseStreamCursor('r', 4)
        saved = dict(self.response, status='cancelled')
        opts = dict(cursor=cursor, request=self.request, retrieve_stored=lambda _: saved)
        self.assertIs(read_response_terminal(events[:1], **opts), saved)
        events[0]['item']['output'] = '{}'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events[:1], **opts)
        for status in ('failed', 'incomplete'):
            last = dict(events[-1], type='response.' + status, response=dict(self.response, status=status))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([events[0], last], cursor=cursor, request=self.request)
            self.assertEqual((cursor.sequence_number, cursor.terminal), (4, False))
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_terminal(events, cursor=cursor, request=self.request)
        self.assertEqual(cursor.sequence_number, 4)
        events[0]['item'] = self.result
        self.assertIs(read_response_terminal(events, cursor=cursor, request=self.request), self.response)
        self.assertEqual(cursor.sequence_number, 6)


class FileSearchReceipts(unittest.TestCase):
    def setUp(self):
        self.tool = dict(type='file_search', vector_store_ids=['vs_a'], max_num_results=2,
                         ranking_options=dict(score_threshold=0.75))
        self.request = dict(input='Find PLE', tools=[self.tool], include=['file_search_call.results'])
        self.hit = dict(file_id='file_x', filename='模型.md', text='PLE', score=0.9,
                        attributes={'approved': True, 'rank': 1, 'source': 'a'})
        self.item = dict(type='file_search_call', id='fs_a', status='completed',
                         queries=['PLE SSD'], results=[self.hit])

    def end(self, **item):
        return dict(object='response', id='r', status='completed', output=[dict(self.item, **item)])

    def test_cancel_reads_stored_search_even_for_a_redacted_subscription(self):
        from unittest.mock import Mock
        client = Mock()
        cancel = client.with_options.return_value.responses.cancel
        request = dict(self.request, include=[], background=True, stream=True)
        for status in ('completed', 'cancelled'):
            snapshot = dict(self.end(), id='resp_a', status=status, store=True, background=True, metadata={})
            cancel.return_value = snapshot
            self.assertIs(cancel_background_response(client, request, response_id='resp_a'), snapshot)
            cancel.assert_called_with('resp_a')
            checks = dict(request=request, response_id='resp_a', retrieval_include=CANCELLATION_INCLUDE)
            self.assertEqual(response_client_calls(snapshot, **checks), [])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search receipt'):
                read_response_resource(snapshot, **dict(checks, retrieval_include=[]))
            snapshot['output'][0]['results'] = None
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search receipt'):
                cancel_background_response(client, request, response_id='resp_a')
            self.assertIs(read_response_resource(snapshot, **dict(checks, retrieval_include=[])), snapshot)
        self.assertNotIn('web_search_call.results', CANCELLATION_INCLUDE)

    def test_search_echo_binds_initial_stores_and_slots(self):
        other = dict(self.tool, vector_store_ids=['vs_b'])
        tools = [self.tool, dict(type='web_search'), other]
        request = dict(self.request, tools=tools)
        resource = dict(self.end(), tools=deepcopy(tools))
        self.assertIs(read_response_resource(resource, request=request), resource)
        read_response_resource(self.end(), request=request)
        read_response_resource(resource)
        for returned in [[], tools[:2], tools[::-1], [tools[1], tools[0], tools[2]],
                         [*tools, other], [dict(self.tool, filters=None), *tools[1:]],
                         [dict(self.tool, ranking_options=dict(score_threshold=0.5)), *tools[1:]]]:
            with self.subTest(tools=returned), self.assertRaisesRegex(ResponseStreamProtocolError, 'search declaration'):
                read_response_resource(dict(resource, tools=returned), request=request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(self.end(), created_at=1), request=request)

    def test_visible_file_attributes_use_native_filter_types_and_order(self):
        attrs = {'rank': 3, 'text': '𐀀', 'approved': True}
        resource = self.end(results=[dict(self.hit, attributes=attrs)])
        for spec, valid in [
                (dict(key='rank', value=3.0), True),
                (dict(type='in', key='rank', value=['3', 3]), True),
                (dict(type='nin', key='approved', value=[1]), True),
                (dict(type='ne', key='approved', value=1), True),
                (dict(type='gt', key='text', value='\ue000'), True),
                (dict(type='and', filters=[]), True),
                (dict(type='or', filters=[]), False),
                (dict(type='gte', key='approved', value=1), False),
                (dict(type='ne', key='absent', value=''), False),
                (dict(type='nin', key='absent', value=[]), False),
                (dict(type='in', key='approved', value=[True]), False),
                (dict(type='and', filters=[dict(key='rank', value=3)] * 256), False)]:
            req = dict(self.request, tools=[dict(self.tool, filters=spec)])
            with self.subTest(spec=spec):
                if valid:
                    self.assertIs(read_response_resource(resource, request=req), resource)
                else:
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(resource, request=req)

    def test_one_live_declaration_must_explain_all_visible_hits(self):
        by_rank = dict(self.tool, filters=dict(key='rank', value=1))
        by_score = dict(self.tool, ranking_options=dict(score_threshold=0.95))
        other = dict(self.hit, attributes=dict(rank=2), score=1)
        resource = self.end(results=[self.hit, other])
        for tools in ([by_rank, by_score], [by_rank, dict(self.tool, filters=dict(key='rank', value=2))],
                      [dict(self.tool, vector_store_ids=[])]):
            req = dict(self.request, tools=tools)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search receipt'):
                read_response_resource(resource, request=req)
            read_response_resource(self.end(results=[]), request=req)
            read_response_resource(self.end(results=None), request=req, retrieval_include=[])
        req = dict(self.request, tools=[by_score, self.tool])
        self.assertIs(read_response_resource(resource, request=req), resource)

    def test_history_file_search_keeps_exact_thresholds_and_filters(self):
        opts = dict(request=dict(self.request, conversation='conv_a'))
        hit = dict(self.hit, score=0.7, attributes=dict(rank=0.7, approved=True))
        resource = dict(self.end(results=[hit]), conversation=dict(id='conv_a'), tools=self.request['tools'])
        tool = dict(self.tool, max_num_results=Decimal('1.0'),
                    ranking_options=dict(score_threshold=Decimal('0.7')))
        update = dict(type='additional_tools', role='developer', id='t', tools=[tool])
        opts['tool_history'] = dict(inherited=dict(conversation='conv_a', items=[update]))
        bound, above = Decimal('0.7'), Decimal('0.70000000000000001')
        for op, value, ok in [('gte', bound, True), ('gte', above, False),
                              ('eq', bound, True), ('lt', above, True),
                              ('in', ['a', bound], True), ('nin', [above], True),
                              ('in', [above], False), ('in', [True], False),
                              ('ne', Decimal('NaN'), False)]:
            tool['filters'] = dict(type='and', filters=[dict(type=op, key='rank', value=value)])
            with self.subTest(op=op, value=value):
                if ok:
                    self.assertIs(read_response_resource(resource, **opts), resource)
                else:
                    with self.assertRaises(ResponseStreamProtocolError):
                        read_response_resource(resource, **opts)
        del tool['filters']
        for limit, floor in [(True, bound), (Decimal('1.01'), bound),
                             (1, Decimal('0.71')), (1, Decimal('Infinity')), (1, Decimal('NaN'))]:
            tool.update(max_num_results=limit, ranking_options=dict(score_threshold=floor))
            with self.subTest(limit=limit, floor=floor), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, **opts)

    def test_history_file_search_compares_the_original_decimal_floor(self):
        request = dict(self.request, previous_response_id='resp_a')
        row = dict(self.tool, ranking_options=dict(score_threshold=Decimal('0.70000000000000001')))
        record = dict(id='t', type='additional_tools', role='developer', tools=[row])
        history = dict(inherited=dict(previous_response_id='resp_a', items=[record]))
        for score, valid in [(0.7, False), (0.7000000000000001, True), (1, True)]:
            reply = dict(self.end(results=[dict(self.hit, score=score)]), previous_response_id='resp_a',
                         tools=request['tools'])
            with self.subTest(score=score):
                if valid:
                    self.assertIs(read_response_resource(reply, request=request, tool_history=history), reply)
                else:
                    with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search receipt'):
                        read_response_resource(reply, request=request, tool_history=history)

    def test_history_replaces_first_search_slot_only(self):
        narrowed = dict(self.tool, max_num_results=1)
        resource = dict(self.end(results=[self.hit, self.hit]), tools=[self.tool])

        def update(*tools):
            return dict(role='developer', type='additional_tools', tools=list(tools))

        def check(*items):
            request = dict(self.request, input=list(items), tools=resource['tools'])
            return read_response_resource(resource, request=request)

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search receipt'):
            check(update(self.tool), update(narrowed))
        self.assertIs(check(update(narrowed), update(self.tool)), resource)
        resource['tools'].append(dict(self.tool, vector_store_ids=['vs_b']))
        self.assertIs(check(update(narrowed)), resource)

    def test_search_pins_settings_before_first_event(self):
        cursor = ResponseStreamCursor()

        def events():
            self.tool['vector_store_ids'][0] = 'vs_changed'
            yield dict(type='response.created', sequence_number=0,
                       response=dict(id='r', tools=[self.tool]))

        with self.assertRaisesRegex(ResponseStreamProtocolError, 'search declaration'):
            read_response_terminal(events(), request=self.request, cursor=cursor)
        self.assertIsNone(cursor.response_id)
        self.assertIsNone(cursor.sequence_number)

    def test_recovery_checks_search_numbers_before_sdk_coercion(self):
        from tools.serve_responses.stream_client import _checked_recovery_json, _RecoveryRecords, _requested_searches
        from unittest.mock import Mock
        pins = _requested_searches(self.request, 'r')
        for count in (2.0, '2', True, 2.1):
            body = dict(tools=[dict(self.tool, max_num_results=count)])
            data = json.dumps(body).encode()
            frame = b'data: {"type":"response.completed","response":' + data + b'}\n\n'
            wire = SimpleNamespace(status_code=200, headers={'content-type': 'application/json'}, content=data)
            raw = SimpleNamespace(http_response=wire, parse=Mock())
            records = _RecoveryRecords('r', pins)
            if count == 2:
                self.assertIs(_checked_recovery_json(raw, 'r', pins), raw.parse.return_value)
                self.assertEqual(list(records.feed(frame)), [frame])
                continue
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'search declaration'):
                _checked_recovery_json(raw, 'r', pins)
            raw.parse.assert_not_called()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'search declaration'):
                list(records.feed(frame))

    def test_recovery_checks_raw_file_scores_before_coercion(self):
        from tools.serve_responses.stream_client import _checked_recovery_json, _RecoveryRecords
        from unittest.mock import Mock
        item = json.dumps(dict(self.item, results=[dict(self.hit, score='TOKEN')])).encode()
        for token in [b'0.7', b'0.69999999999999996', b'1.0', b'0.99999999999999999',
                      b'1.00000000000000001', b'"0.7"', b'true', b'-1e-400']:
            raw_item = item.replace(b'"TOKEN"', token)
            wire = SimpleNamespace(status_code=200, headers={'content-type': 'application/json'},
                                   content=b'{"object":"response","output":[' + raw_item + b']}')
            raw = SimpleNamespace(http_response=wire, parse=Mock())
            event = b'data: {"type":"response.output_item.done","item":' + raw_item + b'}\n\n'
            records = _RecoveryRecords('r')
            with self.subTest(token=token):
                if token in (b'0.7', b'0.69999999999999996', b'1.0'):
                    self.assertIs(_checked_recovery_json(raw, 'r'), raw.parse.return_value)
                    self.assertEqual(list(records.feed(event)), [event])
                    continue
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search score'):
                    _checked_recovery_json(raw, 'r')
                raw.parse.assert_not_called()
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'file search score'):
                    list(records.feed(event))

    def test_recovery_preserves_visible_attribute_decimals(self):
        from tools.serve_responses.stream_client import _checked_recovery_json, _RecoveryRecords
        from unittest.mock import Mock
        item = json.dumps(dict(self.item, results=[dict(self.hit, attributes=dict(rank='TOKEN'))])).encode()
        for token in (b'1e23', b'9007199254740992', b'9007199254740993', b'3.00000000000000001'):
            raw_item = item.replace(b'"TOKEN"', token)
            wire = SimpleNamespace(status_code=200, headers={'content-type': 'application/json'},
                                   content=b'{"object":"response","output":[' + raw_item + b']}')
            raw = SimpleNamespace(http_response=wire, parse=Mock())
            event = b'data: {"type":"response.output_item.done","item":' + raw_item + b'}\n\n'
            records = _RecoveryRecords('r')
            if token in (b'1e23', b'9007199254740992'):
                self.assertIs(_checked_recovery_json(raw, 'r'), raw.parse.return_value)
                self.assertEqual(list(records.feed(event)), [event])
                continue
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Inexact file search attribute'):
                _checked_recovery_json(raw, 'r')
            raw.parse.assert_not_called()
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Inexact file search attribute'):
                list(records.feed(event))

    def test_projection_can_change_on_get_only(self):
        hidden = dict(self.request, include=[])
        for options, value in [(dict(request=hidden), None),
                               (dict(request=self.request), [self.hit]),
                               (dict(request=hidden, retrieval_include=self.request['include']), [self.hit]),
                               (dict(request=self.request, retrieval_include=[]), None)]:
            response = self.end(results=value)
            self.assertIs(read_response_resource(response, **options), response)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.end(results=[] if value is None else None), **options)
        read_response_resource(self.end(results=[]), request=self.request)
        read_response_resource(self.end(results=None, status='incomplete'), request=self.request)
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.end(status='incomplete'), request=self.request)

    def test_visible_queries_and_rows_match_native_contract(self):
        for queries in ([], [''], ['a'] * 17, ['你' * 21846], [False], ['x', '\ud800']):
            with self.subTest(queries=repr(queries)[:25]), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.end(queries=queries), request=self.request)
        for change in (dict(file_id='f'), dict(filename=''), dict(score=True), dict(score=-0.1),
                       dict(score=1.1), dict(score=0.7), dict(text=''), dict(text=3),
                       dict(attributes={'nested': {}}), dict(attributes={'key': '𐀀' * 513})):
            with self.subTest(field=list(change)), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.end(results=[dict(self.hit, **change)]), request=self.request)
        # Different chunks of the same file are valid. Limits must match a single declaration.
        hits = [self.hit, dict(self.hit, text='second', score=0.85, attributes=None)]
        read_response_resource(self.end(results=hits), request=self.request)
        tools = [dict(self.tool, max_num_results=1),
                 dict(self.tool, ranking_options=dict(score_threshold=0.95))]
        for setup in (dict(self.request, tools=tools), dict(self.request, tools=[])):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.end(results=hits), request=setup)

    def test_partial_terminal_does_not_relax_file_visibility(self):
        for terminal in [dict(status='failed', error=dict(code='server_error', message='failure')),
                         dict(status='incomplete', incomplete_details=dict(reason='max_output_tokens')),
                         dict(status='cancelled')]:
            resource = dict(self.end(), **terminal)
            read_response_resource(resource, request=self.request)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=self.request, retrieval_include=[])

    def test_consistent_file_identity_across_chunks_and_searches(self):
        second = dict(self.hit, text='Another chunk', attributes=None, score=0.85)
        for grouped in (True, False):
            resource = self.end(results=[self.hit])
            if grouped:
                resource['output'][0]['results'].append(second)
            else:
                resource['output'].append(dict(self.item, id='fs_b', results=[second]))
            read_response_resource(resource, request=self.request)
            bad = deepcopy(resource)
            bad['output'][-1]['results'][-1]['filename'] = 'different.md'
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(bad, request=self.request)

    def test_hidden_hits_preserve_native_file_identity(self):
        def message(identity, file_id, name):
            text = '📄 [file:' + file_id + ']'
            ref = dict(type='file_citation', file_id=file_id, filename=name, index=len(text))
            part = dict(type='output_text', text=text, annotations=[ref])
            return dict(type='message', id=identity, role='assistant', status='completed', content=[part])
        request = dict(self.request, include=[])
        key = 'file_' + 'x' * 123
        resource = self.end(results=None)
        resource['output'].append(message('m1', key, '甲'))
        for file_id, name in [(key, '甲'), ('file_other', '乙')]:
            resource['output'][2:] = [message('m2', file_id, name)]
            read_response_resource(resource, request=request)
        for file_id, name in [(key, '乙'), ('vs_a', '甲'), ('file_a/b', '甲'),
                              ('file_文', '甲'), (key+'x', '甲')]:
            resource['output'][2:] = [message('m2', file_id, name)]
            with self.subTest(file=file_id), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=request)

    def test_file_citations_use_previous_hits_and_unicode_positions(self):
        text = '📄 模型[file:file_x]。'
        ref = dict(type='file_citation', file_id='file_x', filename='模型.md', index=len(text)-1)
        part = dict(type='output_text', text=text, annotations=[ref])
        message = dict(type='message', id='m', role='assistant', status='completed', content=[part])
        resource = self.end()
        resource['output'].append(message)
        read_response_resource(resource, request=self.request)
        for edit in (dict(index=len(text)), dict(filename='other'), dict(file_id='file_other')):
            part['annotations'] = [dict(ref, **edit)]
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=self.request)
        part['annotations'] = [ref]
        resource['output'].reverse()
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(resource, request=self.request)

    def test_done_receipt_pinned_before_sdk_reuses_objects(self):
        for field in ('queries', 'text', 'score', 'attributes', 'filename'):
            item = deepcopy(self.item)

            def events():
                yield dict(type='response.created', response=dict(id='r'), sequence_number=0)
                yield dict(type='response.output_item.added', output_index=0, sequence_number=1,
                           item=dict(item, queries=[], results=None, status='in_progress'))
                for i, phase in enumerate(('in_progress', 'searching', 'completed'), start=2):
                    yield dict(type='response.file_search_call.' + phase,
                               output_index=0, item_id='fs_a', sequence_number=i)
                yield dict(type='response.output_item.done', output_index=0, item=item, sequence_number=5)
                if field == 'queries':
                    item['queries'][0] = 'changed'
                elif field == 'attributes':
                    item['results'][0]['attributes']['rank'] = 3
                else:
                    item['results'][0][field] = 0.8 if field == 'score' else 'changed'
                yield dict(type='response.completed', sequence_number=6, response=self.end(**item))

            cursor = ResponseStreamCursor('r')
            with self.subTest(field=field), self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal(events(), request=self.request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 0)
            self.assertFalse(cursor.terminal)


class WebSearchReceipts(unittest.TestCase):
    def setUp(self):
        self.page = 'https://news.example.org/page'
        self.hit = dict(type='image_result', image_url='https://cdn.example.org/one', source_website_url=self.page,
                        thumbnail_url=None, thumbnail_width=64, image_height=720, caption='路线')
        self.action = dict(type='search', query='路线', queries=['路线', 'PLE'],
                           sources=[dict(type='url', url=self.page)])
        self.item = dict(type='web_search_call', id='ws_x', status='completed', action=self.action, results=[self.hit])
        self.resource = dict(object='response', id='r', status='completed', output=[self.item])
        self.tool = dict(type='web_search', search_context_size='low', filters=dict(allowed_domains=['EXAMPLE.org.']),
                         search_content_types=['text', 'image'], image_settings=dict(caption=True, max_results=1))
        self.req = dict(input='query', tools=[self.tool], include=['web_search_call.action.sources',
                                                                 'web_search_call.results'])

    def read(self, **options):
        return read_response_resource(self.resource, request=self.req, **options)

    def test_web_image_sources_share_one_policy(self):
        self.read()
        self.hit['image_url'] = 'https://cdn.test/one'
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        # The other declaration allows this image but not its source page.
        self.req['tools'].append(dict(self.tool, filters=dict(allowed_domains=['cdn.test'])))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        self.tool['filters']['allowed_domains'].append('cdn.test')
        self.read()
        self.tool['filters']['blocked_domains'] = ['cdn.test']
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()

    def test_web_search_declaration_alias_and_nested_options(self):
        self.resource['tools'] = [dict(reversed(list(self.tool.items())))]
        self.read()
        for change in (dict(filters=dict(allowed_domains=['news.example.org'])),
                       dict(image_settings=dict(max_results=1, caption=False)),
                       dict(external_web_access=False), dict(user_location=None),
                       dict(type='web_search_2025_08_26')):
            self.resource['tools'] = [dict(self.tool, **change)]
            with self.subTest(change=change), self.assertRaisesRegex(ResponseStreamProtocolError, 'search declaration'):
                self.read()

    def test_web_search_history_matches_exact_type(self):
        other = dict(self.tool, filters=dict(allowed_domains=['different.test']))
        self.resource['tools'] = [self.tool]
        self.req['input'] = [dict(type='additional_tools', role='developer', tools=[other])]
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'web search receipt'):
            self.read()
        other['type'] = 'web_search_2025_08_26'
        self.read()

    def test_independent_projections_and_metadata(self):
        self.assertIs(self.read(), self.resource)
        self.assertIs(read_response_resource(self.resource), self.resource)
        for selection in ([], self.req['include'][:1], self.req['include'][1:]):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(retrieval_include=selection)
        for change in (dict(thumbnail_url='missing'), dict(thumbnail_width='64'), dict(image_height=True),
                       dict(source_website_url=self.page + '2'), dict(caption='汉' * 1366), dict(extra=1)):
            self.item['results'] = [dict(self.hit, **change)]
            with self.subTest(change=next(iter(change))), self.assertRaises(ResponseStreamProtocolError):
                self.read()
        self.item['results'] = []
        self.read()

    def test_page_commands_and_skipped_search(self):
        self.item['results'] = []
        for kind in ('open_page', 'find_in_page'):
            action = dict(type=kind, url=self.page)
            if kind == 'find_in_page':
                action['pattern'] = '查'
            self.item['action'] = action
            self.read()
            for edit in (dict(sources=[]), dict(pattern=''), dict(url='file:///tmp/test'),
                         dict(url='http://user@example.org/'), dict(url='https://example.org:0/'),
                         dict(url='https://notexample.org/'), dict(url='https://example.org/a#b')):
                self.item['action'] = dict(action, **edit)
                with self.assertRaises(ResponseStreamProtocolError):
                    self.read()
        self.item.update(action=dict(self.action, sources=[]), status='incomplete', results=None)
        self.read()
        self.item['results'] = []
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()

    def test_entire_selected_declaration_applies(self):
        self.item['results'] = [self.hit, dict(self.hit, image_url='https://cdn.example.org/two')]
        self.req['tools'].append(dict(self.tool, image_settings=dict(max_results=2, caption=False)))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        self.req['tools'][1]['image_settings']['caption'] = True
        self.read()
        self.req['tool_choice'] = dict(type='web_search_preview')
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        del self.req['tool_choice']
        self.req['tools'] = []
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()

    def test_search_bounds_and_later_failure(self):
        self.action['sources'] *= 5
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        self.action['sources'] = self.action['sources'][:1]
        self.tool['filters']['blocked_domains'] = ['news.example.org']
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        self.tool['filters']['blocked_domains'] = []
        self.resource.update(status='incomplete', incomplete_details=dict(reason='max_output_tokens'))
        self.read()
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(retrieval_include=[])

    def test_citation_markers_and_prior_context(self):
        def marker(url):
            return '[source](<' + url + '>)'

        other = 'https://a.example.org/'
        first, second = marker(self.page), marker(other)
        text = '📄' + first + '、' + second
        refs = [dict(type='url_citation', url=other, title='A', start_index=2+len(first), end_index=len(text)),
                dict(type='url_citation', url=self.page, title='B', start_index=1, end_index=1+len(first))]
        part = dict(type='output_text', text=text, annotations=refs)
        self.resource['output'].append(dict(type='message', id='m', role='assistant',
                                            status='completed', content=[part]))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()
        self.req['previous_response_id'] = 'resp_prior'
        self.resource['previous_response_id'] = 'resp_prior'
        self.read()
        del self.req['previous_response_id']
        del self.resource['previous_response_id']
        self.action['sources'].append(dict(type='url', url=other))
        self.read()
        refs[1]['start_index'] += 1
        with self.assertRaises(ResponseStreamProtocolError):
            self.read()

    def test_stream_pins_action_and_result_before_sdk_mutation(self):
        def events():
            yield dict(type='response.created', response=dict(id='r'), sequence_number=0)
            yield dict(type='response.output_item.added', output_index=0, sequence_number=1,
                       item=dict(self.item, action=dict(self.action, sources=[]),
                                 results=None, status='in_progress'))
            for i, phase in enumerate(('in_progress', 'searching', 'completed'), start=2):
                yield dict(type='response.web_search_call.' + phase, output_index=0, item_id='ws_x', sequence_number=i)
            yield dict(type='response.output_item.done', output_index=0, item=self.item, sequence_number=5)
            self.hit['image_height'] += 1
            yield dict(type='response.completed', sequence_number=6, response=self.resource)

        cursor = ResponseStreamCursor('r')
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'snapshot'):
            read_response_terminal(events(), request=self.req, cursor=cursor)
        self.assertEqual(cursor.sequence_number, 0)
        self.assertFalse(cursor.terminal)


class ExecutionReceipts(unittest.TestCase):
    def setUp(self):
        self.request = dict(input='read', tools=[dict(type='shell', environment=dict(
            type='container_reference', container_id='box'))])
        self.rows = [dict(stdout='📄Q', stderr='!', outcome=dict(type='exit', exit_code=7)),
                     dict(stdout='', stderr='', outcome=dict(type='timeout'))]
        self.action = dict(commands=['one', 'two'], max_output_length=3, timeout_ms=50)
        self.call = dict(type='shell_call', id='s', call_id='c', status='completed', action=self.action,
                         environment=dict(type='container_reference', container_id='box'))
        self.item = dict(type='shell_call_output', id='o', call_id='c', status='completed',
                         output=self.rows, max_output_length=3)
        self.end = dict(object='response', id='r', status='completed', output=[self.call, self.item])

    def test_unpaired_direct_shell_cannot_authorize_a_structured_answer(self):
        request = dict(self.request, text=dict(format=dict(type='json_object')))
        answer = dict(type='message', id='m', role='assistant', status='completed',
                      content=[dict(type='output_text', text='{"n":3}', annotations=[])])
        full = dict(self.end, output=[self.call, self.item, answer])
        self.assertEqual(response_structured_text(full, request=request), '{"n":3}')
        for caller in (None, dict(type='direct')):
            bad = dict(full, output=[dict(self.item, caller=caller), answer])
            with self.assertRaises(ResponseStreamProtocolError):
                response_structured_text(bad, request=request)
            for lookup in (True, False):
                cursor = ResponseStreamCursor('r', 8)
                event = dict(type='response.completed', sequence_number=9, response=bad)
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_terminal([] if lookup else [event], request=request, cursor=cursor,
                                           retrieve_stored=lambda _: bad)
                self.assertFalse(cursor.terminal)
                self.assertEqual(cursor.sequence_number, 8)

    def test_only_a_prior_unsettled_program_dispatch_can_omit_the_shell_call(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        call = dict(self.call, caller=caller)
        result = dict(self.item, caller=caller)
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='ok')
        resource = dict(self.end, output=[result, end])
        request = dict(input=[parent, call])
        self.assertIs(read_response_resource(resource, request=request), resource)
        opaque = dict(resource, previous_response_id='r0')
        self.assertIs(read_response_resource(opaque, request=dict(previous_response_id='r0')), opaque)
        known = dict(previous_response_id='r0')
        receipt = dict(opaque, output=[call, result, end])
        self.assertIs(read_response_resource(receipt, request=known), receipt)
        for status in ('completed', 'failed', 'incomplete'):
            late = dict(opaque, output=[call, end, result], status=status)
            if status == 'failed':
                late['error'] = dict(code='server_error', message='failed later')
            if status == 'incomplete':
                late['incomplete_details'] = dict(reason='max_output_tokens')
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(late, request=known)
        reference = dict(input=[parent, dict(type='item_reference', id='s')])
        history = dict(referenced_items=[call])
        self.assertIs(read_response_resource(resource, request=reference, tool_history=history), resource)
        for change in (dict(commands=['one']), dict(max_output_length=4), dict(timeout_ms=None)):
            changed = dict(call, action=dict(self.action, **change))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=reference, tool_history=dict(referenced_items=[changed]))
        for items in ([parent], [parent, dict(call, call_id='other')], [parent, call, result],
                      [parent, call, call], [parent, dict(call, environment=dict(type='local'))],
                      [parent, dict(call, caller=dict(type='program', caller_id='other'))]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=dict(input=items))
        for items in ([parent, result, end], [result, parent, end], [end, result]):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(opaque, output=items), request=dict(previous_response_id='r0'))

    def test_visible_program_history_orders_and_settles_commands(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        call = dict(self.call, caller=caller, action=dict(self.action, timeout_ms=50.0, max_output_length=3.0))
        result = dict(self.item, caller=caller)
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='ok')
        ref = dict(type='item_reference', id='unknown')
        other = dict(call, call_id='other')
        opaque = dict(previous_response_id='r0')

        def read(items, output, **extra):
            return read_response_resource(dict(self.end, output=output, **extra), request=dict(input=items, **extra))

        for items, output in [([call], [result]), ([call, parent], [result, end]),
                              ([ref, parent, other], [result, end]), ([parent, call], [end]),
                              ([parent, call], [dict(result, call_id='other'), end]),
                              ([parent, call], [dict(result, call_id='run'), end]),
                              ([ref, parent, call, other], [result, end]),
                              ([parent, call, dict(type='function_call', call_id='c')], [result, end])]:
            with self.assertRaises(ResponseStreamProtocolError):
                read(items, output)
        with self.assertRaises(ResponseStreamProtocolError):
            read([parent, call], [dict(result, call_id='other'), end], **opaque)
        read([parent, call], [result, end])
        read([parent, ref], [result, end])
        read([parent, call], [dict(end, status='incomplete', result='{"error":"program_call_budget_exhausted"}')])
        for limit in (True, -1, 1.5, 2**31):
            with self.assertRaises(ResponseStreamProtocolError):
                read([parent, dict(call, action=dict(self.action, timeout_ms=limit))], [result, end])

    def test_shell_owners_survive_late_failure(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        call, item = dict(self.call, caller=caller), dict(self.item, caller=caller)
        request = dict(input='go', tools=[dict(type='programmatic_tool_calling'),
                                          dict(type='shell', allowed_callers=['programmatic'])])
        failed = dict(self.end, status='failed', error=dict(code='server_error', message='failed'))
        self.assertIs(read_response_resource(failed, request=self.request), failed)
        for rows in ([call, item], [call, item, parent],
                     [parent, dict(call, call_id='run'), dict(item, call_id='run')]):
            cursor = ResponseStreamCursor('r', 8)
            event = dict(type='response.failed', sequence_number=9, response=dict(failed, output=rows))
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([event], request=request, cursor=cursor)
            self.assertEqual((cursor.terminal, cursor.sequence_number), (False, 8))
        for env in (dict(type='local'), dict(type='container_reference', container_id='wrong')):
            for resource in (self.end, failed):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(resource, request=dict(input='go', tools=[dict(type='shell', environment=env)]))

    def test_program_keeps_one_workspace_after_consumption(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        call = dict(self.call, caller=caller)
        item = dict(self.item, caller=caller)
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='ok')
        second = dict(call, id='s2', call_id='c2')
        changed = dict(second, environment=dict(type='container_reference', container_id='other'))
        other = dict(item, id='o2', call_id='c2')
        tools = [dict(type='programmatic_tool_calling'), dict(type='shell', allowed_callers=['programmatic'])]

        def read(history, output, declarations=tools):
            return read_response_resource(dict(self.end, output=output), request=dict(input=history, tools=declarations))

        for history, prefix in [([], [parent, call, item]), ([parent, call, item], [])]:
            read(history, prefix + [second, other, end])
            with self.assertRaises(ResponseStreamProtocolError):
                read(history, prefix + [changed, other, end])
        new_parent = dict(parent, id='p2', call_id='run2')
        owner = dict(caller, caller_id='run2')
        read([], [parent, call, item, end, new_parent, dict(changed, caller=owner), dict(other, caller=owner)])
        read([parent, call, item], [second, other, end], [])
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(dict(self.end, output=[item, end], previous_response_id='r0'),
                                   request=dict(previous_response_id='r0', tools=[tools[0], dict(
                                       tools[1], environment=dict(type='local'))]))
        for bad in (dict(item, caller=owner), dict(item, status='incomplete'), dict(item, output=self.rows[:1])):
            with self.assertRaises(ResponseStreamProtocolError):
                read([parent, call, bad], [end])
        with self.assertRaises(ResponseStreamProtocolError):
            read([parent, call], [item, end], [tools[0], dict(tools[1], environment=changed['environment'])])

    def test_cursor_binds_shell_history_and_consumption(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        call, result = dict(self.call, caller=caller), dict(self.item, caller=caller)
        saved = dict(self.end, output=[result])
        request = dict(input=[parent, call])
        created = dict(type='response.created', sequence_number=0, response=dict(id='r'))
        for previous in ([parent, call], [parent, call, result],
                         [parent, dict(call, action=dict(self.action, max_output_length=8))],
                         [parent, dict(call, action=dict(self.action, commands=['other', 'two']))]):
            cursor = ResponseStreamCursor('r')
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'before a terminal'):
                read_response_terminal([created], request=dict(input=previous), cursor=cursor)
            def resume():
                return read_response_terminal([], request=request, cursor=cursor, retrieve_stored=lambda _: saved)
            if previous == request['input']:
                self.assertIs(resume(), saved)
            else:
                with self.assertRaisesRegex(ResponseStreamProtocolError, 'changed'):
                    resume()
            self.assertEqual((cursor.terminal, cursor.sequence_number), (False, 0))

    def test_shell_command_pair_and_character_budget(self):
        read_response_resource(self.end, request=self.request)
        for edits in (dict(timeout_ms=None), dict(commands=['one']), dict(max_output_length=4)):
            self.call['action'] = dict(self.action, **edits)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(self.end, request=self.request)
        self.call['action'] = self.action
        self.rows[0]['stderr'] = '!!'
        with self.assertRaises(ResponseStreamProtocolError):
            read_response_resource(self.end, request=self.request)

    def test_interrupted_shell_keeps_seen_commands_and_committed_channels(self):
        output = dict(self.item, status='incomplete', output=[])
        partial = dict(self.end, status='failed', output=[self.call, output],
                       error=dict(code='server_error', message='stopped'))
        fragment = dict(type='response.shell_call_output_content.delta', item_id='o', output_index=1,
                        command_index=0, sequence_number=9, delta=dict(stdout='Q', stderr='!'))
        row = dict(type='response.shell_call_output_content.done', item_id='o', output_index=1,
                   command_index=0, sequence_number=10, output=self.rows[:1])
        close = dict(type='response.output_item.done', output_index=1, item=output, sequence_number=10)
        retained = dict(partial, output=[self.call, dict(output, output=self.rows[:1])])
        def read(events, resource, bad=False):
            cursor = ResponseStreamCursor('r', 8)
            def lookup():
                return read_response_terminal(events, request=self.request, cursor=cursor,
                                              retrieve_stored=lambda _: resource)
            if bad:
                with self.assertRaises(ResponseStreamProtocolError):
                    lookup()
            else:
                self.assertIs(lookup(), resource)
            self.assertEqual((cursor.terminal, cursor.sequence_number), (False, 8))
        read([fragment], partial)
        read([dict(fragment, delta=dict(stdout='📄Q', stderr='!!'))], partial, True)
        single = dict(self.call, action=dict(self.action, commands=['only']))
        extra = dict(fragment, command_index=1, sequence_number=11)
        read([fragment, row, extra], dict(retained, output=[single, retained['output'][1]]), True)
        read([fragment], dict(partial, output=[self.call, dict(output, max_output_length=4)]), True)
        read([fragment, close], partial)
        read([fragment, row], retained)
        read([fragment, row], partial, True)
        read([dict(fragment, command_index=1)], partial, True)
        read([fragment, row, dict(fragment, command_index=1, sequence_number=11)], retained)
        read([dict(fragment, delta=dict(stderr='?')), row], retained, True)
        read([dict(fragment, delta=dict(stdout='wrong'))], retained, True)
        opened = dict(type='response.output_item.added', output_index=1, sequence_number=9,
                      item=dict(output, status='in_progress', call_id='wrong'))
        read([opened], partial, True)
        command = dict(type='response.shell_call_command.delta', output_index=0,
                       command_index=0, sequence_number=9, delta='one')
        read([command], partial)
        read([dict(command, delta='wrong')], partial, True)
        projected = SimpleNamespace(**command, model_fields_set=set(command), item_id=None, model_extra={})
        read([projected], partial)
        for foreign in (None, 'other'):
            read([dict(command, item_id=foreign)], partial, True)
            projected.model_extra['item_id'] = foreign
            read([projected], partial, True)

    def test_interrupted_execution_cannot_still_be_running(self):
        partial = dict(self.end, status='failed', error=dict(code='server_error', message='stopped'))
        code = dict(type='code_interpreter_call', id='ci', container_id='box', code='value', outputs=None)
        for items in ([dict(self.call, status='in_progress')],
                      [self.call, dict(self.item, status='in_progress', call_id='other')],
                      [dict(code, status='in_progress')], [dict(code, status='interpreting')]):
            with self.subTest(items=items), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(partial, output=items))

    def test_consumed_program_output_inherits_budget_and_settles_once(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        call = dict(self.call, caller=caller)
        result = dict(self.item, caller=caller)
        del result['max_output_length']
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='ok')
        resource = dict(self.end, output=[end])
        history = [parent, call, result]
        self.assertIs(read_response_resource(resource, request=dict(input=history)), resource)
        smaller = dict(call, action=dict(self.action, max_output_length=2))
        local = dict(smaller, environment=dict(type='local'))
        direct = dict(smaller, caller=dict(type='direct'))
        direct_result = dict(result, caller=dict(type='direct'))
        for items in ([parent, local, result], [dict(type='item_reference', id='hidden'), result],
                      [dict(type='item_reference', id='hidden'), call, result]):
            self.assertIs(read_response_resource(resource, request=dict(input=items)), resource)
        for items in ([parent, smaller, result], [*history, dict(result, id='again')],
                      [parent, smaller, dict(smaller, id='again'), result],
                      [parent, dict(call, call_id=None), result], [parent, call, dict(result, call_id=None)],
                      [parent, result], [call, parent, result], [direct, direct_result, parent],
                      [direct, direct_result, dict(direct_result, id='again'), parent],
                      [parent, call, result, dict(call, id='again')],
                      [parent, call, direct_result], [parent, dict(type='item_reference', id='hidden'),
                                                      result, dict(result, id='again')],
                      [*history, dict(result, id='again', caller=dict(type='program', caller_id='other'))]):
            with self.subTest(items=items), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=dict(input=items))

    def test_program_shell_history_distinguishes_local_and_missing_environment(self):
        parent = dict(type='program', id='p', call_id='run', code='text(1)', fingerprint='fp')
        caller = dict(type='program', caller_id='run')
        result = dict(self.item, caller=caller)
        end = dict(type='program_output', id='po', call_id='run', status='completed', result='ok')
        resource = dict(self.end, output=[end])
        base = dict(self.call, caller=caller)
        del base['environment']
        for call in (base, dict(base, environment=None), dict(base, environment=dict(type='auto')),
                     dict(base, environment=dict(type='local', container_id='box'))):
            with self.subTest(call=call), self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=dict(input=[parent, call, result]))
        for call in (dict(base, caller=None), dict(base, caller=None, environment=None)):
            request = dict(input=[call, self.item, parent])
            self.assertIs(read_response_resource(resource, request=request), resource)

    def test_shell_suffix_and_early_lookup(self):
        def frame(step, i, command, **data):
            return dict(type='response.shell_call_output_content.' + step, sequence_number=i,
                        output_index=1, command_index=command, item_id='o', **data)

        events = [frame('delta', 9, 0, delta=dict(stdout='Q', stderr='!')),
                  frame('done', 10, 0, output=[self.rows[0]]),
                  frame('done', 11, 1, output=[self.rows[1]]),
                  dict(type='response.output_item.done', sequence_number=12, output_index=1, item=self.item),
                  dict(type='response.completed', sequence_number=13, response=self.end)]
        for n in (1, 2, 3, 4, 5):
            cursor = ResponseStreamCursor('r', 8)
            self.assertIs(read_response_terminal(events[:n], request=self.request, cursor=cursor,
                                                 retrieve_stored=lambda _: self.end), self.end)
            self.assertEqual(cursor.terminal, n == 5)
        for delta in (dict(stdout='X'), dict(stdout=''), dict(stderr='?'), dict(other='!')):
            cursor = ResponseStreamCursor('r', 8)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_terminal([dict(events[0], delta=delta), *events[1:]],
                                       request=self.request, cursor=cursor)
            self.assertEqual(cursor.sequence_number, 8)

    def test_interrupted_interpreter_checks_code_and_identity(self):
        request = dict(input='read', tools=[dict(type='code_interpreter', container=dict(type='auto'))])
        item = dict(type='code_interpreter_call', id='ci', container_id='box', code='value', outputs=None,
                    status='incomplete')
        saved = dict(self.end, status='failed', error=dict(code='server_error', message='error'), output=[item])
        opening = dict(item, status='in_progress', code=None)
        start = dict(type='response.output_item.added', item=opening, sequence_number=4, output_index=0)
        progress = dict(type='response.code_interpreter_call.in_progress', item_id='ci', output_index=0, sequence_number=5)
        delta = dict(progress, type='response.code_interpreter_call_code.delta', sequence_number=6, delta='value')
        end = dict(progress, type='response.code_interpreter_call_code.done', sequence_number=7, code='value')
        def read(events):
            previous = events[0]['sequence_number'] - 1
            cursor = ResponseStreamCursor('r', previous)
            try:
                return read_response_terminal(events, cursor=cursor, request=request, retrieve_stored=lambda _: saved)
            finally:
                self.assertEqual((cursor.terminal, cursor.sequence_number), (False, previous))
        self.assertIs(read([start, progress, delta, end]), saved)
        self.assertIs(read([progress, delta, end]), saved)
        self.assertIs(read([dict(delta, delta='alue'), end]), saved)
        for events in ([start, progress, dict(delta, delta='wrong')], [start, progress, delta, dict(end, code='other')],
                       [progress, dict(delta, delta='alue')], [progress, dict(delta, delta='alue'), end],
                       [dict(start, item=dict(opening, container_id='other'))],
                       [start, dict(progress, type='response.code_interpreter_call.completed')]):
            with self.assertRaises(ResponseStreamProtocolError):
                read(events)

    def test_interpreter_projection_owner_and_late_failure(self):
        logs = [dict(type='logs', logs='异常\n')]
        item = dict(type='code_interpreter_call', id='ci', code='raise Exception()', status='failed',
                    container_id='box', outputs=logs)
        req = dict(input='run', tools=[dict(type='code_interpreter', container='box')])
        response = dict(self.end, output=[item])
        selection = ['code_interpreter_call.outputs']
        for terminal in ({}, dict(status='cancelled')):
            resource = dict(response, **terminal)
            read_response_resource(resource, request=req, retrieval_include=selection)
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(resource, request=req)
        for edit in (dict(container_id='wrong'), dict(outputs=None), dict(outputs=logs * 2),
                     dict(outputs=[dict(type='logs', logs='a' * ((68 << 10) + 1))])):
            with self.assertRaises(ResponseStreamProtocolError):
                read_response_resource(dict(response, output=[dict(item, **edit)]),
                                       request=req, retrieval_include=selection)


class DelegatedResultTests(unittest.TestCase):
    request = dict(input='delegate', multi_agent=dict(enabled=True))
    target = 'root/reader'
    done = dict(agent_name=target, parent='root', status='completed', output='37')
    child = dict(type='message', id='m', status='completed', role='assistant',
                 agent=dict(agent_name=target), content=[dict(type='output_text', text='37', annotations=[])])

    def pair(self, action, args, value, owner='root'):
        ident = dict(call_id=action, agent=dict(agent_name=owner), action=action)
        call = dict(ident, type='multi_agent_call', id='a_' + action, arguments=json.dumps(args))
        part = dict(type='output_text', text=value if isinstance(value, str) else json.dumps(value))
        return call, dict(ident, type='multi_agent_call_output', id='b_' + action, output=[part])

    def read(self, *items):
        end = dict(object='response', id='r', status='completed', output=list(items))
        self.assertIs(read_response_resource(end, request=self.request), end)

    def test_original_tool_choice_required_accepts_agent_receipts(self):
        self.request = dict(self.request, tool_choice='required')
        self.read(*self.pair('list_agents', {}, dict(agents=[])))
        with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required'):
            self.read()
        self.request['tools'] = [dict(type='function', name='other')]
        self.read(*self.pair('list_agents', {}, dict(agents=[])))
        self.request['tool_choice'] = dict(type='allowed_tools', mode='auto', tools=self.request['tools'])
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(*self.pair('list_agents', {}, dict(agents=[])))
        web = dict(type='web_search')
        for choice in ('required', web, dict(type='allowed_tools', mode='required', tools=[web])):
            self.request = dict(input='go', tools=[web], tool_choice=choice)
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'Required'):
                self.read()
            self.read(dict(type='message', role='assistant', content=[dict(type='refusal', refusal='No')]))

    def test_agent_receipts_check_wire_fields_and_reusable_ids(self):
        call, result = self.pair('list_agents', {}, dict(agents=[]))
        limit = 'é' * 128
        self.read(dict(call, call_id=limit, id=limit), dict(result, call_id=limit))
        for change in (dict(agent=dict(agent_name='root', id=None)), dict(status=None),
                       dict(agent=None), dict(unrelated=True), dict(model_extra={}),
                       dict(id=limit + 'x'), dict(call_id=limit + 'x')):
            for left, right in ((dict(call, **change), result), (call, dict(result, **change))):
                with self.assertRaises(ResponseStreamProtocolError):
                    self.read(left, right)

    def test_agent_sdk_extras_distinguish_absent_status_from_null(self):
        call, result = self.pair('list_agents', {}, dict(agents=[]))
        extra = {k: v for k, v in call.items() if k not in ('id', 'type')}
        supplied = {'id', 'type'}
        item = SimpleNamespace(**call, status=None, model_fields_set=supplied, model_extra=extra)
        self.read(item, result)
        supplied.add('status')
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(item, result)
        supplied.remove('status')
        extra['unrelated'] = None
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(item, result)

    def test_interrupted_agent_output_checks_only_visible_items(self):
        call, result = self.pair('wait_agent', dict(target=self.target), self.done)
        _, wrong = self.pair('wait_agent', dict(target=self.target), dict(self.done, output='88'))
        for status in ('failed', 'cancelled', 'incomplete'):
            end = dict(object='response', id='r', status=status, output=[call, self.child])
            self.assertIs(read_response_resource(end, request=self.request), end)
            end['output'].append(result)
            self.assertIs(read_response_resource(end, request=self.request), end)
            for items in ([dict(call, status=None)], [dict(call, action='unknown')],
                          [dict(self.child, agent=dict(agent_name=self.target, extra=True))],
                          [dict(call, arguments='{')], [result], [call, self.child, wrong],
                          [call, dict(result, call_id='other')], [call, result, dict(result, id='d')]):
                with self.assertRaises(ResponseStreamProtocolError):
                    read_response_resource(dict(end, output=items), request=self.request)

    def test_wait_requires_the_visible_child_turn(self):
        args = dict(target=self.target)
        call, result = self.pair('wait_agent', args, self.done)
        no_parts = {k: v for k, v in self.child.items() if k != 'content'}
        split = [dict(type='output_text', text=t, annotations=[]) for t in '37']
        self.read(call, result)
        self.read(call, self.child, result, dict(self.child, id='parent', agent=dict(agent_name='root'),
                                                 content=split))
        for child in (no_parts, dict(self.child, content=[]), dict(self.child, content=split),
                      dict(self.child, content=[dict(type='refusal', refusal='37', text='88')])):
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(call, child, result)
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(self.child, call, dict(child, id='next'), result)
        for value in (dict(error='tool_call_budget_exhausted'),
                      dict(agent_name=self.target, parent='root', status='queued')):
            _, receipt = self.pair('wait_agent', args, value)
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(call, self.child, receipt)
        _, error = self.pair('wait_agent', args, dict(error='executor error'))
        self.read(self.child, call, error)

    def test_nested_agent_identity_is_a_path(self):
        for depth in (15, 16, 511):
            owner = 'root' + ('/' + 'a' * 64) * depth
            target = owner + '/' + 'b' * 64
            call, result = self.pair('wait_agent', dict(target=target),
                                     dict(self.done, agent_name=target, parent=owner), owner)
            self.read(call, dict(self.child, agent=dict(agent_name=target)), result)
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(dict(self.child, agent=dict(agent_name=target + 'x')))

    def test_wait_matches_visible_answer_and_rejects_duplicate_keys(self):
        call, result = self.pair('wait_agent', dict(target=self.target), self.done)
        self.read(call, self.child, result)
        for value in (dict(self.done, output='88'), dict(self.done, parent='other'),
                      dict(self.done, agent_name='root/other'), '{"error":"a","error":"b"}'):
            _, wrong = self.pair('wait_agent', dict(target=self.target), value)
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(call, self.child, wrong)
        partial = dict(self.child, status='incomplete', content=[dict(type='refusal', refusal='no')])
        _, receipt = self.pair('wait_agent', dict(target=self.target),
                               dict(self.done, status='incomplete', output='no'))
        self.read(call, partial, receipt)

    def test_new_task_cannot_reuse_old_answer(self):
        wait = self.pair('wait_agent', dict(target=self.target), self.done)
        self.read(*wait)  # Already finished in a prior session turn.
        for action, args in [('spawn_agent', dict(name='reader', task='read')),
                             ('followup_task', dict(target=self.target, task='retry'))]:
            start = self.pair(action, args, dict(agent_name=self.target, parent='root', status='queued'))
            self.read(*start, self.child, *wait)
            with self.assertRaises(ResponseStreamProtocolError):
                self.read(*start, *wait)

    def test_list_interruption_and_delivery_are_distinct(self):
        self.read(self.child, *self.pair('list_agents', {}, dict(agents=[self.done])))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(*self.pair('list_agents', {}, dict(agents=[self.done, self.done])))
        self.read(*self.pair('interrupt_agent', dict(target=self.target),
                            dict(agent_name=self.target, parent='root', status='interrupted')))
        args = dict(target='root', message='ok')
        self.read(*self.pair('send_message', args, dict(target='root', status='delivered'), self.target))
        with self.assertRaises(ResponseStreamProtocolError):
            self.read(*self.pair('send_message', args, self.done, self.target))
