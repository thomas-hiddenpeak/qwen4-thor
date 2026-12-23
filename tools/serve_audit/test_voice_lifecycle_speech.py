"""Validate the stock Speech transport separately from its WAV payload."""
import hashlib
import unittest

from .voice_lifecycle_business import BASE, TARGET, check_exchange


class SpeechExchangeTest(unittest.TestCase):
    def setUp(self):
        self.fields = dict(model=BASE, input=TARGET, response_format='wav',
                           voice={'id': 'voice_' + '1' * 32})
        digest = hashlib.sha256(b'fixture').hexdigest()
        self.row = dict(
            sdk='python-2.8.1', sdk_version='2.8.1', sdk_language='python',
            invocation='named', role='alpha', method='POST', path='/v1/audio/speech',
            query={}, request=self.fields, status=200, trace='req-' + '2' * 32,
            request_sha256=digest, response_sha256=digest, response_bytes=3884,
            request_accept='application/octet-stream', response_mime='application/octet-stream',
            sdk_ok=True, sdk_result=dict(bytes=3884, sha256=digest), reply=None,
            audio=dict(sha256=digest, rate=24000, samples=1920, peak=0.2, rms=0.1))

    def check(self):
        check_exchange(self.row, self.row['sdk'], 'alpha', 'speech', self.fields, None, 200)

    def test_binary_transport_with_wav(self):
        self.check()

    def test_missing_request_preference(self):
        del self.row['request_accept']
        with self.assertRaises(ValueError):
            self.check()

    def test_other_content_negotiation(self):
        for key, value in [('request_accept', '*/*'), ('response_mime', 'audio/wav')]:
            with self.subTest(key=key):
                original = self.row[key]
                self.row[key] = value
                with self.assertRaises(ValueError):
                    self.check()
                self.row[key] = original

    def test_different_codec(self):
        self.fields['response_format'] = 'pcm'
        with self.assertRaises(ValueError):
            self.check()

    def test_binary_transport_still_requires_decoded_audio(self):
        self.row['audio'] = None
        with self.assertRaises(ValueError):
            self.check()

    def test_sdk_result_must_match_the_body(self):
        self.row['sdk_result']['bytes'] -= 1
        with self.assertRaises(ValueError):
            self.check()
