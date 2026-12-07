"""Replay actual Word and audio responses through an explicitly selected Python SDK."""
import base64
import gzip
import hashlib
import importlib
import json
from pathlib import Path
import sys
import subprocess

import openai


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def run(directory, fixture, version, projectors=None):
    assert openai.__version__ == version
    report = json.loads((directory/'managed.json').read_bytes())
    archive = (directory/'managed-wires.json.gz').read_bytes()
    assert sha(archive) == report['wire_archive_sha256']
    captures = json.loads(gzip.decompress(archive))
    http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
    word = fixture.read_bytes()
    model = 'qwen3.8-flash-next'
    expected = 'Real second paragraph'
    results = {}

    def input_for(content):
        data = 'data:application/msword;base64,' + base64.b64encode(content).decode()
        return [dict(role='user', content=[dict(type='input_file', filename='word.doc', file_data=data)])]

    for role, record in report['packages'].items():
        seen = []
        projected = {}
        steps = ('corrupt', 'count', 'document', 'audio', 'continuation', 'free-text')
        meta = record['outcomes']

        def respond(request):
            name = steps[len(seen)]
            uri = ('chat/completions' if name in ('audio','continuation') else
                   'responses/input_tokens' if name == 'count' else 'responses')
            assert request.url.host=='example.invalid' and request.url.path=='/v1/'+uri and request.method=='POST'
            body = json.loads(request.read())
            if name=='continuation':
                assert body['messages']==record['continuation_messages']
            elif name!='audio':
                got=base64.b64decode(body['input'][0]['content'][0]['file_data'].split(',',1)[1], validate=True)
                assert got == (word[:32] if name=='corrupt' else word)
            raw=base64.b64decode(captures[role+'/'+name],validate=True)
            pin=record['responses'][name]
            assert (len(raw),sha(raw))==(pin['bytes'],pin['sha256'])
            if projectors and name in ('document', 'free-text'):
                lang=request.headers['x-stainless-lang']
                ver=request.headers['x-stainless-package-version']
                assert lang=='python' and ver==version
                before=json.loads(raw)
                assert before['prompt_cache_retention']=='in_memory'
                converted=subprocess.run([projectors/('project-'+role),lang,ver],input=raw,
                    capture_output=True,check=True,timeout=5).stdout
                after=json.loads(converted)
                assert after==dict(before,prompt_cache_retention='in-memory')
                projected[name]=dict(original=sha(raw),wire=sha(converted),sdk_lang=lang,sdk_version=ver)
                raw=converted
            seen.append(name)
            media='text/event-stream' if name=='audio' and meta['audio_format']=='pcm16' else 'application/json'
            return http.Response(400 if name=='corrupt' else 200, content=raw,
                                 headers={'content-type':media,'x-request-id':'replay-'+name})

        with http.Client(transport=http.MockTransport(respond)) as carrier:
            with openai.OpenAI(api_key='replay',base_url='https://example.invalid/v1',http_client=carrier,
                               max_retries=0,_strict_response_validation=True) as api:
                try:
                    api.responses.create(model=model,input=input_for(word[:32]))
                except openai.BadRequestError as error:
                    assert error.status_code==400 and error.code=='invalid_file_document'
                else:
                    raise AssertionError('corrupt document accepted')
                counted=api.responses.input_tokens.count(model=model,input=input_for(word)).input_tokens
                document=api.responses.create(model=model,input=input_for(word))
                assert counted==document.usage.input_tokens==421 and json.loads(document.output_text)=={'paragraph':expected}

                stream=meta['audio_format']=='pcm16'
                completion=api.chat.completions.create(model=model, messages=[{'role':'user','content':expected}],
                    stream=stream,modalities=['audio'],audio={'voice':'ryan','format':meta['audio_format']})
                if stream:
                    pieces=[]
                    finishes=[]
                    usages=[]
                    with completion as chunks:
                        for chunk in chunks:
                            if chunk.usage is not None: usages.append(chunk.usage)
                            for choice in chunk.choices:
                                if choice.finish_reason: finishes.append(choice.finish_reason)
                                part=choice.delta.to_dict().get('audio')
                                if part is not None: pieces.append(part)
                    assert finishes==['stop'] and len(usages)==1
                    audio_id,=[p['id'] for p in pieces if 'id' in p]
                    text=''.join(p.get('transcript','') for p in pieces)
                    audio=b''.join(base64.b64decode(p['data'],validate=True) for p in pieces if 'data' in p)
                    usage=usages[0]
                else:
                    choice,=completion.choices
                    assert choice.finish_reason=='stop' and choice.message.content is None
                    spoken=choice.message.audio
                    audio_id,text=spoken.id,spoken.transcript
                    audio=base64.b64decode(spoken.data,validate=True)
                    usage=completion.usage
                assert usage.completion_tokens_details.audio_tokens>0
                assert (text,sha(audio),len(audio))==(expected,meta['audio_sha256'],meta['audio_bytes'])
                assert record['continuation_messages'][0]==dict(role='assistant',content=None,audio={'id':audio_id})
                follow=api.chat.completions.create(model=model,messages=record['continuation_messages'])
                assert follow.choices[0].message.content==expected
                answer=api.responses.create(model=model,input=input_for(word))
                assert answer.output_text==expected and answer.status=='completed'
        assert tuple(seen)==steps
        assert len(projected)==(2 if projectors else 0)
        results[role]=dict(responses=len(seen),count=counted,used=document.usage.input_tokens,
            free_text=answer.output_text,continued=follow.choices[0].message.content,audio_sha256=sha(audio),
            audio_bytes=len(audio),format=meta['audio_format'],native_negotiated=projected)
    return dict(sdk='python-'+version,strict=True,archive_sha256=sha(archive),results=results)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]) if len(sys.argv)>4 else None)))
