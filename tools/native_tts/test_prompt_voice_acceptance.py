import base64
import copy
import json
import unittest

from tools.native_tts import prompt_voice_acceptance as probe


class PromptVoiceReceiptTest(unittest.TestCase):
    def test_form_preserves_utf8_and_rejects_duplicate_fields(self):
        data = {'type': 'prompt', 'prompt': '柔和的声音'}
        self.assertEqual(probe.fields('application/json', json.dumps(data).encode()), data)
        mime = 'multipart/form-data; boundary=voice-sdk'
        def part(key, value):
            return (f'--voice-sdk\r\nContent-Disposition: form-data; name="{key}"'
                    f'\r\n\r\n{value}\r\n').encode()
        body = b''.join(part(k, v) for k, v in data.items())
        end = b'--voice-sdk--\r\n'
        self.assertEqual(probe.fields(mime, body+end), data)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            probe.fields(mime, body+part('type', 'audio_sample')+end)

    def test_live_receipt_requires_selected_voice_audio_transcript_and_close(self):
        voice = 'voice_' + '1'*32
        pcm = b'\x42\x10' * 1920
        events = [
            dict(type='session.started', session={'id': 'ls_1', 'audio': {'output': {'voice': {'id': voice}}}}),
            dict(type='session.input_transcript.delta', delta=probe.TARGET),
            dict(type='session.output_audio.delta', delta=base64.b64encode(pcm).decode()),
            dict(type='session.output_transcript.delta', delta=probe.TARGET),
            dict(type='session.closed'),
        ]
        answer = dict(close_code=1000, events=events)
        raw, receipt = probe.session_audio(answer, voice)
        self.assertEqual(raw, pcm)
        self.assertEqual(receipt['pcm_sha256'], probe.digest(raw))
        for change in ('other voice', 'empty audio', 'wrong content', 'missing final', 'abnormal close'):
            with self.subTest(change=change):
                changed = copy.deepcopy(answer)
                if change == 'other voice':
                    changed['events'][0]['session']['audio']['output']['voice']['id'] += 'x'
                elif change == 'empty audio':
                    changed['events'][2]['delta'] = ''
                elif change == 'wrong content':
                    changed['events'][3]['delta'] = 'Something else.'
                elif change == 'missing final':
                    changed['events'].pop()
                else:
                    changed['close_code'] = 1006
                with self.assertRaises(ValueError):
                    probe.session_audio(changed, voice)
