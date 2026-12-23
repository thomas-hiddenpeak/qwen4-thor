"""Keep historic voice evidence tied to its actual client, audio, and wire contract."""
from copy import deepcopy
import json
import unittest

from tools.native_tts.http_acceptance import sse
from . import archived_voice_evidence as voice
from .sdk_business_evidence import Catalog, EVIDENCE


class ArchivedVoiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()
        cls.proof = json.loads((EVIDENCE / voice.QUALIFICATION).read_bytes())
        cls.files, _ = voice.entries(EVIDENCE / 'serve-voice-sdk-tls-20261119',
                                     voice.run_members(), 'files')

    def test_only_original_client_and_valid_exchanges_are_indexed(self):
        _, packets, counts, source = voice.archived_voice_campaign(EVIDENCE, self.catalog)
        self.assertEqual((source['revision'], counts), (326, {'200': 10, '400': 2, '404': 5, '429': 1}))
        self.assertEqual({sdk for sdk, _ in packets}, {'python-3.55.1'})
        good = {r['trace'] for _, r in packets}
        self.assertEqual(len(good), 18)
        bad = source['unindexed_schema_failure']
        self.assertEqual((bad['method'], bad['status']), ('DELETE', 200))
        self.assertEqual({c['trace'] for c in self.proof['checks']} - good, {bad['trace']})
        self.assertEqual(self.proof['schema_counts'],
                         {'operation': 13, 'common_error': 3, 'stream': 2, 'rejected_object_enum': 1})
        self.assertFalse(any(r['path'].endswith('/transcriptions') for _, r in packets))
        self.assertEqual([s['samples'] for s in source['stages']], [83, 63])

    def test_reject_changed_sdk_or_wire(self):
        prefix = voice.ROOT + '01/'
        base = prefix + 'run/consent'
        original = json.loads(self.files[base + '.sdk.json'])
        port = json.loads(self.files[prefix + 'plan.json'])['edge_port']
        self.assertEqual(voice.read_exchange(self.files, prefix, 'consent', port)[0]['status'], 200)
        for change in ('version', 'request_hash', 'wire', 'clip'):
            files = self.files.copy()
            if change == 'wire':
                files[base + '.wire'] += b' '
            elif change == 'clip':
                request = json.loads(files[base + '.request.json'])
                request['clip']['sha256'] = '0' * 64
                files[base + '.request.json'] = json.dumps(request).encode()
            else:
                client = deepcopy(original)
                if change == 'version':
                    client['version'] = '3.42.1'
                else:
                    client['exchanges'][0]['request_sha256'] = '0' * 64
                files[base + '.sdk.json'] = json.dumps(client).encode()
            with self.subTest(change=change), self.assertRaises(ValueError):
                voice.read_exchange(files, prefix, 'consent', port)

    def test_unprompted_asr_must_read_same_wave_and_transcript(self):
        prefix = voice.ROOT + '01/run/speech-asr'
        raw = self.files[voice.ROOT + '01/run/speech.wire']
        wave, _ = sse(raw)
        transcript = self.proof['generated_speech']['transcript']
        verified = voice.asr_check(self.files, prefix, wave, transcript)
        self.assertEqual(verified, self.proof['generated_speech'])
        for audio, expected in [(wave[:-8], transcript), (wave, 'Other words.')]:
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                voice.asr_check(self.files, prefix, audio, expected)
        request = json.loads(self.files[prefix + '.request.json'])
        boundary = request['content_type'].split('boundary=')[1].encode()
        raw = self.files[prefix + '.request.body']
        prompt = b'--' + boundary + b'\r\nContent-Disposition: form-data; name="prompt"\r\n\r\n' + transcript.encode() + b'\r\n'
        with_prompt = prompt + raw
        files = dict(self.files)
        files[prefix + '.request.body'] = with_prompt
        files[prefix + '.request.json'] = json.dumps(
            dict(request, body_bytes=len(with_prompt), body_sha256=voice.digest(with_prompt))).encode()
        with self.assertRaisesRegex(ValueError, 'Unprompted'):
            voice.asr_check(files, prefix, wave, transcript)
