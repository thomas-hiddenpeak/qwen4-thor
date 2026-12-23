"""Keep public conversation projections and both standalone readers together."""
import json
import unittest

from tools.serve_responses import receipt_shapes as shapes
from tools.serve_responses.stream_client import _CONVERSATION_SHAPES, _OUTPUT_SHAPES, _conversation_shape


class ReceiptShapeTest(unittest.TestCase):
    def test_all_structured_history_fields_follow_their_own_variant(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        profiles, (roots, nodes) = shapes.history_graph(defs)
        projected = {'message.content', 'function_call_output.output',
                     'custom_tool_call_output.output', 'multi_agent_call_output.output'}
        for name, table in profiles.items():
            members = {}
            for kind, variants in table.items():
                for shape in variants:
                    actual = shape.get('members', {})
                    expected = {key for key, types in shape['fields'].items()
                                if {'array', 'object'}.intersection(types)
                                and kind + '.' + key not in projected}
                    self.assertEqual(set(actual), expected, (name, kind))
                    for key, node in actual.items():
                        self.assertTrue(nodes[node])
                        members[kind + '.' + key] = node
            self.assertEqual(len(members), 35 if name == 'agent' else 32)
            self.assertEqual(members['file_search_call.queries'], roots['file_search_call.queries'])
            self.assertNotIn('tool_search_call.arguments', members)
        def error(route):
            return profiles[route]['mcp_call'][0]['members']['error']
        self.assertNotEqual(error('item'), error('input'))
        self.assertEqual(error('agent'), error('input'))

    def test_history_content_requires_review_on_projection_changes(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        roots, nodes = shapes.content_graph(defs)
        self.assertEqual(set(roots), {'generated', 'submitted', 'agent', 'conversation',
                                     'function_call_output', 'custom_tool_call_output',
                                     'multi_agent_call_output', 'file_search_call.queries',
                                     'file_search_call.results', 'web_search_call.action',
                                     'web_search_call.results', 'code_interpreter_call.outputs'})
        self.assertNotEqual(roots['generated'], roots['agent'])
        self.assertNotEqual(roots['custom_tool_call_output'], roots['function_call_output'])
        self.assertTrue(all(nodes[i] for i in roots.values()))
        retained = defs['retained_input_message']['allOf'][0]['properties']['content']
        submitted = defs[retained['$ref'].split('/')[-1]]
        submitted['maxItems'] = 50
        with self.assertRaisesRegex(ValueError, 'content constraints'):
            shapes.content_graph(defs)
        del submitted['maxItems']
        assistant = defs['retained_assistant_input']['allOf'][0]['properties']['content']
        assistant['allOf'][1]['minItems'] = 2
        with self.assertRaisesRegex(ValueError, 'retained message content'):
            shapes.content_graph(defs)

    def test_search_history_requires_the_same_member_contract_on_both_routes(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        resolve, _, _ = shapes.compiler(defs)
        inputs = defs['stored_response_input']['anyOf']
        ref, = (r for r in inputs if 'type' in (props := resolve(r).get('properties', {}))
                and resolve(props['type']).get('const') == 'file_search_call')
        source = resolve(ref)
        defs['test_search_input'] = dict(source, properties=dict(source['properties'],
            queries={'type': 'array', 'items': {'type': 'number'}}))
        inputs[inputs.index(ref)] = {'$ref': '#/$defs/test_search_input'}
        with self.assertRaisesRegex(ValueError, 'tool members'):
            shapes.content_graph(defs)

    def test_only_attribute_maps_can_have_dynamic_keys_in_content(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        resolve, _, _ = shapes.compiler(defs)
        members = resolve(defs['web_history_images'])['anyOf']
        array, = (resolve(r) for r in members if resolve(r).get('type') == 'array')
        image = resolve(array['items'])
        image['additionalProperties'] = {'type':'string'}
        with self.assertRaisesRegex(ValueError, 'content constraints'):
            shapes.content_graph(defs)

    def test_retrieved_item_envelopes_distinguish_null_and_omitted(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        profiles = {k: v for k, (v,) in shapes.item_fields(defs).items()}
        self.assertEqual(set(profiles), set(_CONVERSATION_SHAPES))
        code = profiles['code_interpreter_call']
        self.assertIn('outputs', code['required'])
        self.assertEqual(code['fields']['outputs'], ['array', 'null'])
        self.assertNotIn('null', profiles['function_call_output']['fields']['status'])
        self.assertNotIn('status', profiles['custom_tool_call_output']['fields'])
        self.assertIn('array', profiles['web_search_call']['fields']['results'])
        self.assertEqual(profiles['local_shell_call_output']['fields']['call_id'], ['nonempty_string'])
        with self.assertRaisesRegex(ValueError, 'field types'):
            shapes.item_fields(dict(defs, stored_function_result=dict(defs['stored_function_result'],
                properties=dict(defs['stored_function_result']['properties'],
                                call_id={'type': 'string', 'minLength': 2}))))
        defs['web_history_images'] = {'$ref': '#/$defs/web_history_images'}
        with self.assertRaisesRegex(ValueError, 'conversation item reference'):
            shapes.item_fields(defs)

    def test_page_fields_preserve_role_and_route_variants(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        inputs = shapes.item_fields(defs, 'input_items_list')
        agents = shapes.item_fields(defs, 'agent_history_input_items_list')
        self.assertEqual(set(inputs), set(shapes.item_fields(defs)))
        self.assertEqual(set(agents) - set(inputs), {'multi_agent_call', 'multi_agent_call_output'})
        self.assertIn('status', inputs['custom_tool_call_output'][0]['required'])
        self.assertTrue(all('agent' not in row['fields'] for row in inputs['message']))
        self.assertTrue(any('agent' in row['fields'] for row in agents['message']))
        defs['agent_history_input_items_list']['required'].remove('first_id')
        with self.assertRaisesRegex(ValueError, 'page fields'):
            shapes.item_fields(defs, 'agent_history_input_items_list')

    def test_function_result_requires_one_input_shape(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        resolve = lambda ref: defs[ref['$ref'].split('/')[-1]]
        inputs = resolve(defs['input_item'])['anyOf']
        (fn,) = (ref for ref in inputs if 'type' in (fields := resolve(ref).get('properties', {}))
                 and resolve(fields['type']).get('const') == 'function_call_output')
        inputs.remove(fn)
        with self.assertRaisesRegex(ValueError, 'function result'):
            shapes.graph(defs)
        inputs.extend([fn, fn])
        with self.assertRaisesRegex(ValueError, 'function result'):
            shapes.graph(defs)

    def test_sdk_conversation_and_output_members(self):
        fixture = shapes.SCHEMA.parents[1]/'tests/fixtures/responses_items/sdk_vectors.json'
        tables = {'conversation_item': _CONVERSATION_SHAPES, 'output_item': _OUTPUT_SHAPES}
        seen = {name: set() for name in tables}
        http_only = []
        for vector in json.loads(fixture.read_bytes())['vectors']:
            shape = vector['shape']
            if shape not in tables:
                continue
            item = vector['input']
            kind = item.get('type') if isinstance(item, dict) else None
            expected = vector['accepted']
            if 'http_accepted' in vector:
                # The pinned SDK requires an action. The native HTTP oracle
                # also includes observations where no action was reported.
                self.assertFalse(expected)
                self.assertEqual(kind, 'web_search_call')
                self.assertNotIn('action', item)
                expected = vector['http_accepted']
                self.assertIs(type(expected), bool)
                if expected:
                    http_only.append(shape)
            if expected:
                seen[shape].add(kind)
                # The stored public view adds these aliases to SDK input.
                if kind == 'local_shell_call_output':
                    item.setdefault('call_id', item['id'])
                if kind == 'mcp_approval_response':
                    item.setdefault('request_id', item['approval_request_id'])
            table = tables[shape]
            valid = kind in table and _conversation_shape(item, table[kind])
            self.assertIs(valid, expected, vector['name'])
        self.assertCountEqual(http_only, tables.keys())
        for shape, table in tables.items():
            self.assertEqual(seen[shape], table.keys())

    def test_unknown_or_recursive_rules_block_generation(self):
        for rule in ({'oneOf': []}, {'$ref': '#/$defs/variant'},
                     {'pattern': 'unreviewed'}, {'$ref': 'external.json'}):
            defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
            tag = defs['stored_conversation_item']['anyOf'][0]['$ref'].split('/')[-1]
            defs['variant'] = {'type': 'object', 'properties': {'value': rule}}
            defs[tag]['properties']['future_field'] = {'$ref': '#/$defs/variant'}
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                shapes.graph(defs)

    def test_public_function_output_cannot_change_other_receipt_fields(self):
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        defs['stored_function_result']['required'].remove('status')
        with self.assertRaisesRegex(ValueError, 'stored function result envelope'):
            shapes.graph(defs)
        defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
        defs['stored_conversation_item']['anyOf'].pop()
        with self.assertRaisesRegex(ValueError, 'public history variants'):
            shapes.graph(defs)

    def test_new_receipt_forms_require_an_explicit_reader_decision(self):
        for change in ('new', 'removed', 'condition'):
            defs = json.loads(shapes.SCHEMA.read_bytes())['$defs']
            receipt = defs['conversation_receipt_item']
            if change == 'new':
                receipt['anyOf'].append(receipt['anyOf'][0])
            elif change == 'removed':
                receipt['anyOf'].remove({'$ref': '#/$defs/retained_input_message'})
            else:
                receipt['allOf'] = []
            with self.subTest(change=change), self.assertRaises(ValueError):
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
