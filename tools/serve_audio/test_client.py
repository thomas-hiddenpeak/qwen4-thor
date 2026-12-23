import json
from types import SimpleNamespace
import unittest

from tools.serve_audio.client import read_audio

MODEL = dict(model='alias', file=b'test')
USAGE = dict(type='tokens', input_tokens=2, output_tokens=1, total_tokens=3,
             input_token_details=dict(audio_tokens=1, text_tokens=1))


def response(body, media='application/json', length=None):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {'content-type':media, 'content-length':str(len(raw) if length is None else length)}
    return SimpleNamespace(http_response=SimpleNamespace(status_code=200, content=raw, headers=headers))


def asr(value, **fields):
    return read_audio(response(value), 'transcriptions', dict(MODEL, **fields))


class AudioResultTest(unittest.TestCase):
    def test_silence_is_not_a_lost_response(self):
        for fmt, media, raw in [('text','text/plain',b''), ('srt','application/x-subrip',b''),
                                ('vtt','text/vtt',b'WEBVTT\n\n')]:
            body = dict(MODEL, response_format=fmt)
            self.assertEqual(read_audio(response(raw, media), 'transcriptions', body), raw.decode())
            with self.assertRaises(ValueError):
                read_audio(response(raw, media, 1), 'transcriptions', body)
        with self.assertRaises(ValueError):
            asr(b'')

    def test_streamed_silence_still_requires_done(self):
        value = dict(type='transcript.text.done', text='', usage=USAGE)
        raw = ('event: transcript.text.done\ndata: '+json.dumps(value)+'\n\n').encode()
        body = dict(MODEL, stream=True, response_format='text')
        self.assertEqual(read_audio(response(raw,'text/event-stream'), 'transcriptions', body), value)
        for bad in [raw[:-1],raw+raw,b': keep-alive\n\n',b'data: [DONE]\n\n']:
            with self.assertRaises(ValueError):
                read_audio(response(bad,'text/event-stream'), 'transcriptions', body)

    def test_words_and_segment_times(self):
        args = dict(response_format='verbose_json', timestamp_granularities=['segment','word'])
        value = dict(text='a', language='english', duration=1, usage=dict(type='duration',seconds=1),
                     words=[dict(word='a',start=0.1,end=0.8)], segments=[dict(id=0,start=0,end=1,text='a')])
        self.assertEqual(asr(value,**args), value)
        for change in [dict(segments=None),dict(segments=[]),dict(text='b'),
                       dict(words=value['words']*2),dict(words=[dict(word='a',start=1,end=2)]),
                       dict(usage=dict(type='duration',seconds=True))]:
            with self.assertRaises(ValueError):
                asr(dict(value,**change),**args)

    def test_transcript_probabilities_and_exact_tokens(self):
        row = dict(token='a',logprob=-0.5,bytes=[97])
        value = dict(text='a', logprobs=[row],usage=USAGE)
        self.assertEqual(asr(value, include=['logprobs']), value)
        for bad in [dict(value,logprobs=[]), json.dumps(value).replace('[97]','[97.0000000000000001]').encode()]:
            with self.assertRaises(ValueError):
                asr(bad, include=['logprobs'])
        for change in [dict(bytes=[True]),dict(logprob=0.1),dict(bytes=[256])]:
            with self.assertRaises(ValueError):
                asr(dict(value,logprobs=[dict(row,**change)]),include=['logprobs'])
        with self.assertRaises(ValueError):
            asr(json.dumps(value).replace('"input_tokens": 2','"input_tokens": 2.0000000000000001').encode())

    def test_translation_format(self):
        value = dict(text='test', language='english', duration=1.2)
        body = dict(MODEL, response_format='verbose_json')
        self.assertEqual(read_audio(response(value),'translations',body), value)
        with self.assertRaises(ValueError):
            read_audio(response(value),'translations',MODEL)
        with self.assertRaises(ValueError):
            read_audio(response(dict(value, language='other')),'translations',body)

    def test_subtitle_shape(self):
        body = dict(MODEL,response_format='srt')
        cue = b'1\n00:00:01,500 --> 00:00:03,000\nTest\n\n'
        for raw in [cue,cue[:-1],b'2'+cue[1:],cue.replace(b'03,000',b'01,000'),
                    cue+b'2'+cue[1:],cue.replace(b'00:03,000',b'10:00,001')]:
            if raw == cue:
                self.assertEqual(read_audio(response(raw,'application/x-subrip'),'translations',body), cue.decode())
            else:
                with self.assertRaises(ValueError):
                    read_audio(response(raw,'application/x-subrip'),'translations',body)
