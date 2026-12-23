"""Read-only composition tests. No SDK imports or network needed."""
from types import SimpleNamespace
from decimal import Decimal
import unittest
from unittest.mock import patch

from tools.serve_responses import tool_input_recovery as helper
from tools.serve_responses.stream_client import ResponseStreamProtocolError


class FollowupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        first = dict(id='user', type='message', role='user', status='completed', content=[dict(type='input_text', text='go')])
        call = dict(type='function_call', id='f', call_id='one', name='lookup', arguments='{}', status='completed')
        self.parent = dict(id='resp_a', object='response', status='completed', output=[call], conversation=dict(id='c'))
        self.out = dict(type='function_call_output', output='794')
        self.body = dict(conversation='c', input=[self.out])
        self.before = [first, call.copy()]
        self.opts = dict(request=dict(input='go', conversation='c', tools=[dict(type='function', name='lookup')]),
                         response_id='resp_a', followup_id='resp_b', beta=True, limit=2, max_pages=2,
                         tool_history=dict(inherited=dict(conversation='c', items=[])),
                         before=dict(conversation='c', items=self.before),
                         submission_targets=dict(call_ids=['one']))
        self.reply = dict(id='resp_b', conversation=dict(id='c'), status='completed')
        self.result = dict(self.out, id='out', call_id='one', status='completed')
        self.client = SimpleNamespace(api_key='fixture', with_options=lambda **_: SimpleNamespace(api_key='fixture'))
        self.args = self.client, self.parent, dict(one='794'), self.body

    def test_sealed_followup_preserves_private_tools_and_public_window(self):
        from copy import deepcopy
        from tools.serve_responses.stream_client import response_client_calls
        opts = dict(self.opts)
        del opts['followup_id']
        strict = dict(type='function', name='hidden', strict=True, parameters=dict(
            type='object', required=['n'], properties=dict(n=dict(type='integer'))))
        earlier = dict(type='additional_tools', role='developer', id='private', tools=[strict])
        first = self.before[0]
        seal = dict(type='compaction', encrypted_content='q4tc1:seal:q4t1:opaque')
        for row in (seal, dict(type='reasoning', id='seal', summary=[], encrypted_content='q4t1:opaque')):
            opts['request']['input'] = [row, dict(role='user', content='go')]
            opts['tool_history']['sealed_prefix'] = dict(encrypted_content=row['encrypted_content'], items=[earlier])
            page = dict(row,id='seal') if row is seal else dict(row,encrypted_content=None)
            self.before[:] = [page, first, self.parent['output'][0]]
            saved = deepcopy(opts)
            bound = helper.tool_followup_bindings(*self.args[1:], **opts)
            history = bound['tool_history']
            self.assertEqual(history['sealed_prefix']['items'], [earlier])
            self.assertEqual(history['inherited']['items'], [dict(row,id='seal'), *self.before[1:]])
            self.assertEqual(opts, saved)
            request = dict(self.body, input=[dict(self.out, call_id='one')])
            call = dict(self.parent['output'][0], id='new', call_id='two', name='hidden')
            response = dict(self.reply, object='response', output=[call])
            with self.assertRaisesRegex(ResponseStreamProtocolError, 'declaration'):
                response_client_calls(response, request=request, **bound)
            call['arguments'] = '{"n":2}'
            self.assertEqual(response_client_calls(response, request=request, **bound), [call])
            for change in ([earlier, *self.before], self.before[1:], [dict(page,id='other'), *self.before[1:]]):
                wrong = dict(before=dict(conversation='c', items=change), max_pages=3)
                with self.assertRaises(ResponseStreamProtocolError):
                    helper.tool_followup_bindings(*self.args[1:], **dict(opts,**wrong))
            if row is seal:
                # An inherited item is already persisted and must have its own ID.
                del history['inherited']['items'][0]['id']
                with self.assertRaises(ResponseStreamProtocolError):
                    response_client_calls(response, request=request, **bound)
                with self.assertRaises(ResponseStreamProtocolError):
                    helper.responses._persisted_inputs(opts['request'], None, 'resp_a')
            history['sealed_prefix']['items'][0]['tools'].clear()
            self.assertEqual(opts, saved)

    def test_agent_configuration_binds_only_the_submitted_lookup(self):
        opts = self.opts.copy()
        del opts['followup_id']
        for config in (None, dict(enabled=False), dict(enabled=True, max_concurrent_subagents=0)):
            # A locally supplied parent can come from a different operation.
            parent = dict(opts, request=dict(opts['request'], multi_agent=config))
            expected = helper.tool_followup_bindings(*self.args[1:], **parent)
            submitted = dict(self.body, multi_agent=config)
            with self.assertRaises(ResponseStreamProtocolError):
                helper.tool_followup_bindings(self.parent, self.args[2], submitted, **opts)
            self.assertEqual(helper.tool_followup_bindings(
                self.parent, self.args[2], submitted, multi_agent=True, **opts), expected)
        for key in ('parent', 'child'):
            body = dict(self.body)
            request = dict(opts['request'])
            (body if key == 'child' else request)['multi_agent'] = dict(enabled=False, max_concurrent_subagents=0.5)
            with self.assertRaises(ResponseStreamProtocolError):
                helper.tool_followup_bindings(self.parent, self.args[2], body,
                                              **dict(opts, request=request, multi_agent=True))

    def test_recovery_keeps_exact_file_search_input_page(self):
        import json
        limit = '0.70000000000000001'
        tool = dict(type='file_search', vector_store_ids=['vs_docs'],
                    ranking_options=dict(score_threshold='bound'), filters=dict(type='gte', key='x', value='bound'))
        item = dict(id='a', type='additional_tools', role='developer', tools=[tool])
        page = dict(object='list', data=[item], first_id='a', last_id='a', has_more=False)
        wire = json.dumps(page).replace('"bound"', limit).encode()
        raw = SimpleNamespace(http_response=SimpleNamespace(status_code=200, content=wire,
                               headers={'content-type':'application/json'}))
        original = helper.pages._input_page(raw, set(), 20, frozenset(), helper.pages._INPUT_FIELDS)['data'][0]
        self.assertEqual(original['tools'][0]['ranking_options']['score_threshold'], Decimal(limit))
        opts = {k:v for k,v in self.opts.items() if k != 'followup_id'}
        opts['request']['prompt'] = dict(id='p')
        self.parent['prompt'] = dict(id='p', version='1')
        opts['parent_prompt_version'] = dict(self.parent['prompt'], object='prompt.version',
            definition=dict(variables={}, request=dict(input=[dict(type='item_reference', id='a')])))
        opts['tool_history']['referenced_items'] = [original]
        self.before.insert(0, original)
        bindings = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertEqual(bindings['tool_history']['inherited']['items'][0], original)
        for threshold in (Decimal('0.7'), Decimal('0.70000000000000002')):
            altered = dict(original['tools'][0], ranking_options=dict(score_threshold=threshold))
            self.before[0] = dict(original, tools=[altered])
            with self.assertRaises(ResponseStreamProtocolError):
                helper.tool_followup_bindings(*self.args[1:], **opts)

    def test_parent_template_prefix_is_local_and_single_pass(self):
        opts = {k: v for k, v in self.opts.items() if k != 'followup_id'}
        opts['request']['prompt'] = dict(id='p', variables=dict(word='{{another}}'))
        self.parent['prompt'] = dict(opts['request']['prompt'], version='1')
        version = dict(id='p', object='prompt.version', version='1',
                       definition=dict(variables=dict(word='string'), request=dict(input='{{ word }}')))
        opts['parent_prompt_version'] = version
        self.before.insert(0, dict(id='first', type='message', role='user', status='completed',
                                   content=[dict(type='input_text', text='{{another}}')]))
        bindings = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertNotIn('prompt_version', bindings)
        self.assertEqual(opts['request']['input'], 'go')
        self.assertEqual(self.parent['prompt']['version'], '1')
        self.before[0]['content'][0]['text'] = 'other'
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)

    def test_explicit_empty_tools_replace_the_registered_default(self):
        opts = dict(self.opts)
        del opts['followup_id']
        request = opts['request']
        request['prompt'] = dict(id='p')
        self.parent['prompt'] = dict(id='p', version='1')
        defaults = dict(tools=request.pop('tools'))
        opts['parent_prompt_version'] = dict(id='p', object='prompt.version', version='1',
                                             definition=dict(variables={}, request=defaults))
        helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertNotIn('tools', request)
        request['tools'] = []
        self.parent['tools'] = defaults['tools']
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)

    def test_registered_namespace_requires_client_declarations(self):
        invalid = ResponseStreamProtocolError('invalid', 'resp_b')
        child = dict(type='function', name='lookup')
        group = dict(type='namespace', name='books', tools=[child])
        with self.assertRaises(ResponseStreamProtocolError):
            helper._registered_tools([group], invalid)
        group['description'] = 'Books'
        helper._registered_tools([group], invalid)
        for other in (group, dict(child, type='mcp'), dict(child, headers={}),
                      dict(child, authorization='private'), dict(child, name='')):
            with self.assertRaises(ResponseStreamProtocolError):
                helper._registered_tools([dict(group, tools=[other])], invalid)

    def test_never_post_version_or_inherit_a_tool_from_message_proof(self):
        opts = dict(self.opts)
        version = dict(id='p', object='prompt.version', version='1', definition=dict(variables={}, request={}))
        for name in ('parentPromptVersion', 'followup_prompt_version'):
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args[:3], dict(self.body, **{name:version}), **opts)
        self.body['prompt'] = dict(id='p')
        opts['followup_prompt_version'] = version
        for field in (dict(conversation='other'), dict(input=[self.before[1]]),
                      dict(input='{{missing}}'), dict(input='{{no end')):
            version['definition']['request'] = field
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **opts)

    def test_prompt_messages_count_towards_the_page_budget(self):
        opts = {k: v for k, v in self.opts.items() if k != 'followup_id'}
        part = dict(type='input_text', text='{{x}}', prompt_cache_breakpoint=dict(mode='explicit', ttl='30m'))
        self.body['prompt'] = dict(id='p', variables=dict(x=dict(type='input_text', text='ok')))
        defaults = dict(input=[dict(role='developer', content=[part])])
        opts['followup_prompt_version'] = dict(id='p', object='prompt.version', version='2',
                definition=dict(variables=dict(x='input_text'), request=defaults))
        # A developer message may precede an asynchronous result only.
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)
        opts['request']['tools'][0]['async'] = True
        self.parent['output'][0]['async'] = self.before[1]['async'] = True
        bindings = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertEqual(bindings['prompt_version'], opts['followup_prompt_version'])
        bindings['prompt_version']['definition']['request'].clear()
        self.assertIn('input', defaults)
        defaults['input'] *= 2
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)
        defaults['input'].pop()
        self.body['prompt']['variables']['x']['prompt_cache_breakpoint'] = dict(mode='explicit', ttl='12h')
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)

    async def test_prompt_pages_use_the_submission_snapshot_across_callbacks(self):
        version = dict(id='p', object='prompt.version', version='1',
                       definition=dict(variables=dict(word='input_text'), request=dict(input='{{word}}')))
        opts = dict(self.opts, followup_prompt_version=version)
        for asynchronous in (False, True):
            for text in ('original', 'later'):
                with self.subTest(asynchronous=asynchronous, text=text):
                    variable = dict(type='input_text', text='original')
                    self.body['prompt'] = dict(id='p', variables=dict(word=variable))
                    item = dict(type='message', role='user', status='completed', id='template',
                                content=[dict(type='input_text', text=text)])
                    rows = [dict(data=self.before, has_more=True), dict(data=[item, self.result], has_more=False)]

                    def receive(client, posted, **options):
                        variable['text'] = 'later'
                        self.assertEqual(posted['prompt']['variables']['word']['text'], 'original')
                        return self.reply

                    suffix = '_async' if asynchronous else ''
                    with patch.object(helper.responses, 'retrieve_stored_response' + suffix, side_effect=receive), \
                            patch.object(helper.pages, 'read_response_input_page' + suffix, side_effect=rows):
                        try:
                            result = getattr(helper, 'read_tool_followup' + suffix)(*self.args, **opts)
                            reply = await result if asynchronous else result
                        except ResponseStreamProtocolError:
                            self.assertEqual(text, 'later')
                        else:
                            self.assertEqual(text, 'original')
                            self.assertIs(reply, self.reply)
                        self.assertEqual(variable['text'], 'later')

    def test_resume_checks_saved_position_before_reading(self):
        self.body['stream'] = True
        proof = {k: v for k, v in self.opts.items() if k != 'followup_id'}
        bindings = helper.tool_followup_bindings(*self.args[1:], **proof)
        self.assertEqual(bindings['tool_history']['inherited'], self.opts['before'])
        bindings['tool_history']['inherited']['items'].clear()
        self.assertEqual(len(self.before), 2)
        opts = dict(self.opts, checkpoint='invalid', checkpoint_key=b'x' * 32,
                    checkpoint_scope='task')
        with patch.object(helper, '_reader') as read, self.assertRaisesRegex(
                ResponseStreamProtocolError, 'checkpoint'):
            helper.resume_tool_followup(*self.args, **opts)
        read.assert_not_called()

    def test_preflight_requires_budget_owner_parent_and_trusted_snapshot(self):
        for extra in (dict(limit=0), dict(max_pages=1), dict(limit=True), dict(multi_agent=1), dict(followup_id='resp_'),
                      dict(followup_id='resp_a'), dict(followup_id='resp_b?beta=true'),
                      dict(before=dict(conversation='other', items=self.before)),
                      dict(before=dict(conversation='c', items=self.before[1:])), dict(tool_history=None),
                      dict(submission_targets=dict(call_ids=['one'], resolved_items=[self.result]))):
            with self.subTest(extra=extra), self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **{**self.opts, **extra})
        for change in (dict(id='user'), dict(name='other'), dict(call_id='other'), dict(arguments='{"x":0}')):
            items = [self.before[0], dict(self.before[1], **change)]
            opts = dict(self.opts, before=dict(conversation='c', items=items))
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **opts)

    def test_public_history_preserves_text_and_exact_schema_numbers(self):
        with patch.object(helper.responses, 'retrieve_stored_response') as read:
            self.before[0]['content'][0]['text'] = 'stop'
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **self.opts)
            read.assert_not_called()
        self.assertTrue(helper._same([Decimal('0.50'), 1], [0.5, 1.0]))
        self.assertFalse(helper._same([Decimal('0.50000000000000001')], [0.5]))
        self.assertFalse(helper._same([True], [1]))

    def test_approval_without_independent_review_never_reaches_get(self):
        self.body['input'].insert(0, dict(type='mcp_approval_response', approval_request_id='one', approve=True))
        with patch.object(helper.responses, 'retrieve_stored_response') as read:
            for decisions in (None, [], [dict(proposal=self.before[1], approve=True)]):
                with self.assertRaises(ResponseStreamProtocolError):
                    helper.read_tool_followup(*self.args, **self.opts, mcp_decisions=decisions)
            read.assert_not_called()

    def test_fixed_parent_must_match_both_the_snapshot_and_the_retrieved_branch(self):
        del self.parent['conversation'], self.opts['request']['conversation'], self.opts['tool_history']
        self.opts['before'] = dict(previous_response_id='resp_a', items=self.before)
        del self.body['conversation']
        self.body['previous_response_id'] = 'resp_a'
        with patch.object(helper.responses, 'retrieve_stored_response') as get, \
                patch.object(helper.pages, 'read_response_input_page') as page:
            wrong = dict(previous_response_id='resp_other', items=self.before)
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **dict(self.opts, before=wrong))
            get.assert_not_called()
            for change in ({}, dict(previous_response_id='resp_other'),
                           dict(previous_response_id='resp_a', conversation=dict(id='c'))):
                get.return_value = dict(id='resp_b', status='completed', **change)
                with self.assertRaises(ResponseStreamProtocolError):
                    helper.read_tool_followup(*self.args, **self.opts)
            page.assert_not_called()
            get.return_value = dict(id='resp_b', status='completed', previous_response_id='resp_a')
            page.side_effect = [dict(data=self.before, has_more=True), dict(data=[self.result], has_more=False)]
            self.assertIs(helper.read_tool_followup(*self.args, **self.opts), get.return_value)
            self.assertEqual(get.call_args.kwargs['tool_history']['inherited'], self.opts['before'])
            self.assertNotIn('call_id', self.out)

    def test_split_agent_and_implicit_parent_result(self):
        user, call = self.before
        prior = dict(call, id='prev', call_id='old')
        agent = dict(type='multi_agent_call', action='list_agents', call_id='agent', arguments='{}')
        result = dict(type='multi_agent_call_output', action='list_agents', call_id='agent', output=[])
        raw = dict(type='function_call_output', output='ok', call_id=None)
        saved = dict(raw, id='saved', status='completed', call_id='old')
        self.opts['request'].update(prompt=dict(id='p'), input=[result, raw])
        self.parent['prompt'] = dict(id='p', version='1')
        defaults = dict(input=[agent])
        self.opts.update(multi_agent=True, limit=8, parent_prompt_version=dict(id='p', object='prompt.version',
                         version='1', definition=dict(variables={}, request=defaults)))
        items = [user, prior]
        self.opts['tool_history']['inherited']['items'] = items
        self.before[:] = [user, prior, dict(agent, id='agent1'), dict(result, id='agent2'), saved, call]
        with patch.object(helper.responses, 'retrieve_stored_response', side_effect=ConnectionError) as get:
            with self.assertRaises(ConnectionError):
                helper.read_tool_followup(*self.args, **self.opts)
            self.assertIsNone(raw['call_id'])
            del raw['call_id']
            defaults['input'].append(result)
            self.opts['request']['input'] = [raw]
            with self.assertRaises(ConnectionError):
                helper.read_tool_followup(*self.args, **self.opts)
            self.assertNotIn('call_id', raw)
            saved['call_id'] = 'wrong'
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **self.opts)
            saved['call_id'] = 'old'
            other = dict(prior, id='prev2', call_id='other')
            self.before.insert(2, other)
            items.append(other)
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **self.opts)
            self.assertEqual(get.call_count, 2)

    def test_sealed_parent_matches_implicit_result_at_its_public_position(self):
        user, call = self.before
        earlier = dict(call,id='visible',call_id='old')
        raw = dict(type='function_call_output',output='ok',call_id=None)
        saved = dict(raw,id='saved',status='completed',call_id='old')
        seal = dict(type='compaction',id='c1',encrypted_content='q4tc1:c1:q4t1:opaque')
        private = dict(call,id='prior',call_id='hidden')
        history = self.opts['tool_history']
        history['sealed_prefix'] = dict(encrypted_content=seal['encrypted_content'],items=[private])
        self.opts['request']['input'] = [seal,user,earlier,raw]
        self.before[:] = [seal,user,earlier,saved,call]
        opts = dict(self.opts,limit=4)
        del opts['followup_id']
        bound = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertEqual(bound['tool_history']['inherited'], opts['before'])
        self.assertIsNone(raw['call_id'])
        saved['call_id'] = 'hidden'
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)
        # A hidden call alone is not eligible for persisted ID inference.
        self.before.remove(earlier)
        opts['request']['input'].remove(earlier)
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)

    def test_parent_targets_preserve_null_and_require_the_stored_id(self):
        earlier = dict(self.before[1], id='prev', call_id='old')
        raw = dict(type='function_call_output', output='ok', call_id=None)
        saved = dict(raw, id='saved', status='completed', call_id='old')
        self.opts['request']['input'] = [raw]
        self.opts['tool_history']['inherited']['items'] = [self.before[0], earlier]
        self.before[1:1] = [earlier, saved]
        self.opts['limit'] = 5
        with patch.object(helper.responses, 'retrieve_stored_response', side_effect=ConnectionError) as get:
            with self.assertRaises(ConnectionError):
                helper.read_tool_followup(*self.args, **self.opts)
            self.assertIsNone(self.opts['request']['input'][0]['call_id'])
            del saved['call_id']
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **self.opts)
            get.assert_called_once()

    def _earlier_write(self):
        self.opts['limit'] = 3
        call = dict(type='function_call', name='earlier', id='f0', call_id='old',
                    status='completed', arguments='{}')
        self.opts['request']['tools'][0]['async'] = True
        self.opts['request']['tools'].append(dict(type='function', name='earlier'))
        self.parent['output'][0]['async'] = self.before[1]['async'] = True
        self.parent['output'].append(call)
        out = dict(type='function_call_output', output='first', call_id='old')
        entry = dict(out, id='early', status='completed')
        self.before.extend([call.copy(), entry.copy()])
        return dict(conversation='c', submitted=dict(items=[out]), results={'old': 'first'},
                    targets=dict(call_ids=['old']),
                    receipt=dict(object='list', data=[entry], first_id='early', last_id='early', has_more=False))

    def test_program_dispatch_survives_a_partial_append_and_async_child(self):
        from copy import deepcopy
        batch = self._earlier_write()
        opts = dict(self.opts, confirmed_appends=[batch])
        del opts['followup_id']
        tools = opts['request']['tools']
        tools[0].update(allowed_callers=['programmatic'], output_schema=dict(type='integer'))
        tools.append(dict(type='programmatic_tool_calling'))
        self.parent['tools'] = deepcopy(tools)
        caller = dict(type='program', caller_id='owner')
        program = dict(type='program', id='p', call_id='owner', fingerprint='proof', code='read()')
        self.parent['output'][0]['caller'] = self.before[1]['caller'] = self.out['caller'] = caller
        self.parent['output'].insert(0, program)
        self.before.insert(1, deepcopy(program))
        self.out['call_id'] = 'one'
        before = deepcopy((self.args[1:], opts))
        bound = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertEqual((self.args[1:], opts), before)
        proof, = bound['tool_history']['program_dispatches']
        self.assertEqual(proof['tool_history'], opts['tool_history'])
        self.assertEqual(proof['request'], opts['request'])
        child = dict(self.parent['output'][1], id='fc2', call_id='two')
        reply = dict(self.reply, object='response', output=[child])
        args = dict(request=self.body, response_id=reply['id'], **bound)
        build = helper.responses.response_tool_outputs
        self.assertEqual(build(reply, dict(two='795'), **args)[0]['caller'], caller)
        with self.assertRaises(ResponseStreamProtocolError):
            build(reply, dict(two='false'), **args)
        for change in ({'async':False}, dict(name='earlier')):
            with self.assertRaises(ResponseStreamProtocolError):
                helper.responses.response_client_calls(dict(reply, output=[dict(child, **change)]), **args)
        batch['receipt']['data'][0]['output'] = 'changed'
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)
        tools[0]['name'] = 'changed'
        self.assertEqual(proof['request']['tools'][0]['name'], 'lookup')

    def test_program_dispatch_turn_keeps_the_original_implicit_result_and_flat_history(self):
        from copy import deepcopy
        opts = dict(self.opts, limit=10)
        del opts['followup_id']
        request, history = opts['request'], opts['tool_history']
        request['tools'][0]['allowed_callers'] = ['programmatic']
        request['tools'].append(dict(type='programmatic_tool_calling'))
        old = dict(type='program', id='p', call_id='old', fingerprint='proof', code='a()')
        call = dict(self.parent['output'][0], id='earlier', call_id='before',
                    caller=dict(type='program', caller_id='old'))
        previous = dict(input='earlier', tools=deepcopy(request['tools']))
        reply = dict(object='response', id='resp_prior', status='completed',
                     tools=deepcopy(request['tools']), output=[old, call])
        history['program_dispatches'] = [dict(request=previous, response_id=reply['id'], response=reply)]
        history['inherited']['items'] = deepcopy(reply['output'])
        request['input'] = [dict(type='function_call_output', caller=call['caller'], output='done')]
        saved = dict(request['input'][0], id='earlier-result', call_id='before', status='completed')
        current = dict(old, id='q', call_id='new', fingerprint='second')
        owner = dict(type='program', caller_id='new')
        self.parent['tools'] = deepcopy(request['tools'])
        self.parent['output'][0]['caller'] = self.out['caller'] = owner
        self.out['call_id'] = 'one'
        self.parent['output'].insert(0, current)
        self.before[:] = deepcopy([old, call, saved, *self.parent['output']])
        args = helper.tool_followup_bindings(*self.args[1:], **opts)
        first, last = args['tool_history']['program_dispatches']
        self.assertEqual(first, history['program_dispatches'][0])
        self.assertEqual(last['tool_history'], dict(inherited=history['inherited']))
        self.assertNotIn('call_id', last['request']['input'][0])
        self.assertNotIn('call_id', request['input'][0])
        for caller in (owner, call['caller']):
            issued = dict(call, id='again', call_id='another', caller=caller)
            follow = dict(self.reply, object='response', output=[issued])
            self.assertEqual(helper.responses.response_client_calls(follow, request=self.body, **args), [issued])
        # An immutable parent template can supply the new program's
        # declaration. It is not the continuation's template.
        request['prompt'] = dict(id='reg')
        self.parent['prompt'] = dict(id='reg', version='1')
        version = dict(id='reg', version='1', object='prompt.version',
                       definition=dict(variables={}, request=dict(tools=request.pop('tools'))))
        opts['parent_prompt_version'] = version
        registered = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertNotIn('prompt_version', registered)
        record = registered['tool_history']['program_dispatches'][-1]
        self.assertEqual(record['prompt_version'], version)
        self.assertNotIn('tools', record['request'])
        issued = dict(call, id='again', call_id='another', caller=owner)
        follow = dict(self.reply, object='response', output=[issued])
        self.assertEqual(helper.responses.response_client_calls(follow, request=self.body, **registered), [issued])
        for wrong in (None, dict(version, version='2'), dict(version, id='other'),
                      dict(version, definition=dict(variables={}, request=dict(tools=[])))):
            record['prompt_version'] = wrong
            with self.assertRaises(ResponseStreamProtocolError):
                helper.responses.response_client_calls(follow, request=self.body, **registered)
        del record['prompt_version']
        with self.assertRaises(ResponseStreamProtocolError):
            helper.responses.response_client_calls(follow, request=self.body, **registered)
        request['tools'] = []
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)
        del request['tools']
        del self.parent['tools']
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)

    def test_program_dispatch_keeps_its_own_registered_approval(self):
        from copy import deepcopy
        opts = dict(self.opts, limit=10)
        del opts['followup_id']
        proposal = dict(type='mcp_approval_request', id='ask', name='read',
                        server_label='project', arguments='{"line":1}')
        decision = dict(type='mcp_approval_response', id='decision', request_id='ask',
                        approval_request_id='ask', approve=True)
        receipt = dict(proposal, type='mcp_call', id='m', status='completed',
                       approval_request_id='ask', output='read')
        program = dict(type='program', id='p', call_id='owner', fingerprint='proof', code='read()')
        request = opts['request']
        request['prompt'] = dict(id='reg')
        request['tools'][0]['allowed_callers'] = ['programmatic']
        request['tools'].extend([dict(type='programmatic_tool_calling'),
                                 dict(type='mcp', server_label='project', server_url='https://example.org')])
        self.parent['tools'] = deepcopy(request['tools'])
        self.parent['prompt'] = dict(id='reg', version='1')
        definition = dict(variables={}, request=dict(input=[proposal, decision]))
        opts['parent_prompt_version'] = dict(id='reg', version='1', object='prompt.version', definition=definition)
        opts['parent_mcp_approval_requests'] = [deepcopy(proposal)]
        self.parent['output'][0]['caller'] = self.out['caller'] = dict(type='program', caller_id='owner')
        self.out['call_id'] = 'one'
        self.parent['output'][:0] = [receipt, program]
        self.before[:] = deepcopy([proposal, decision, self.before[0], *self.parent['output']])
        issued = dict(self.parent['output'][-1], id='again', call_id='two')
        follow = dict(self.reply, object='response', output=[issued])
        bound = helper.tool_followup_bindings(*self.args[1:], **opts)
        self.assertIsNone(bound['mcp_approval_requests'])
        opts['parent_mcp_approval_requests'][0]['arguments'] = '{}'

        def read():
            return helper.responses.response_client_calls(follow, request=self.body, **bound)
        self.assertEqual(read(), [issued])
        record, = bound['tool_history']['program_dispatches']
        self.assertEqual(record['mcp_approval_requests'], [proposal])
        for other in ([], None, [dict(proposal, arguments='{}')], [dict(proposal, id='other')]):
            record['mcp_approval_requests'] = other
            with self.assertRaises(ResponseStreamProtocolError):
                read()
        del record['mcp_approval_requests']
        bound['mcp_approval_requests'] = [proposal]
        with self.assertRaises(ResponseStreamProtocolError):
            read()

    def test_program_dispatch_expires_only_with_its_last_sibling(self):
        from copy import deepcopy
        opts = dict(self.opts, limit=10)
        del opts['followup_id']
        first = dict(type='program', id='p', call_id='owner', fingerprint='one', code='a()')
        other = dict(first, id='q', call_id='second', fingerprint='two')
        tools = [dict(type='programmatic_tool_calling')]
        source = dict(input='prior', tools=tools, parallel_tool_calls=True)
        reply = dict(object='response', id='resp_prior', status='completed', tools=tools, output=[first,other])
        record = dict(request=source, response_id=reply['id'], response=reply)
        history = opts['tool_history']
        history['program_dispatches'] = [record]
        history['inherited']['items'] = deepcopy(reply['output'])
        self.before[:0] = deepcopy(reply['output'])
        for i, program in enumerate(reply['output']):
            ended = dict(type='program_output', id='end'+str(i), call_id=program['call_id'],
                         status='completed' if i == 0 else 'incomplete', result='')
            self.parent['output'].insert(i, ended)
            self.before.insert(3+i, ended.copy())
            result = helper.tool_followup_bindings(*self.args[1:], **opts)['tool_history']
            if i:
                self.assertNotIn('program_dispatches', result)
            else:
                self.assertEqual(result['program_dispatches'], [record])
        record['response']['output'][0]['fingerprint'] = 'altered'
        with self.assertRaises(ResponseStreamProtocolError):
            helper.tool_followup_bindings(*self.args[1:], **opts)

    async def test_late_call_uses_the_receipt_and_page_without_rewriting_the_operation(self):
        batch = self._earlier_write()
        pages = [dict(data=self.before[:3], has_more=True), dict(data=[self.before[3], self.result], has_more=False)]
        with patch.object(helper.responses, 'retrieve_stored_response_async', return_value=self.reply), \
                patch.object(helper.pages, 'read_response_input_page_async', side_effect=pages):
            reply = await helper.read_tool_followup_async(*self.args, **self.opts, confirmed_appends=[batch])
            self.assertIs(reply, self.reply)
            self.assertNotIn('call_id', self.out)
            self.assertEqual(batch['targets'], dict(call_ids=['old']))

    def test_do_not_trust_an_id_list_or_an_incomplete_append(self):
        batch = self._earlier_write()
        batch['receipt']['has_more'] = True
        with patch.object(helper.responses, 'retrieve_stored_response') as get:
            for saved in (None, [], ['old'], [batch]):
                with self.assertRaises(ResponseStreamProtocolError):
                    helper.read_tool_followup(*self.args, **self.opts, confirmed_appends=saved)
            get.assert_not_called()

    def test_replay_lookup_preserves_the_omitted_target(self):
        opts = dict(self.opts, key='original', capabilities={})
        del opts['followup_id']
        rows = [dict(data=self.before, has_more=True), dict(data=[self.result], has_more=False)]
        with patch.object(helper.responses, 'recover_stored_response', return_value=self.reply) as recover, \
                patch.object(helper.pages, 'read_response_input_page', side_effect=rows) as get:
            self.assertIs(helper.recover_tool_followup(*self.args, **opts), self.reply)
            self.assertEqual(recover.call_args.args[1], self.body)
            self.assertIsNone(recover.call_args.kwargs['response_id'])
            self.assertEqual([c.args[1] for c in get.call_args_list], ['resp_b', 'resp_b'])
            self.assertNotIn('call_id', self.out)

    async def test_key_lookup_rejects_reused_parent_before_page_reads(self):
        opts = dict(self.opts, key='original', capabilities={})
        del opts['followup_id']
        with patch.object(helper.responses, 'recover_stored_response_async', return_value=self.parent), \
                patch.object(helper.pages, 'read_response_input_page_async') as get:
            with self.assertRaises(ResponseStreamProtocolError):
                await helper.recover_tool_followup_async(*self.args, **opts)
            get.assert_not_called()

    async def test_repeated_page_fields_are_protocol_errors(self):
        raw = b'{"object":"list","data":[{"id":"first","id":"second"}]}'
        wire = SimpleNamespace(headers={'content-type': 'application/json'}, status_code=200, content=raw)
        result = SimpleNamespace(http_response=wire)
        for suffix in ('', '_async'):
            with patch.object(helper.responses, 'retrieve_stored_response' + suffix, return_value=self.reply), \
                    patch.object(helper.pages, '_input_page_request') as send:
                async def receive():
                    return result
                send.return_value = (receive() if suffix else result, set(), 2, (), helper.pages._INPUT_FIELDS)
                with self.assertRaises(ResponseStreamProtocolError) as raised:
                    if suffix:
                        await helper.read_tool_followup_async(*self.args, **self.opts)
                    else:
                        helper.read_tool_followup(*self.args, **self.opts)
                self.assertIn('Duplicate', str(raised.exception.__cause__))
                send.assert_called_once()

    async def test_keep_input_page_transport_failures_distinct(self):
        for suffix in ('', '_async'):
            with patch.object(helper.responses, 'retrieve_stored_response' + suffix, return_value=self.reply):
                for error in (ValueError('transport'), ConnectionError('lost body')):
                    with patch.object(helper.pages, 'read_response_input_page' + suffix, side_effect=error) as page:
                        with self.assertRaises(type(error)) as raised:
                            if suffix:
                                await helper.read_tool_followup_async(*self.args, **self.opts)
                            else:
                                helper.read_tool_followup(*self.args, **self.opts)
                        self.assertIs(raised.exception, error)
                        page.assert_called_once()

    def test_stops_after_one_incomplete_page(self):
        with patch.object(helper.responses, 'retrieve_stored_response', return_value=self.reply), \
                patch.object(helper.pages, 'read_response_input_page',
                             return_value=dict(data=self.before, has_more=False)) as page:
            with self.assertRaises(ResponseStreamProtocolError):
                helper.read_tool_followup(*self.args, **self.opts)
            page.assert_called_once()

    def test_never_switch_to_a_different_sdk_owner(self):
        self.client.with_options = lambda **_: SimpleNamespace(api_key='other')
        with self.assertRaises(ValueError):
            helper.read_tool_followup(*self.args, **self.opts)

    def test_project_defaults_detached_even_for_first_derived_reader(self):
        headers = {'OpenAI-Project':'one'}
        transport = SimpleNamespace(headers=SimpleNamespace(raw=[]))

        def derive(**_):
            return SimpleNamespace(api_key='fixture', _client=transport, with_options=derive,
                                   _custom_headers={'x-environment':'other'})

        self.client._custom_headers = headers
        self.client.with_options = derive
        reader = helper._reader(self.client)
        headers['OpenAI-Project'] = 'two'
        child = reader.with_options(max_retries=0)
        self.assertEqual(child._custom_headers, {'OpenAI-Project':'one'})
        child._custom_headers.clear()
        self.assertEqual(reader._custom_headers, {'OpenAI-Project':'one'})
        self.assertEqual(self.client._custom_headers, {'OpenAI-Project':'two'})
        transport.headers.raw.append((b'x-project', b'other'))
        with self.assertRaisesRegex(ValueError, 'Shared HTTP headers'):
            reader.with_options(max_retries=0)

    def test_cannot_return_caller_as_nested_private_view(self):
        self.client.with_options = lambda **_: SimpleNamespace(
            api_key='fixture', with_options=lambda **_: self.client)
        with self.assertRaisesRegex(ValueError, 'private SDK copy'):
            helper._reader(self.client).with_options(max_retries=0)
        self.assertFalse(hasattr(self.client, '_q4t_operation_headers'))

    async def test_async_commit_only_after_the_whole_page_sequence(self):
        pages = [dict(data=self.before, has_more=True), dict(data=[self.result], has_more=False)]
        with patch.object(helper.responses, 'retrieve_stored_response_async', return_value=self.reply), \
                patch.object(helper.pages, 'read_response_input_page_async', side_effect=pages) as page:
            result = await helper.read_tool_followup_async(*self.args, **self.opts)
            self.assertIs(result, self.reply)
            self.assertEqual([c.kwargs for c in page.await_args_list], [
                dict(processed_ids=ids, limit=2, order='asc', beta=True, multi_agent=False)
                for ids in ([], ['user', 'f'])])
            self.assertNotIn('call_id', self.out)
            self.assertNotIn('resolved_items', self.opts['submission_targets'])
