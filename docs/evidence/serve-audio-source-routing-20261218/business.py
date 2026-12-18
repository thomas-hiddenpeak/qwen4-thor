"""Real audio, invalid sources, a stored Chat and a second tenant in one private TLS service."""
import base64,hashlib,json,re,ssl,time
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path


def run(port,ca,keys,model,out,get,proc,ingress):
    stage=Path(__file__).resolve().parent
    root=stage.parents[1]
    files=stage/'media'
    from tools.serve_recovery.profile_evidence import ASR_TEXT
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,requests=[],status='INCOMPLETE',answers={})
    context=ssl.create_default_context(cafile=ca)
    transcript='/v1/audio/transcriptions'
    chat='/v1/chat/completions'
    check=lambda: proc.poll() is None and ingress.poll() is None and get('/readyz')[0]==200
    def snapshot():
        (out/'business.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    def call(name,path,data=None,content_type='application/json',tenant='alpha'):
        assert len(result['requests'])<12 and check()
        headers={'Authorization':'Bearer '+keys[tenant]}
        if isinstance(data,dict):
            data=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
        if data is not None:
            assert len(data)<1<<20
            headers['Content-Type']=content_type
            (out/(name+'.request')).write_bytes(data)
        method='POST' if data is not None else 'GET'
        start=time.monotonic()
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as connection:
            connection.request(method,path,data,headers)
            reply=connection.getresponse()
            raw=reply.read(1<<20)
        elapsed=time.monotonic()-start
        record=dict(name=name,tenant=tenant,method=method,path=path,status=reply.status,
                    bytes=len(data or b''),sha256=hashlib.sha256(data or b'').hexdigest(),
                    wire_sha256=hashlib.sha256(raw).hexdigest(),seconds=elapsed)
        (out/(name+'.wire')).write_bytes(raw)
        result['requests'].append(record)
        snapshot()
        assert reply.status<500 and check(),(name,reply.status,raw[:160])
        return reply.status,json.loads(raw)
    def transcribe(name,file,mime):
        raw=file.read_bytes()
        boundary='q4t-audio-routing-20261218'
        assert boundary.encode() not in raw
        body=('--'+boundary+'\r\nContent-Disposition: form-data; name="model"\r\n\r\nqwen3-asr-0.6b\r\n--'+boundary+
              '\r\nContent-Disposition: form-data; name="file"; filename="'+file.name+'"\r\nContent-Type: '+mime+
              '\r\n\r\n').encode()+raw+('\r\n--'+boundary+'--\r\n').encode()
        return call(name,transcript,body,'multipart/form-data; boundary='+boundary)
    def question(file):
        data=base64.b64encode(file.read_bytes()).decode()
        return dict(model=model,enable_thinking=False,temperature=0,max_completion_tokens=32,
            modalities=['text'],store=True,messages=[dict(role='user',content=[
                dict(type='text',text='录音中被描述为几乎停滞的事情是什么？只回答对应的两个汉字，不要解释。'),
                dict(type='input_audio',input_audio=dict(data=data,format='mp3'))])])
    def idle():
        for _ in range(80):
            assert check()
            status,data=get('/metrics')
            assert status==200
            def metric(k):
                value=re.search(rb'^q4t_'+k.encode()+rb' ([0-9.eE+-]+)$',data,re.M)
                assert value,k
                return int(float(value[1]))
            view={k:metric(k) for k in ('request_body_bytes','structured_workers_active','structured_workers_started_total',
                                         'structured_workers_reaped_total','prompt_tokens_total','generation_tokens_total')}
            if not view['structured_workers_active'] and not view['request_body_bytes']:
                return view
            time.sleep(.05)
        raise RuntimeError(view)
    try:
        result['before']=idle()
        wrong=call('wrong-codec',chat,question(files/'tagged.flac'))
        rejected=[transcribe('video-'+ext,root/'tests/fixtures/file_video'/name,'video/'+ext)
                  for ext,name in [('mp4','h264.mp4'),('webm','vp8.webm')]]
        result['after_invalid']=idle()
        clips={}
        for ext in ('flac','aac'):
            for form in ('voice','tagged'):
                name=form+'-'+ext
                clips[name]=transcribe(name,files/(form+'.'+ext),'audio/'+ext)
        clips['two']=transcribe('two',files/'two.mkv','audio/x-matroska')
        spoken=question(files/'tagged.mp3')
        status,answer=call('spoken',chat,spoken)
        assert status==200 and re.fullmatch(r'[a-zA-Z0-9_-]+',answer['id']),answer.get('error')
        query=chat+'/'+answer['id']+'/messages'
        history=call('stored',query)
        foreign=call('foreign',query,tenant='beta')
        plain=call('plain',chat,dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
                            temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False),tenant='beta')
        result['after']=idle()
        result['answers']={k:v.get('text') for k,(code,v) in clips.items()}
        result['answers']['spoken']=answer['choices'][0]['message']['content']
        result['answers']['plain']=plain[1]['choices'][0]['message']['content']
        snapshot()
        assert len(result['requests'])==12 and check()
        assert wrong[0]==400 and wrong[1]['error']['param']=='messages[0].content[1].input_audio.format',wrong
        assert all(code==400 and value['error']['code']=='invalid_file_audio' for code,value in rejected),rejected
        assert all(result['before'][k]==result['after_invalid'][k] for k in ('prompt_tokens_total','generation_tokens_total'))
        for code,value in clips.values():
            assert code==200, value
            u=value['usage']
            assert u['type']=='tokens' and 0<u['input_token_details']['audio_tokens']<=u['input_tokens']
            assert u['total_tokens']==u['input_tokens']+u['output_tokens'] and u['output_tokens']>0
        for ext in ('flac','aac'):
            assert clips['voice-'+ext]==clips['tagged-'+ext]
        assert clips['voice-flac']==clips['two']
        assert history[0]==200 and not history[1]['has_more'] and len(history[1]['data'])==1
        assert history[1]['data'][0]['content_parts']==spoken['messages'][0]['content']
        assert foreign[0]==404 and set(foreign[1])=={'error'}
        prep=answer['usage']['q4t_audio_preparation']
        assert all(prep[k]>0 for k in ('input_tokens','audio_tokens','output_tokens'))
        assert prep['audio_tokens']==answer['usage']['prompt_tokens_details']['audio_tokens']
        assert plain[0]==200 and all(v['choices'][0]['finish_reason']=='stop' for v in (answer,plain[1]))
        assert result['after']['structured_workers_started_total']-result['before']['structured_workers_started_total']==(
               result['after']['structured_workers_reaped_total']-result['before']['structured_workers_reaped_total'])
        result.update(status='PROTOCOL_PASS',audio_usage=prep,history_equal=True)
        assert result['answers']==dict({k:ASR_TEXT for k in clips},spoken='交易',plain='42'),result['answers']
        result['status']='PASS'
    finally:
        snapshot()
    return result
