"""Chat speech input schema and original content preservation; no ASR claims."""
import copy
from base64 import b64decode, b64encode
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

from tools.examples import chat_client
from tools.serve_protocol.build_contract import chat_schema, message_schema, vision_schema
from tools.serve_protocol.check_contract import Validator

ROOT = Path(__file__).resolve().parents[2]
WAV = ('UklGRjgAAABXQVZFZm10IBAAAAABAAEAgD4AAIA+AAABAAgAZGF0YRQAAACAgICA'
       'gICAgICAgICAgICAgICAgA==')
MP3_HEADER = '//OYxAAhgG6oP08A'


def request():
    return dict(messages=[dict(role='user', content=[
        dict(type='text', text='Read this speech'),
        dict(type='input_audio', input_audio=dict(data=WAV, format='wav'),
             prompt_cache_breakpoint=dict(mode='explicit', ttl='30m'))])],
        modalities=['text'], audio=None)


class ChatAudio(unittest.TestCase):
    def test_source_shape_and_role_are_consistent_in_all_schemas(self):
        original = request()
        good = [original]
        mp3 = copy.deepcopy(original)
        mp3['messages'][0]['content'][1]['input_audio'].update(format='mp3', data=MP3_HEADER)
        good.append(mp3)
        bad = []
        for role in ('system', 'developer', 'assistant', 'tool'):
            row = copy.deepcopy(original)
            row['messages'][0]['role'] = role
            bad.append(row)
        for key, value in (('format', 'flac'), ('data', ''), ('data', 1),
                           ('url', 'https://example.invalid/voice.wav')):
            row = copy.deepcopy(original)
            row['messages'][0]['content'][1]['input_audio'][key] = value
            bad.append(row)
        for schema in (chat_schema(), message_schema(), vision_schema()):
            validator = Validator(schema)
            for row in good:
                self.assertTrue(validator.is_valid(row), row)
            for row in bad:
                self.assertFalse(validator.is_valid(row), row)
        # Header acceptance makes no claim about decoded audio or ASR.
        self.assertEqual(original, request())

    def test_shared_audio_parts_without_charging_other_modalities(self):
        audio = request()['messages'][0]['content'][1]
        history = dict(role='assistant', audio=dict(id='audio_previous'))
        for schema in (chat_schema(), message_schema(), vision_schema()):
            check = Validator(schema)
            user = dict(role='user', content=[audio]*4)
            check.validate(dict(messages=[user, history, user]))
            over = dict(messages=[user, history, dict(user, content=[audio]*5)])
            errors = list(check.iter_errors(over))
            self.assertIn(['messages', 2, 'content', 4], [list(e.absolute_path) for e in errors])
            single = dict(messages=[dict(user, content=[audio]*9)])
            self.assertFalse(Draft202012Validator(schema).is_valid(single))
        png = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAAKE'
               'APFkHeRLAAAAAElFTkSuQmCC')
        visual = dict(type='image_url', image_url=dict(url='data:image/png;base64,' + png))
        Validator(vision_schema()).validate(dict(messages=[
            dict(role='user', content=[audio, visual]*8)]))

    def test_count_decoded_bytes_without_materializing_the_payload(self):
        schema = chat_schema()
        limits = schema['properties']['messages']['x-q4t-audio-items']
        self.assertEqual(limits, dict(source='input', limit=8, max_bytes=25 << 20))
        user = request()['messages'][0]
        body = dict(messages=[user, user])
        size = len(b64decode(WAV))
        limits['max_bytes'] = 2*size
        with patch.object(chat_client.base64, 'b64decode', wraps=b64decode) as decode:
            Validator(schema).validate(body)
            self.assertTrue(decode.called)
            self.assertLess(max(len(c.args[0]) for c in decode.call_args_list), len(WAV))
        limits['max_bytes'] -= 1
        error = next(Validator(schema).iter_errors(body))
        self.assertEqual(list(error.absolute_path), ['messages', 1, 'content', 1])

    def test_id3_requires_mpeg_after_the_entire_tag(self):
        mpeg = b64decode(MP3_HEADER)
        # A sync word in the body must not be mistaken for the actual codec.
        tag = b'ID3\x03\0\0\0\0\x02\0' + mpeg + bytes(256 - len(mpeg))
        body = request()
        part = body['messages'][0]['content'][1]['input_audio']
        check = Validator(chat_schema())
        for raw, ok in [(tag + mpeg, True), (tag + tag + mpeg, True),
                        (tag + b'fLaCabcdefghijk', False), (tag + b'\xff\xf1abcdefghijk', False),
                        (tag[:-1] + mpeg, False), (tag[:6] + b'\x80' + tag[7:] + mpeg, False)]:
            part.update(data=b64encode(raw).decode(), format='mp3')
            with patch.object(chat_client.base64, 'b64decode', wraps=b64decode) as decode:
                self.assertEqual(check.is_valid(body), ok)
                self.assertLessEqual(max(len(call.args[0]) for call in decode.call_args_list), 20)

    def test_container_is_checked_after_strict_base64(self):
        valid = b64decode(WAV)
        for data, field in [(WAV[:-1], 'data'), (WAV+'\n', 'data'), ('-'+WAV[1:], 'data'),
                            (WAV[:-3]+'B==', 'data'), ('aGVhZGVy', 'format'),
                            (MP3_HEADER, 'format'), (b64encode(valid[:-1]).decode(), 'format'),
                            (b64encode(valid.replace(b'fmt ', b'junk')).decode(), 'format')]:
            with self.subTest(data=data[:12], field=field):
                row = request()
                row['messages'][0]['content'][1]['input_audio']['data'] = data
                error = next(Validator(chat_schema()).iter_errors(row))
                self.assertEqual(list(error.absolute_path),
                                 ['messages', 0, 'content', 1, 'input_audio', field])

    def test_audio_output_requires_matching_modalities_and_options(self):
        text = dict(messages=[dict(role='user', content='Read the result')])
        options = dict(format='pcm16', voice='ryan')
        for schema in (chat_schema(), vision_schema()):
            check = Validator(schema)
            for modes in (['audio'], ['text', 'audio'], ['audio', 'text']):
                for voice in ('ryan', {'id': 'voice_example'}):
                    check.validate(dict(text, modalities=modes, audio=dict(options, voice=voice)))
            for modes in (None, ['text']):
                check.validate(dict(text, modalities=modes, audio=None))
            for fields in [dict(audio=options), dict(modalities=['audio']),
                           dict(modalities=['audio'], audio=None),
                           dict(modalities=['audio', 'audio'], audio=options),
                           dict(modalities=['audio'], audio=dict(options, format='pcm')),
                           dict(modalities=['audio'], audio=dict(options, voice={})),
                           dict(modalities=['audio'], audio=dict(options, voice='a\0b'))]:
                self.assertFalse(check.is_valid(dict(text, **fields)), fields)

    def test_assistant_audio_id_round_trips_without_repeating_content(self):
        audio = dict(id='audio_original')
        for schema in (chat_schema(), vision_schema(), message_schema()):
            check = Validator(schema)
            for content in ({}, {'content': None}, {'content': 'Earlier result'}):
                check.validate(dict(messages=[dict(role='assistant', audio=audio, **content)]))
            bad = [
                dict(role='user', content='hello', audio=audio),
                dict(role='assistant', audio=dict(audio, transcript='unexpected')),
                dict(role='assistant', audio=dict(id='audio_')),
                dict(role='assistant', audio=dict(id='audio_hello\n')),
                dict(role='assistant', audio=None),
            ]
            for message in bad:
                self.assertFalse(check.is_valid(dict(messages=[message])), message)

    def test_transport_checks_completed_audio_and_individual_stream_fragments(self):
        transport = json.loads((ROOT/'docs/serve-transport-v1.schema.json').read_bytes())
        check = lambda name, field: Validator(
            transport['$defs'][name]['properties']['choices']['items']['properties']
            [field]['properties']['audio'])
        complete = check('completion', 'message')
        delta = check('chunk', 'delta')
        audio = dict(id='audio_result', data='YQ==', transcript='hello', expires_at=1700000000)
        complete.validate(audio)
        full = '界' * ((1 << 20) // 3) + 'x'
        complete.validate(dict(audio, transcript=full))
        for invalid in ('', 'a\0b', full + 'x', '\ud800'):
            self.assertFalse(complete.is_valid(dict(audio, transcript=invalid)))
        delta.validate({'transcript': ''})
        for key in audio:
            delta.validate({key: audio[key]})
            self.assertFalse(complete.is_valid({k: v for k, v in audio.items() if k != key}))
        for invalid in ({}, {'bogus': 1}, {'expires_at': 0}, {'data': 4}, {'transcript': []}):
            self.assertFalse(delta.is_valid(invalid))

    def test_only_the_stream_expiry_choice_omits_finish_reason(self):
        transport = json.loads((ROOT/'docs/serve-transport-v1.schema.json').read_bytes())
        schema = transport['$defs']['chunk']['properties']['choices']['items']
        check = Validator(dict(schema, **{'$defs': transport['$defs']}))
        expiry = dict(index=0, delta={'audio': {'expires_at': 1700000000}}, logprobs=None)
        ordinary = dict(index=0, delta={'audio': {'data': 'YQ=='}}, logprobs=None)
        check.validate(expiry)
        check.validate(dict(ordinary, finish_reason=None))
        self.assertFalse(check.is_valid(dict(expiry, finish_reason=None)))
        self.assertFalse(check.is_valid(ordinary))

    def test_python_and_javascript_preserve_audio_order_data_and_cache_marker(self):
        row = request()
        original = copy.deepcopy(row)
        prepared = chat_client.with_json_schema(
            chat_client.make_request(row['messages'], []), dict(type='object'))
        self.assertEqual(prepared['messages'][0]['content'][:-1],
                         row['messages'][0]['content'])
        self.assertEqual(prepared['messages'][0]['content'][-1]['type'], 'text')
        script = '''
import {makeRequest, withJsonSchema} from './tools/examples/js/chat_client.mjs';
import fs from 'node:fs';
const messages = JSON.parse(fs.readFileSync(0, 'utf8'));
const value = withJsonSchema(makeRequest(messages), {type:'object'});
process.stdout.write(JSON.stringify(value.messages));
'''
        js = subprocess.run(['node', '--input-type=module', '-e', script],
            cwd=ROOT, input=json.dumps(row['messages']), text=True,
            capture_output=True, timeout=15)
        self.assertEqual(js.returncode, 0, js.stderr)
        messages = json.loads(js.stdout)
        self.assertEqual(messages[0]['content'][:-1], row['messages'][0]['content'])
        self.assertEqual(messages[0]['content'][-1]['type'], 'text')
        self.assertEqual(row, original)


if __name__ == '__main__':
    unittest.main()
