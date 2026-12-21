"""Validate native CPU captures and strict web schemas; no model invocation."""
import copy
import gzip
import io
import json
import os
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator
from tools.examples import chat_client
from tools.serve_protocol.build_contract import chat_schema
from tools.serve_protocol.check_contract import Validator
from tools.serve_responses.test_contract import errors

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'docs/evidence/serve-search-tool-choice-20261221/web-cpu.json.gz'


def capture(name):
    # A newly generated run must never fall back to archived data if a
    # supplied directory or one of its records is incomplete.
    if 'Q4T_WEB_API_OUTPUT' in os.environ:
        return (Path(os.environ['Q4T_WEB_API_OUTPUT']) / name).read_bytes()
    return json.loads(gzip.decompress(FIXTURE.read_bytes()))[name].encode()


def events(name):
    return [json.loads(line[6:]) for line in
            capture(name + '.wire').decode().splitlines()
            if line.startswith('data: ') and line[6:] != '[DONE]']


class WebContract(unittest.TestCase):
    def test_domain_filters_match_the_native_ascii_host_limits(self):
        longest = ('A' * 63 + '.') * 3 + 'b' * 61
        valid = ('A-a', 'a.', 'EXAMPLE.org.', '127.0.0.1', 'b' * 63, longest, longest[:-1]+'.')
        invalid = ('', '.', '.x', 'x..y', 'x..', 'x.-a', 'a-.x', 'x_a', 'x\\a',
                   'x\u0085', 'x\ufeff', 'x\0', 'x\n', 'x:80', 'x/ab', 'ä', 'a'*64, longest+'.')
        for name in valid + invalid:
            for key in ('allowed_domains', 'blocked_domains'):
                tool = dict(type='web_search', filters={key:[name]})
                request = dict(model='cpu', input='q', tools=[tool])
                self.assertEqual(bool(errors(request, 'response_create')), name in invalid, repr(name))

    def test_search_fields_cannot_end_in_a_line_feed(self):
        validators = [cls(chat_schema()) for cls in (Validator, Draft202012Validator)]
        for field, valid in [('country', 'CN'), ('city', '上海'), ('timezone', 'UTC'), ('region', 'east')]:
            for suffix in ('', '\n'):
                value = {field: valid + suffix}
                location = dict(type='approximate', approximate=value)
                chat = dict(messages=[dict(role='user', content='q')],
                            web_search_options=dict(user_location=location))
                for validator in validators:
                    self.assertEqual(validator.is_valid(chat), not suffix)
                for alias in ('web_search', 'web_search_preview'):
                    tool = dict(type=alias, user_location=dict(type='approximate', **value))
                    request = dict(model='cpu', input='q', tools=[tool])
                    for route in ('response_create', 'input_tokens_request'):
                        self.assertEqual(bool(errors(request, route)), bool(suffix))
        for field in ('allowed_domains', 'blocked_domains'):
            for suffix in ('', '\n'):
                tool = dict(type='web_search', filters={field:['example.org' + suffix]})
                request = dict(model='cpu', input='q', tools=[tool])
                self.assertEqual(bool(errors(request, 'response_create')), bool(suffix))

    def test_native_responses_json_sse_and_sources(self):
        for name in ('response', 'response-included'):
            response = json.loads(capture(name + '.json'))
            self.assertFalse(errors(response, 'response'))
            wire = events(name)
            for event in wire:
                self.assertFalse(errors(event, 'response_event'), event['type'])
            self.assertEqual([e['sequence_number'] for e in wire], list(range(len(wire))))
            self.assertEqual(wire[-1]['response'], response)
            self.assertEqual('sources' in response['output'][0]['action'], name.endswith('included'))
            self.assertNotIn('VERIFIED_PRIVATE_PASSAGE', json.dumps(wire))

    def test_chat_schema_and_current_web_fields(self):
        request = dict(messages=[dict(role='user', content='Find alpha')],
                       web_search_options=dict(search_context_size='low',
                           user_location=dict(type='approximate', approximate=dict(country='CN'))))
        validator = Validator(chat_schema())
        self.assertTrue(validator.is_valid(request))
        request['web_search_options']['external_web_access'] = False
        self.assertFalse(validator.is_valid(request))
        tool = dict(type='web_search', filters=dict(allowed_domains=['example.com'],
            blocked_domains=['blocked.example.com']), return_token_budget='unlimited',
            search_content_types=['text', 'image'], image_settings=dict(max_results=2, caption=True))
        self.assertFalse(errors(dict(model='cpu', input='alpha', tools=[tool]), 'response_create'))
        tool['search_content_types'] = ['text']
        self.assertTrue(errors(dict(model='cpu', input='alpha', tools=[tool]), 'response_create'))

    def test_preview_content_types_and_location_across_aliases(self):
        for alias in ('web_search_preview', 'web_search_preview_2025_03_11'):
            tool = {'type': alias}
            request = dict(model='cpu', input='alpha', tools=[tool])
            for values in ([], ['text'], ['image'], ['image', 'text', 'image']):
                with self.subTest(alias=alias, values=values):
                    tool['search_content_types'] = values
                    self.assertFalse(errors(request, 'response_create'))
            for values in (None, 'text', ['video'], ['image', 0]):
                with self.subTest(alias=alias, values=values):
                    tool['search_content_types'] = values
                    self.assertTrue(errors(request, 'response_create'))
            del tool['search_content_types']
            for location in (None, {'type': 'approximate'},
                             {'type': 'approximate', 'country': 'GB'}):
                tool['user_location'] = location
                self.assertFalse(errors(request, 'response_create'))
            tool['user_location'] = {'country': 'GB'}
            self.assertTrue(errors(request, 'response_create'))

    def test_optional_config_is_redacted_and_strict(self):
        value = json.loads(capture('config.json'))
        schema = json.loads((ROOT / 'docs/serve-config-v1.schema.json').read_text())
        validator = Draft202012Validator(schema)
        validator.validate(value)
        self.assertTrue(value['web_deployment']['configured'])
        self.assertFalse(value['web_deployment']['core_readiness_dependency'])
        self.assertNotIn('example.com', json.dumps(value))
        invalid = copy.deepcopy(value)
        invalid['web_deployment']['core_readiness_dependency'] = True
        self.assertFalse(validator.is_valid(invalid))
        for path, field, invalid_value in (
                ('limits', 'tunnel_poll_connections', 5),
                ('limits', 'tunnel_response_connections', -1),
                ('limits', 'tunnel_body_bytes', 0)):
            invalid = copy.deepcopy(value)
            invalid[path][field] = invalid_value
            self.assertFalse(validator.is_valid(invalid))
        invalid = copy.deepcopy(value)
        invalid['file_inputs']['video']['sample_frames'] = 17
        self.assertFalse(validator.is_valid(invalid))

    def test_python_client_json_stream_and_bad_offsets(self):
        raw = capture('chat.json')
        finite = chat_client.read_json(io.BytesIO(raw))
        stream = chat_client.read_sse(io.BytesIO(capture('chat.wire')))
        self.assertEqual(stream.message, finite.message)
        self.assertEqual(len(stream.message['annotations']), 1)
        invalid = json.loads(raw)
        invalid['choices'][0]['message']['annotations'][0]['url_citation']['end_index'] = 100000
        with self.assertRaises(chat_client.ProtocolError):
            chat_client.read_json(io.BytesIO(json.dumps(invalid).encode()))
        # Unicode scalars, including a non-BMP character, count as one each.
        message = dict(role='assistant', content='中文🙂 source', annotations=[dict(
            type='url_citation', url_citation=dict(url='https://example.com/',
            title='source', start_index=4, end_index=10))])
        self.assertEqual(chat_client._message(message), message)
        message['annotations'][0]['url_citation']['end_index'] = 11
        with self.assertRaises(chat_client.ProtocolError):
            chat_client._message(message)


if __name__ == '__main__':
    unittest.main()
