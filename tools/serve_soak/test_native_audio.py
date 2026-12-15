"""Test scheduling, real loopback transport and independent round-trip replay."""
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tools.serve_soak import native_audio as audio, native_contract as contract


class AudioSoak(unittest.TestCase):
    def test_day_includes_warmup_hour_checkpoints_and_final_hour(self):
        config = contract.configuration('day', audio=True)
        self.assertEqual(config['audio_cycles'], [1, *range(60, 1441, 60)])
        self.assertEqual(contract.business_count(config, 60), 304)
        self.assertEqual(contract.checkpoint('day', 60, 3600, audio=True)['business_requests'], 304)
        self.assertEqual(config['limits']['chats'], 7251)
        self.assertEqual(contract.configuration('day')['limits']['chats'], 7201)

    def test_short_plan_rejects_changed_cycles_and_text_only_downgrade(self):
        plan = dict(contract.configuration('short', audio=True), version=2,
                    scenario='native_soak_audio_short', audio_roundtrip={},
                    requests=contract.requests('model'),
                    automatic_request_replay=False, day_run_owner='user')
        self.assertEqual(contract.validate_plan(plan)['limits']['chats'], 20)
        for mutation in [dict(audio_cycles=[1]), dict(scenario='native_soak_short'),
                         dict(version=1), dict(limits=contract.configuration('short')['limits'])]:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                contract.validate_plan(dict(plan, **mutation))

    def test_sampled_styles_alternate_without_changing_the_budget(self):
        plan = dict(contract.configuration('day', audio=True), version=3,
                    scenario='native_soak_audio_day', audio_roundtrip={'styles': ['fast', 'slow']},
                    requests=contract.requests('model'),
                    automatic_request_replay=False, day_run_owner='user')
        config = contract.validate_plan(plan)
        self.assertEqual([audio.reference_for(plan, i) for i in (1, 60, 120, 1440)],
                         ['fast', 'slow', 'fast', 'fast'])
        self.assertEqual((contract.business_count(config, 60), config['limits']['chats']), (304, 7251))
        for mutation in (dict(version=2), dict(audio_roundtrip={}),
                         dict(audio_roundtrip={'styles':['fast']})):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                contract.validate_plan(dict(plan, **mutation))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.audio = b'audio fixture\x00\xff\x01'
        self.reference = dict(speech=dict(input='Read this test.'), bytes=len(self.audio),
                              sha256=audio.digest(self.audio), asr_model='fixture-asr')

    def test_asr_upload_uses_a_valid_multipart_boundary(self):
        body, content_type = audio.multipart(self.audio, self.reference['asr_model'])
        message = BytesParser(policy=default).parsebytes(
            ('Content-Type: ' + content_type + '\r\n\r\n').encode() + body)
        boundary = message.get_boundary().encode('ascii')
        self.assertGreater(len(boundary), 0)
        self.assertLessEqual(len(boundary), 70)
        self.assertTrue(body.endswith(b'--' + boundary + b'--\r\n'))

    def run_http(self, *, fail=False):
        requests = []
        clip = self.audio
        sampled = 'request_sha256' in self.reference
        reference = self.reference
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *unused):
                pass

            def do_POST(self):
                data = self.rfile.read(int(self.headers['Content-Length']))
                requests.append((self.path, self.headers['Authorization']))
                if self.path == '/v1/audio/speech':
                    if sampled and (self.headers.get('Accept') != 'application/octet-stream' or
                                    audio.digest(data) != reference['request_sha256']):
                        self.send_error(400)
                        return
                    body, mime = clip, 'application/octet-stream' if sampled else 'audio/mpeg'
                else:
                    envelope = ('Content-Type: '+self.headers['Content-Type']+'\r\n\r\n').encode() + data
                    form = {part.get_param('name', header='content-disposition'): part
                            for part in BytesParser(policy=default).parsebytes(envelope).iter_parts()}
                    if (not fail and form['file'].get_payload(decode=True) == clip and
                            form['file'].get_content_type() == ('audio/wav' if sampled else 'audio/mpeg') and
                            form['file'].get_filename() == ('speech.wav' if sampled else 'speech.mp3') and
                            form['model'].get_content().strip() == 'fixture-asr' and
                            form['response_format'].get_content().strip() == 'json' and len(form) == 3):
                        text = reference['speech']['input'] if sampled else 'Read this test!'
                    else:
                        text = 'different words'
                    usage = dict(type='tokens', input_tokens=16, output_tokens=1,
                                 total_tokens=17, input_token_details=dict(
                                     audio_tokens=1, text_tokens=15))
                    body, mime = json.dumps(dict(text=text, usage=usage)).encode(), 'application/json'
                self.send_response(200)
                self.send_header('Content-Type', mime)
                self.end_headers()
                self.wfile.write(body)
        with HTTPServer(('127.0.0.1', 0), Server) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            stage = SimpleNamespace(budget=Mock(), output=self.directory, port=server.server_port,
                                    keys=dict(alpha='cpu-key'))
            try:
                audio.exercise(stage, 'cycle-0001', self.reference)
            finally:
                server.shutdown()
                thread.join(5)
        self.assertEqual(requests, [(p, 'Bearer cpu-key') for p in
                                     ('/v1/audio/speech', '/v1/audio/transcriptions')])
        self.assertEqual(stage.budget.reserve.call_count, 2)

    def test_asr_receives_the_complete_speech_and_wire_can_be_reverified(self):
        self.run_http()
        prefix = self.directory/'cycle-0001'
        audio.verify(self.reference, prefix)
        for name in ('speech.mp3', 'transcription-request.bin', 'transcription.json'):
            path = self.directory/('cycle-0001-' + name)
            old = path.read_bytes()
            path.write_bytes(b'{}' if name.endswith('json') else old[:-1])
            with self.subTest(name=name), self.assertRaises((ValueError, KeyError)):
                audio.verify(self.reference, prefix)
            path.write_bytes(old)

    def test_ambiguous_json_and_inconsistent_asr_accounting_fail_replay(self):
        self.run_http()
        prefix = self.directory/'cycle-0001'
        for name, extra in [('speech-http', b'"status":503,'),
                            ('transcription-http', b'"status":503,'),
                            ('speech-request', b'"input":"other",'),
                            ('transcription', br'"\u0074ext":"other",'),
                            ('transcription', b'"other":NaN,'),
                            ('transcription', b'"error":{},')]:
            path = self.directory/f'cycle-0001-{name}.json'
            wire = path.read_bytes()
            path.write_bytes(b'{' + extra + wire[1:])
            with self.subTest(name=name, extra=extra), self.assertRaises(ValueError):
                audio.verify(self.reference, prefix)
            path.write_bytes(wire)
        for before, after in [(b'"total_tokens": 17', b'"total_tokens": 16'),
                              (b'"output_tokens": 1', b'"output_tokens": true'),
                              (b'"audio_tokens": 1', b'"audio_tokens": true'),
                              (b'"text_tokens": 15', b'"text_tokens": 16'),
                              (b'"usage":', b'"unused":')]:
            with self.subTest(field=before), self.assertRaisesRegex(ValueError, 'token usage'):
                audio.verify_transcription(self.reference, wire.replace(before, after))
        audio.verify(self.reference, prefix)

    def test_a_different_transcript_fails_with_original_speech_and_reply_retained(self):
        with self.assertRaisesRegex(ValueError, 'spoken sentence'):
            self.run_http(fail=True)
        self.assertEqual((self.directory/'cycle-0001-speech.mp3').read_bytes(), self.audio)
        self.assertEqual(json.loads((self.directory/'cycle-0001-transcription.json').read_bytes())['text'],
                         'different words')

    def test_sampled_wave_request_matches_original_sdk_bytes_after_plan_serialization(self):
        from tools.native_tts.builtin_voice_prompts import STYLES, TEXT
        receipt = json.loads((audio.ROOT/audio.SPEECH_RECEIPT).read_bytes())['results']['primary']
        for style, instructions in STYLES.items():
            row = next(r for r in receipt['requests'] if r['label'] == f'ryan-{style}-speech')
            request = dict(model='qwen3-tts-12hz-1.7b-customvoice', input=TEXT, voice='ryan',
                           instructions=instructions, response_format='wav', speed=1.0)
            self.reference.update(speech=json.loads(json.dumps(request, sort_keys=True)),
                                  request_sha256=row['request_sha256'])
            self.assertEqual(audio.digest(audio.speech_body(self.reference)), row['request_sha256'])
        self.run_http()
        prefix = self.directory/'cycle-0001'
        audio.verify(self.reference, prefix)
        self.assertEqual((self.directory/'cycle-0001-speech.wav').read_bytes(), self.audio)
        http = self.directory/'cycle-0001-speech-http.json'
        response = json.loads(http.read_bytes())
        for mutation in (dict(accept='audio/mpeg'), dict(type='application/json'),
                         dict(request_sha256='0'*64)):
            http.write_text(json.dumps(dict(response, **mutation)))
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                audio.verify(self.reference, prefix)


if __name__ == '__main__':
    unittest.main()
