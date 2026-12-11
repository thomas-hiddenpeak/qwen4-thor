"""Validate retained Chat HTTP traffic and malformed nested fields at public routes."""
import copy
import io
import json
from pathlib import Path
import tarfile
import unittest

from jsonschema import Draft202012Validator

from tools.examples import chat_client

DOCS = Path(__file__).resolve().parents[2] / 'docs'
EVIDENCE = DOCS / 'evidence'
FUNCTION = EVIDENCE / 'serve-tool-stream-20261108/business-01'
CUSTOM = EVIDENCE / 'serve-custom-tools-20261108/business-03'
STORED = EVIDENCE / 'serve-chat-storage-prefix-20261109/business-01'


def archived(archive, member):
    with tarfile.open(EVIDENCE / archive, 'r:gz') as records:
        return records.extractfile(member).read().decode('utf-8')


def stream(text):
    data = [line[6:] for line in text.splitlines() if line.startswith('data: ')]
    if data[-1:] != ['[DONE]']:
        raise ValueError('incomplete recorded Chat stream')
    return [json.loads(line) for line in data[:-1]]


class ChatOutputContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = json.loads((DOCS / 'serve-openapi-bundle-v1.json').read_text())
        public = spec['paths']['/v1/chat/completions']['post']['responses']['200']['content']
        stored = spec['paths']['/v1/chat/completions/{completion_id}']['get']
        retrieval = stored['responses']['200']['content']['application/json']['schema']
        transport = json.loads((DOCS / 'serve-transport-v1.schema.json').read_text())

        def transport_type(name):
            return Draft202012Validator({'$defs': transport['$defs'], '$ref': '#/$defs/' + name})

        def route(schema):
            return Draft202012Validator(dict(schema, components=spec['components']))

        cls.final = (transport_type('completion'), route(public['application/json']['schema']),
                     route(retrieval))
        cls.chunks = (transport_type('chunk'), route(public['text/event-stream']['schema']))
        cls.function = json.loads((FUNCTION / 'auto-json.wire').read_text())
        cls.custom = json.loads((CUSTOM / 'regex.wire').read_text())
        cls.function_chunks = stream((FUNCTION / 'parallel.wire').read_text())
        cls.custom_chunks = stream((CUSTOM / 'mixed.wire').read_text())
        web = 'serve-web-search-business-20261117/records.tar.gz'
        cls.cited = json.loads(archived(web, 'business-03/chat_json.wire'))
        cls.cited_chunks = stream(archived(web, 'business-03/chat_sse.wire'))
        cached_chunks = stream(archived('serve-chat-cache-business-20261116/business.tar.gz',
                                        'business-02/target_hit.wire'))
        cls.cached = next(chunk for chunk in cached_chunks if chunk.get('usage'))

    def check(self, value, *, valid=True):
        validators = self.chunks if value['object'] == 'chat.completion.chunk' else self.final
        for index, validator in enumerate(validators):
            with self.subTest(shape=value['object'], consumer=index):
                if valid:
                    validator.validate(value)
                else:
                    self.assertFalse(validator.is_valid(value), 'invalid Chat output was accepted')

    def test_retained_function_custom_citations_usage_and_stored_replies(self):
        self.assertEqual(self.function['choices'][0]['message']['tool_calls'][0]['type'], 'function')
        self.assertEqual(self.custom['choices'][0]['message']['tool_calls'][0]['type'], 'custom')
        self.assertTrue(self.cited['choices'][0]['message']['annotations'])
        self.assertGreater(self.cached['usage']['prompt_tokens_details']['cached_tokens'], 0)
        for value in (self.function, self.custom, self.cited, self.cached,
                      json.loads((STORED / 'json-retrieve.wire').read_text()),
                      json.loads((STORED / 'stream-stored.wire').read_text())):
            self.check(value)

    def test_retained_parallel_and_custom_partial_calls_and_citations(self):
        for chunks, kind in ((self.function_chunks, 'function'), (self.custom_chunks, 'custom')):
            calls = [call for chunk in chunks for choice in chunk['choices']
                     for call in choice['delta'].get('tool_calls', [])]
            self.assertTrue(any(call.get('type') == kind for call in calls))
            self.assertTrue(any(kind in call and 'type' not in call for call in calls))
            self.assertGreater(len({call['index'] for call in calls}), 1)
        self.assertTrue(any('annotations' in choice['delta'] for chunk in self.cited_chunks
                            for choice in chunk['choices']))
        for value in self.function_chunks + self.custom_chunks + self.cited_chunks:
            self.check(value)

    def test_final_calls_require_their_id_type_and_typed_payload(self):
        for original, kind, argument in ((self.function, 'function', 'arguments'),
                                         (self.custom, 'custom', 'input')):
            for change in ('id', 'type', 'payload', 'name', 'argument', 'value', 'opposite'):
                with self.subTest(kind=kind, mutation=change):
                    bad = copy.deepcopy(original)
                    call = bad['choices'][0]['message']['tool_calls'][0]
                    if change in ('id', 'type'):
                        del call[change]
                    elif change == 'payload':
                        del call[kind]
                    elif change in ('name', 'argument'):
                        del call[kind]['name' if change == 'name' else argument]
                    elif change == 'value':
                        call[kind][argument] = {}
                    else:
                        call['type'] = 'custom' if kind == 'function' else 'function'
                    self.check(bad, valid=False)

    def test_chunk_allows_partial_calls_and_rejects_bad_indices_or_fragments(self):
        for chunks, kind, argument in ((self.function_chunks, 'function', 'arguments'),
                                       (self.custom_chunks, 'custom', 'input')):
            original = next(chunk for chunk in chunks if any(
                kind in call and 'type' not in call for choice in chunk['choices']
                for call in choice['delta'].get('tool_calls', [])))
            for change in ('missing-index', 'negative-index', 'opposite', 'fragment'):
                with self.subTest(kind=kind, mutation=change):
                    bad = copy.deepcopy(original)
                    call = bad['choices'][0]['delta']['tool_calls'][0]
                    if change == 'missing-index':
                        del call['index']
                    elif change == 'negative-index':
                        call['index'] = -1
                    elif change == 'opposite':
                        call['type'] = 'custom' if kind == 'function' else 'function'
                    else:
                        call[kind][argument] = []
                    self.check(bad, valid=False)

    def test_audio_preparation_and_thinking_usage_shapes(self):
        fixture = DOCS.parent / 'tests/fixtures/chat_usage_accounting.json'
        cases = json.loads(fixture.read_bytes())
        for envelope in (self.function, self.cached):
            self.check(dict(envelope, usage=cases['usage']))
            for name, patch in cases['invalid_shape'].items():
                with self.subTest(case=name):
                    self.check(dict(envelope, usage={**cases['usage'], **patch}), valid=False)

    def test_text_reasoning_citation_and_usage_types(self):
        delta = copy.deepcopy(self.function_chunks[0])
        fields = delta['choices'][0]['delta']
        for key, value in (('role', True), ('content', 13), ('reasoning', []),
                           ('reasoning_content', {})):
            with self.subTest(field=key):
                bad = copy.deepcopy(delta)
                bad['choices'][0]['delta'][key] = value
                self.check(bad, valid=False)
        for key in ('reasoning', 'reasoning_content'):
            self.check(dict(delta, choices=[dict(delta['choices'][0], delta={key: '思考'})]))
        fields.update(reasoning='a', reasoning_content='b')
        self.check(delta, valid=False)

        for original in (self.cited, next(chunk for chunk in self.cited_chunks if any(
                'annotations' in choice['delta'] for choice in chunk['choices']))):
            bad = copy.deepcopy(original)
            choice = bad['choices'][0]
            message = choice.get('message', choice.get('delta'))
            del message['annotations'][0]['url_citation']['title']
            self.check(bad, valid=False)
        bad = copy.deepcopy(self.cached)
        bad['usage']['prompt_tokens_details']['cached_tokens'] = -1
        self.check(bad, valid=False)


    def test_byte_iterator_commits_mixed_calls_after_terminal_and_eof(self):
        wire = (CUSTOM / 'mixed.wire').read_bytes()
        expected = chat_client.read_sse(io.BytesIO(wire))
        self.assertEqual({call['type'] for call in expected.message['tool_calls']},
                         {'function', 'custom'})
        for size in (1, 7, 8192):
            with self.subTest(chunk_size=size):
                chunks = (piece for offset in range(0, len(wire), size)
                          for piece in (b'', wire[offset:offset + size]))
                observed = bytearray()
                self.assertEqual(chat_client.read_sse_chunks(chunks, sink=observed.extend),
                                 expected)
                self.assertEqual(observed, wire)

    def test_byte_iterator_enforces_limits_and_rejects_incomplete_calls(self):
        wire = (CUSTOM / 'mixed.wire').read_bytes()
        for bad, limits in ((wire[:wire.index(b'data: [DONE]')], {}),
                            (wire, {'max_bytes': len(wire) - 1}),
                            (wire, {'max_event_bytes': 10})):
            with self.subTest(limits=limits):
                with self.assertRaises(chat_client.ProtocolError):
                    chat_client.read_sse_chunks([bad], **limits)
        with self.assertRaises(chat_client.ProtocolError):
            chat_client.read_sse_chunks([wire, 'invalid transport chunk'])
