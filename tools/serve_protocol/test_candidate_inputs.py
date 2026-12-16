"""Chat generation controls and raw Completions planning before inference."""
import unittest

from jsonschema import Draft202012Validator, ValidationError
from tools.serve_protocol import build_contract, cases
from tools.serve_protocol.check_contract import Validator, load_validators, strict_json


def named(kind, name):
    return {'type': kind, kind: {'name': name}}


def allowed(*refs):
    return dict(type='allowed_tools', allowed_tools=dict(mode='auto', tools=list(refs)))


class CandidateInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chat = Validator(build_contract.chat_schema())
        cls.completion = Validator(build_contract.completion_schema())
        cls.model = {'model': 'qwen3.8-flash-next'}

    def assert_path(self, validator, value, path):
        with self.assertRaises(ValidationError) as caught:
            validator.validate(value)
        self.assertEqual(list(caught.exception.absolute_path), path)

    def test_predicted_text_requires_type_and_excludes_cache_markers(self):
        mark = dict(mode='explicit')
        text = dict(type='text', text='好')
        for schema in (build_contract.chat_schema(), build_contract.vision_schema()):
            standard = Draft202012Validator(schema)
            chat = dict(messages=[dict(role='user', content=[dict(text='q', prompt_cache_breakpoint=mark)])])
            for value in ('', [text], [text, text]):
                standard.validate(dict(chat, prediction=dict(type='content', content=value)))
            for part in (dict(text='x'), dict(text, prompt_cache_breakpoint=mark)):
                body = dict(chat, prediction=dict(type='content', content=[text, part]))
                self.assertFalse(standard.is_valid(body))

    def test_distinct_bias_ids_before_vocabulary_lookup(self):
        for check, base in ((self.chat, cases.base()), (self.completion, self.model)):
            long = '0' * 5000 + '1'
            check.validate(dict(base, logit_bias={long: -100, '2': 100}))
            check.validate(dict(base, logit_bias={'2147483647': 0}))
            for names in (['01', '1'], ['0', '00'], ['1', long], ['0' * 3 + '2147483648'], ['9' * 5000]):
                self.assert_path(check, dict(base, logit_bias=dict.fromkeys(names, 0)), ['logit_bias', names[-1]])

    def test_declarations_use_one_namespace_even_if_disabled(self):
        fn = named('function', 'read')
        other = named('custom', 'read')
        self.chat.validate(dict(cases.base(), tools=[fn, named('custom', 'Read')]))
        self.assert_path(self.chat, dict(cases.base(), tools=[fn, other], tool_choice='none'),
                         ['tools', 1, 'custom', 'name'])
        self.assert_path(self.chat, dict(cases.base(), functions=[fn['function']] * 2),
                         ['functions', 1, 'name'])

    def test_subset_and_named_choices_require_the_declared_type(self):
        fn, other = named('function', 'read'), named('custom', 'read')
        item = dict(cases.base(), tools=[fn])
        self.chat.validate(dict(item, tool_choice=fn))
        self.chat.validate(dict(item, tool_choice=allowed()))
        self.chat.validate(dict(item, tool_choice=allowed(fn)))
        self.assert_path(self.chat, dict(item, tool_choice=other), ['tool_choice', 'custom', 'name'])
        for choice, slot, kind in ((allowed(other), 0, 'custom'), (allowed(fn, fn), 1, 'function')):
            self.assert_path(self.chat, dict(item, tool_choice=choice),
                             ['tool_choice', 'allowed_tools', 'tools', slot, kind, 'name'])

    def test_legacy_reference_is_scoped_to_this_turn(self):
        old = dict(cases.base(), functions=[dict(name='read')], tools=None, tool_choice=None)
        self.chat.validate(dict(old, function_call=dict(name='read')))
        self.assert_path(self.chat, dict(old, function_call=dict(name='write')), ['function_call', 'name'])
        self.chat.validate(dict(cases.history(), tools=[named('function', 'write')], functions=None))

    def test_argument_compilation_checks_names_before_filtering(self):
        fn = named('function', 'read')
        for label in ('函', 'x' * 65):
            body = dict(cases.base(), tools=[fn, named('function', label)])
            for choice in ('none', 'auto', allowed()):
                self.chat.validate(dict(body, tool_choice=choice))
            for extra in (dict(tool_choice=fn), dict(tool_choice=allowed(fn)),
                          dict(parallel_tool_calls=False), dict(response_format=dict(type='json_object'))):
                self.assertFalse(self.chat.is_valid(dict(body, **extra)))
        self.chat.validate(dict(cases.base(), tools=[named('function', 'x' * 64)], tool_choice='required'))

    def test_best_of_follows_effective_n(self):
        for extra in (dict(n=128), dict(n=128, best_of=None, stream=True),
                      dict(stream=True, n=3, best_of=3), dict(n=2, best_of=3)):
            self.completion.validate(dict(self.model, **extra))
        for extra in (dict(n=2, best_of=1), dict(best_of=2, stream=True),
                      dict(stream=True, n=None, best_of=2)):
            self.assert_path(self.completion, dict(self.model, **extra), ['best_of'])
        self.assertFalse(self.completion.is_valid(dict(self.model, n=21, best_of=21)))

    def test_batch_count_uses_candidates_not_returned_choices_or_token_ids(self):
        for prompt in (None, '', [], [1] * 200):
            self.completion.validate(dict(self.model, n=128, prompt=prompt))
        for prompt in ([''] * 8, [[]] * 8, [[1]] * 8):
            self.completion.validate(dict(self.model, n=1, best_of=16, prompt=prompt))
            for extra in (dict(n=1, best_of=17), dict(n=17, max_tokens=0)):
                self.assert_path(self.completion, dict(self.model, prompt=prompt, **extra), ['best_of'])

    def test_invalid_shapes_still_return_validation_errors(self):
        for value in ([], {}, False, '1', [2], None):
            self.assertFalse(self.chat.is_valid(dict(cases.base(), tools=[{'type': value}])))
            self.assertFalse(self.chat.is_valid(dict(cases.base(), tool_choice=allowed({'type': value}))))
            if value is not None:
                self.assertFalse(self.completion.is_valid(dict(self.model, best_of=value)))
        body = strict_json('{"model":"m","n":1e10000,"best_of":1}')
        self.assertFalse(self.completion.is_valid(body))

    def test_referenced_routes_keep_companion_rules_and_error_paths(self):
        routes = load_validators()
        request = dict(cases.base(), tools=[named('function', 'read')], tool_choice=named('function', 'missing'))
        receipt = dict(request, store=True, q4t_replay_only=True)
        for name, body, root, branches in [('chat', request, [], 3), ('chat', receipt, [], 3),
                                           ('preflight', dict(request=request), ['request'], 2)]:
            error = next(routes[name].iter_errors(body))
            # anyOf reports the union at its root. Every branch must also
            # identify the actual field, including the receipt-only branch.
            self.assertEqual(error.validator, 'anyOf')
            self.assertEqual(list(error.absolute_path), root)
            paths = [list(e.absolute_path) for e in error.context if e.validator == 'x-q4t-tool-selection']
            self.assertEqual(paths, [[*root, 'tool_choice', 'function', 'name']] * branches)
        corrected = dict(receipt, tool_choice=request['tools'][0])
        routes['chat'].validate(corrected)
        self.assertFalse(routes['preflight'].is_valid(dict(request=corrected)))
        self.assert_path(routes['completion'], dict(self.model, prompt=[[], []], n=65), ['best_of'])


if __name__ == '__main__':
    unittest.main()
