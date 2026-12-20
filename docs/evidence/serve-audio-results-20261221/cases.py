"""Historical speech wire, recorded translation formats and reconstructed diarized events."""
import base64
from functools import cache
import tarfile
import gzip
from hashlib import sha256
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SPEECH = BASE/'serve-session-speech-streams-20261205'
ASR = BASE/'serve-transcription-discovery-20261128'
TRANSLATION = BASE/'serve-audio-translation-20261124'


def verified(source, digest):
    data = source.read_bytes()
    assert sha256(data).hexdigest() == digest
    return data


@cache
def binary_samples():
    folder = BASE/'serve-speech-http-20261118'
    index = json.loads((folder/'index.json').read_bytes())
    archive = folder/'evidence.tar.gz'
    verified(archive, index['archive']['sha256'])
    samples = []
    with tarfile.open(archive,'r:gz') as tar:
        def read(path):
            data = tar.extractfile(path).read()
            assert sha256(data).hexdigest() == index['files'][path]['sha256']
            return data

        for i in range(6):
            stem = 'http-03/case-'+str(i)
            request = json.loads(read(stem+'.request.json'))
            http = json.loads(read(stem+'.http.json'))
            data = read(stem+'.wire')
            assert http['status'] == 200 and http['bytes'] == len(data)
            samples.append((request,http['headers']['Content-Type'],data))
    return samples


def capture(tag):
    speech = json.loads((SPEECH/'session-speech.json').read_bytes())
    campaign = json.loads(gzip.decompress(verified(SPEECH/'wire.json.gz', speech['wire_sha256'])))[tag]
    text = json.loads((ASR/'clients.json').read_bytes())
    spoken = json.loads(verified(ASR/'sdk-wire'/(tag+'.json'), text['sdk'][tag]['capture_sha256']))
    translation = json.loads((TRANSLATION/'issued-six-sdk-20261130.json').read_bytes())
    replies = json.loads(verified(TRANSLATION/'issued-six-sdk-wire-20261130.json', translation['wire_sha256']))
    assert speech['revision'] == 694 and text['publication'] == 602 and translation['revision'] == 634
    return campaign, spoken, replies


def wire(row, key):
    data = base64.b64decode(row[key], validate=True)
    assert sha256(data).hexdigest() == row[key+'_sha256']
    return data


def frames(rows):
    return ''.join('event: '+row['type']+'\r\ndata: '+json.dumps(row)+'\r\n\r\n' for row in rows).encode()


def cases(tag):
    campaign, spoken, replies = capture(tag)
    speech, asr = campaign['http'][2:4]
    request, stream = json.loads(wire(speech, 'request')), wire(speech, 'response')
    assert request['stream_format'] == 'sse' and request['response_format'] == 'wav'
    packets = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith(b'data: ')]
    wav = b''.join(base64.b64decode(row['audio'], validate=True) for row in packets[:-1])
    digest = sha256(wav).hexdigest()
    assert digest == campaign['sdk_result']['wav_sha256'] and wav in wire(asr,'request')
    asr_request = dict(model='qwen3-asr-0.6b')
    diarized = dict(asr_request, response_format='diarized_json')
    events, data = spoken['events'], spoken['unary']
    assert events[-1] == dict(data, type='transcript.text.done')
    assert data['segments'][1]['start'] < data['segments'][0]['end']
    rows = []

    def case(route, name, body, media, raw, want='reject', expected=None, code=200, headers=None):
        rows.append(dict(name=route+'/'+name, route=route, request=body, want=want, expected=expected,
                         code=code, raw=base64.b64encode(raw).decode(),
                         headers={'content-type':media, **(headers or {})}))

    def tts(name, raw, **kw):
        case('speech', name, request, 'text/event-stream', raw, **kw)

    def multi(name, raw, **kw):
        case('transcriptions', name, dict(diarized,stream=True), 'text/event-stream', raw, **kw)

    tts('wire', stream, want='accepted', expected=dict(digest=digest, usage=packets[-1]['usage']))
    tts('partial', stream.rstrip())
    tts('wrong-event', stream.replace(b'event: speech.audio.done', b'event: error'))
    tts('no-terminal', frames(packets[:-1]))
    tts('no-audio', frames(packets[-1:]))
    tts('wrong-usage', frames(packets[:-1]+[dict(packets[-1],usage=dict(packets[-1]['usage'],total_tokens=0))]))
    tts('duplicate-done', stream+frames(packets[-1:]))
    tts('duplicate-key', stream.replace(b'"input_tokens":',b'"input_tokens":1,"input_tokens":',1))
    tts('bad-base64', frames([dict(packets[0],audio=packets[0]['audio']+'!')]+packets[1:]))
    tts('lost-data',frames(packets[:1]+packets[2:]))
    tts('after',stream+frames(packets[:1]))
    binary = dict(request,stream_format='audio')
    case('speech','wav',binary,'audio/wav',wav,'accepted',dict(digest=digest,usage=None))
    case('speech','short-wav',binary,'audio/wav',wav[:-2])
    case('speech','wrong-mime',binary,'audio/pcm',wav)
    case('speech','pcm',dict(binary,response_format='pcm'),'audio/pcm',wav[44:],'accepted',
         dict(digest=sha256(wav[44:]).hexdigest(),usage=None))
    case('speech','odd-pcm',dict(binary,response_format='pcm'),'audio/pcm',wav[44:-1])

    original = wire(asr,'response')
    case('transcriptions','json',asr_request,'application/json',original,'accepted',json.loads(original))
    case('transcriptions','diarized',diarized,'application/json',json.dumps(data).encode(),'accepted',data)
    multi('events',frames(events),want='accepted',expected=events[-1])
    multi('cut',frames(events).rstrip())
    multi('lost',frames(events[:-1]))
    multi('lost-pair',frames(events[2:]))
    multi('extra',frames(events+events[-1:]))
    multi('speaker',frames([events[0],dict(events[1],speaker='other')]+events[2:]))
    multi('wrong-text',frames(events[:-1]+[dict(events[-1],text='other')]))
    multi('wrong-delta',frames([dict(events[0],segment_id='1')]+events[1:]))
    multi('bad-usage',frames(events[:-1]+[dict(events[-1],usage=dict(events[-1]['usage'],total_tokens=True))]))
    multi('missing-usage',frames(events[:-1]+[dict(events[-1],usage=None)]))
    multi('error',frames(events[:-1]+[dict(type='error',error={'message':'failed'})]))
    case('transcriptions','duplicate',asr_request,'application/json',original.replace(b'{',b'{"text":"",',1))
    case('transcriptions','bad-utf8',asr_request,'application/json',original.replace(b'"text":"',b'"text":"\xff',1))
    for key in ('python-2.33.0','node-7.47.0','python-3.42.1','python-3.55.1','node-6.34.0'):
        row = replies[key]['rows'][1]
        fmt = row['form']['response_format']
        body = dict(model='whisper-1', response_format=fmt, temperature=0)
        reply = row['response'].encode()
        assert sha256(reply).hexdigest() == row['reply_sha256']
        case('translations',fmt,body,row['content_type'],reply,'accepted',row['parsed'])
        if fmt in ('srt','vtt'):
            case('translations',fmt+'-cut',body,row['content_type'],reply.rstrip())
    translated = replies['node-7.47.0']['rows'][1]['response'].encode()
    for route, body, media, raw in [('speech',request,'text/event-stream',stream),
                                   ('transcriptions',dict(diarized,stream=True),'text/event-stream',frames(events)),
                                   ('translations',dict(model='whisper-1'),'application/json',translated)]:
        case(route,'206',body,media,raw,code=206)
        case(route,'range',body,media,raw,headers={'content-range':'bytes 0-2/7'})
        case(route,'length',body,media,raw,headers={'content-length':'1'})
        case(route,'media',body,media,raw,headers={'content-type':'text/html'})
        for code in (307,401,429,503,0):
            case(route,str(code),body,'application/json',b'{}',str(code) if code else 'lost',code=code,
                 headers={'location':'/other'} if code == 307 else {})
    for body, media, data in binary_samples():
        fmt = body['response_format']
        case('speech','native-'+fmt,body,media,data,'accepted',
             dict(digest=sha256(data).hexdigest(),usage=None), headers={'transfer-encoding':'chunked'})
        case('speech','damaged-'+fmt,body,media,data[:-1] if fmt != 'flac' else data[:42])
    # Synthetic paired controls for ordinary timestamps, kept separate from
    # the overlapping speaker observations above.
    verbose = dict(asr_request, response_format='verbose_json')
    word_only = dict(verbose,timestamp_granularities=['word'])
    a, b = dict(id=0,start=0,end=1,text='a'), dict(id=1,start=1,end=2,text='b')
    aligned = dict(text='a b', language='english', duration=2, usage=dict(type='duration',seconds=2))
    words = [dict(word='a',start=0,end=1),dict(word='b',start=1,end=2)]
    probability = dict(asr_request,include=['logprobs'])
    scored = dict(text='a',usage=json.loads(original)['usage'],
                  logprobs=[dict(token='a',bytes=[97],logprob=-0.5)])

    def check(name, body, value, valid=False, override=None):
        raw = override if override is not None else json.dumps(value).encode()
        case('transcriptions','review-'+name,body,'application/json',raw,
             'accepted' if valid else 'reject',value)

    check('clips',verbose,dict(aligned,segments=[a,b]),True)
    check('silence',verbose,dict(aligned,text='',segments=[]),True)
    check('lost-clips',verbose,dict(aligned,segments=[]))
    check('wrong-clips',verbose,dict(aligned,segments=[a,dict(b,text='c')]))
    check('empty-clip',verbose,dict(aligned,text='',segments=[dict(a,text='')]))
    check('overlap',verbose,dict(aligned,segments=[a,dict(b,start=0.9)]))
    check('word-only',word_only,dict(aligned,words=words),True)
    check('punctuation',word_only,dict(aligned,text='!',words=[]),True)
    check('word-order',word_only,dict(aligned,words=words[::-1]))
    check('bytes',probability,scored,True)
    check('score-silence',probability,dict(scored,text='',logprobs=[]),True)
    check('lost-scores',probability,dict(scored,logprobs=[]))
    check('fraction',probability,scored,override=json.dumps(scored).replace(
          '[97]', '[97.0000000000000001]').encode())
    for fmt,media in [('srt','application/x-subrip'),('vtt','text/vtt')]:
        first = '1\n00:00:03,000 --> 00:00:04,000\na\n\n'
        for name,start,end in [('limit','00:00:04,000','00:10:00,000'),
                               ('past','00:00:04,000','00:10:00,001'),
                               ('order','00:00:01,000','00:00:02,000')]:
            cues = first+'2\n'+start+' --> '+end+'\nb\n\n'
            if fmt == 'vtt':
                cues = 'WEBVTT\n\n'+cues.replace(',','.')
            case('translations','review-'+fmt+'-'+name,dict(model='whisper-1',response_format=fmt),
                 media,cues.encode(),'accepted' if name=='limit' else 'reject',cues)
    assert len(rows) == len({r['name'] for r in rows})
    return dict(rows=rows, audio=base64.b64encode(wav).decode())
