"""Measure the advertised local CustomVoice speakers through an official SDK."""
from array import array
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import wave

from tools.native_tts.prompt_voice_acceptance import fields
from tools.native_tts.utterance_acceptance import normalize
from tools.native_tts.voice_sdk import execute, VERSION

TEXT = '你好，会议下午三点开始。'
VOICES = ('serena', 'vivian', 'uncle_fu', 'ryan', 'aiden',
          'ono_anna', 'sohee', 'eric', 'dylan')
STYLE_VOICES = ('vivian', 'ryan')
STYLES = {
    'fast': '请用很快的语速清晰地说出这句话，不要增加或重复词语。',
    'slow': '请放慢语速，清晰地说出这句话，不要增加或重复词语。',
}
ACTIONS = {'speech':'/audio/speech', 'transcribe':'/audio/transcriptions',
           'chat':'/chat/completions'}
RATE = 24000
WINDOW = RATE // 50


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def content_matches(text):
    return normalize(text) in {normalize(TEXT), normalize(TEXT.replace('三点', '3点'))}


def sdk_wave_mime(accept, mime):
    # The official Python speech method explicitly requests binary delivery.
    return accept == 'application/octet-stream' and mime == 'application/octet-stream'


def audio_measure(raw):
    require(44 < len(raw) <= (1 << 20) and raw[:4] == b'RIFF' and
            raw[8:12] == b'WAVE' and int.from_bytes(raw[4:8], 'little') == len(raw)-8,
            'incomplete or unbounded WAV')
    with wave.open(BytesIO(raw), 'rb') as reader:
        require((reader.getnchannels(), reader.getsampwidth(), reader.getframerate(),
                 reader.getcomptype()) == (1, 2, RATE, 'NONE'), 'unexpected PCM format')
        frames = reader.getnframes()
        pcm = reader.readframes(frames)
    require(0 < frames <= 200*1920 and len(pcm) == frames*2, 'truncated or oversized PCM')
    samples = array('h')
    samples.frombytes(pcm)
    if sys.byteorder != 'little':
        samples.byteswap()
    peak = max(abs(v) for v in samples)
    require(peak > 327, 'silent or near-silent waveform')
    powers = []
    for start in range(0, len(samples), WINDOW):
        block = samples[start:start+WINDOW]
        powers.append(sum(v*v for v in block)/len(block))
    # A 20 ms window must clear both the absolute floor and a relative floor.
    threshold = max((0.005*32768)**2, max(powers)*0.0004)
    active = [i for i, power in enumerate(powers) if power > threshold]
    require(len(active) >= 2, 'insufficient audible speech span')
    first = active[0]*WINDOW
    last = min(frames, (active[-1]+1)*WINDOW)
    return dict(frames=frames, duration_ms=frames*1000/RATE, leading_samples=first,
                active_span_ms=(last-first)*1000/RATE, peak=peak,
                pcm_sha256=sha(pcm), wave_sha256=sha(raw))


def faster_than(fast, slow):
    return (slow['duration_ms'] - fast['duration_ms'] >= 20 and
            slow['active_span_ms'] - fast['active_span_ms'] >= 20)


def main(config):
    directory = Path(config['output']).resolve(strict=True)
    require(tuple(config['advertised_voices']) == VOICES, 'actual voice list differs')
    selected = [(v, 'neutral', None) for v in VOICES]
    selected += [(v, style, text) for v in STYLE_VOICES for style, text in STYLES.items()]
    rows = []
    calls = []

    def call(label, action, body, audio=None):
        require(len(calls) < 27, 'SDK request limit')
        inputs = dict(base_url=config['base_url'], ca=config['ca'], expected_version=VERSION,
                      api_key=config['key'], action=action, request=body)
        if audio is not None:
            inputs['audio'] = dict(path=str(audio), sha256=sha(audio.read_bytes()))
        receipt, wire, sent = execute(inputs)
        require(len(receipt['exchanges']) == 1 and receipt['version'] == VERSION,
                'SDK exchange missing or repeated')
        ex = receipt['exchanges'][0]
        require((ex['method'], ex['url'], ex['sdk_language'], ex['sdk_version']) ==
                ('POST', config['base_url']+ACTIONS[action], 'python', VERSION)
                and ex['request_sha256'] == sha(sent), 'SDK route or bytes differ')
        wanted = dict(body)
        if audio is not None:
            wanted['file'] = {'filename':audio.name, 'sha256':inputs['audio']['sha256']}
        require(fields(ex['content_type'], sent) == wanted, 'serialized request/input differs')
        for suffix, data in (('.request', sent), ('.wire', wire)):
            with (directory/(label+suffix)).open('xb') as output:
                output.write(data)
        request_id = ex['response_headers'].get('x-request-id')
        require(isinstance(request_id, str) and request_id, 'missing request ID')
        item = dict(label=label, action=action, status=ex['status'], id=request_id,
                    request_sha256=sha(sent), wire_sha256=sha(wire), ok=receipt['ok'],
                    accept=ex['accept'], mime=ex['response_headers'].get('content-type','').split(';')[0].strip())
        calls.append(item)
        (directory/'requests.json').write_text(json.dumps(calls,ensure_ascii=False,indent=2)+'\n')
        if receipt['ok']:
            require(item['status']==200, 'successful SDK call without HTTP 200')
        else:
            item['sdk_error'] = receipt.get('error',{}).get('type')
        return item, receipt, wire

    for voice, style, instruction in selected:
        label = voice+'-'+style
        body = dict(model=config['tts'], input=TEXT, voice=voice,
                    response_format='wav', speed=1.0)
        if instruction is not None:
            body['instructions'] = instruction
        invocation, receipt, raw = call(label+'-speech','speech',body)
        row = dict(voice=voice, style=style, speech_status=invocation['status'])
        rows.append(row)
        if invocation['ok']:
            require(receipt['result']['sha256']==sha(raw), 'SDK WAV differs from wire')
            require(sdk_wave_mime(invocation['accept'], invocation['mime']), 'SDK binary media negotiation differs')
            info = audio_measure(raw)
            row['audio'] = info
            fixture = directory/(label+'.wav')
            with fixture.open('xb') as output:
                output.write(raw)
            asr = dict(model=config['asr'], response_format='json')
            transcription, decoded, response = call(label+'-asr','transcribe',asr,fixture)
            row['asr_status'] = transcription['status']
            if transcription['ok']:
                text = json.loads(response)['text']
                require(text == decoded['result']['text'], 'SDK transcript differs from wire')
                row.update(transcript=text, content_matches=content_matches(text))
        (directory/'speakers.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
    chat_body = dict(model=config['chat'],temperature=0,max_completion_tokens=32,
        messages=[{'role':'user','content':'Compute 17 + 25. Reply only with the decimal number.'}],
        enable_thinking=False)
    chat, decoded, wire = call('independent-chat','chat',chat_body)
    answer = ''
    if chat['ok']:
        answer = json.loads(wire)['choices'][0]['message']['content'].strip()
        require(answer == decoded['result']['choices'][0]['message']['content'].strip(),
                'SDK Chat differs from wire')
    styles = {}
    for voice in STYLE_VOICES:
        group = {r['style']:r for r in rows if r['voice']==voice}
        fast, slow = group['fast'], group['slow']
        styles[voice] = dict(fast_then_slow=all('audio' in r for r in (fast, slow)) and
                             faster_than(fast['audio'],slow['audio']),
                             matched_text=all(r.get('content_matches') is True for r in (fast,slow)))
    spoken = [r for r in rows if 'audio' in r]
    neutral = [r['audio']['pcm_sha256'] for r in spoken if r['style']=='neutral']
    result = dict(version=VERSION, target=TEXT, rows=rows, styles=styles, calls=calls,
                  distinct_neutral_pcm=len(set(neutral)), independent_answer=answer,
                  transport_pass=len(calls)==27 and all(c['ok'] for c in calls) and answer=='42',
                  matching_transcripts=sum(r.get('content_matches') is True for r in rows),
                  unique_request_ids=len({c['id'] for c in calls}))
    result['quality_pass'] = (len(set(neutral)) == len(VOICES) and
                              result['matching_transcripts']==len(selected) and
                              all(s['fast_then_slow'] and s['matched_text'] for s in styles.values()))
    with (directory/'sdk-result.json').open('x') as output:
        json.dump(result,output,ensure_ascii=False,indent=2)
        output.write('\n')
    print(json.dumps({k:result[k] for k in ('version','transport_pass','quality_pass',
          'matching_transcripts','distinct_neutral_pcm','styles','independent_answer')},
          ensure_ascii=False))

if __name__ == '__main__':
    request = sys.stdin.buffer.read(65537)
    require(len(request) <= 65536, 'input bound')
    main(json.loads(request))
