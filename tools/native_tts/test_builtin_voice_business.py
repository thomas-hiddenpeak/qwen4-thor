"""CPU regressions for evaluating named voices on one unchanged utterance."""
from io import BytesIO
import struct
import unittest
import wave

from tools.native_tts.builtin_voice_business import (
    TEXT, audio_measure, content_matches, faster_than, sdk_wave_mime,
)


def clip(active, padding=1, rate=24000):
    target = BytesIO()
    with wave.open(target, 'wb') as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        silent_window = bytes(960)
        voiced_window = struct.pack('<hh', 1000, -1000) * 240
        writer.writeframes(silent_window * padding + voiced_window * active +
                           silent_window * padding)
    return target.getvalue()


class BuiltinVoiceChecks(unittest.TestCase):
    def test_official_speech_binary_negotiation(self):
        self.assertTrue(sdk_wave_mime('application/octet-stream', 'application/octet-stream'))
        self.assertFalse(sdk_wave_mime('application/octet-stream', 'text/html'))
        self.assertFalse(sdk_wave_mime('audio/wav', 'application/octet-stream'))

    def test_rate_requires_speech_and_total_time_to_change(self):
        fast = audio_measure(clip(4))
        slow = audio_measure(clip(8))
        self.assertEqual((fast['duration_ms'], fast['active_span_ms']), (120, 80))
        self.assertTrue(faster_than(fast, slow))
        self.assertFalse(faster_than(slow, fast))
        self.assertFalse(faster_than(fast, audio_measure(clip(4, padding=8))))

    def test_rejects_invalid_wave_and_silence(self):
        for bad in (clip(4, rate=16000), clip(4)[:-4], clip(0), b'{}'):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                audio_measure(bad)

    def test_time_notation_preserves_the_utterance(self):
        self.assertTrue(content_matches(TEXT))
        self.assertTrue(content_matches('你好！会议下午3点开始'))
        for different in ('你好，会议下午四点开始。', '你好，会议下午三点结束。',
                          '您好，会议下午三点开始。', ''):
            self.assertFalse(content_matches(different))
