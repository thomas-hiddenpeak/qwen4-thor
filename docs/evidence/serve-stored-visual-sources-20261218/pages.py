"""Compare real SDK reads with local history restoration. No network access."""
import asyncio
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

root = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
sys.path.append(sys.argv[1])
sys.path.insert(0,str(root))
from jsonschema import ValidationError
from tools.ci.selected_unit import schema_versions_match
from tools.examples.chat_client import ProtocolError, restore_stored_messages
from tools.serve_chat_storage.python_client import (
    list_stored_messages, list_stored_messages_async, stored_messages_validator)

assert schema_versions_match()
completion = 'chatcmpl_visual'
mid = 'chatmsg_'+sha256((completion+':0').encode()).hexdigest()
png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC'
uri = 'data:image/png;base64,'+png
assert uri in (root/'tests/server_chat_message_profile_test.cpp').read_text()
remote = 'https://example.invalid/frame?q=@'
cases = {}


def image(s):
    return dict(type='image_url', image_url=dict(url=s) if isinstance(s,str) else s)


def case(label, parts, source=None):
    row = dict(id=mid, role='user', content=None, content_parts=parts)
    if source is not None:
        row['original_content_parts']=source
    cases[label]=dict(object='list',data=[row],first_id=mid,last_id=mid,has_more=False)


case('inline',[image(uri)])
case('raw-source',[image(uri)],[dict(image_url=png)])
case('remote',[image(remote)])
case('url-limit',[image('https://a.invalid/'+('x'*(8192-18)))])
case('remote-project',[image(remote)],[dict(type='image_url',image_url=remote)])
case('video',[image(uri),image(dict(url=uri,detail='auto'))],[
    dict(video_frames=[png,dict(url=uri,detail='auto')],video_timestamps=[0,1])])
case('raw-visible',[image(png)])
for label,value in [
        ('authority','https://a@b.invalid/p'),('empty-host','https:///p'),
        ('control','https://a.invalid/x\ty'),('backslash','https://a.invalid/a\\b'),
        ('too-long','https://a.invalid/'+('x'*(8193-18))),
        ('data-type','data:text/plain;base64,AA=='),('empty','data:image/jpeg;base64,'),
        ('padding','data:image/png;base64,AB=='),('alphabet','data:image/png;base64,A?==')]:
    case(label,[image(value)])
    case(label+'-project',[image(value)],[dict(image_url=value)])
for label,value in [('remote-frame',remote),('webp-frame','data:image/webp;base64,AA=='),
                    ('bad-frame','AA=*'),('pad-frame','AB==')]:
    case(label,[image(uri),image(value)],[dict(video_frames=[uri,dict(url=value)])])

if sys.argv[2:] == ['--fixtures']:
    print(json.dumps(dict(completion=completion,cases=cases)))
    raise SystemExit
validator=stored_messages_validator()


async def exercise(sync):
    seen=[]
    def dispatch(request):
        assert request.method=='GET' and request.url.host=='q4t.invalid'
        assert request.url.path==f'/v1/chat/completions/{completion}/messages'
        assert dict(request.url.params)==dict(limit='1',order='asc')
        seen.append(label)
        return httpx.Response(200,json=page)
    cls=httpx.Client if sync else httpx.AsyncClient
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=0,
        http_client=cls(transport=httpx.MockTransport(dispatch)))
    decisions={}
    try:
        for label,page in cases.items():
            original=deepcopy(page)
            try:
                restore_stored_messages(completion,[page],expected_count=1)
                restored=True
            except ProtocolError as error:
                restored=str(error)
            try:
                validator.validate(page)
                checked=True
            except ValidationError as error:
                checked=list(error.absolute_path)
            try:
                options=dict(validator=validator,expected_count=1,order='asc',limit=1)
                if sync:
                    result=list_stored_messages(client,completion,**options)
                else:
                    result=await list_stored_messages_async(client,completion,**options)
                assert result==page
                sdk=True
            except ValidationError as error:
                sdk=list(error.absolute_path)
            assert page==original
            decisions[label]=[checked,sdk,restored]
    finally:
        if sync:client.close()
        else:await client.close()
    assert seen==list(cases)
    return decisions


async def main():
    report=await exercise(True)
    assert report==await exercise(False)
    print(json.dumps(dict(version=openai.__version__,gets=len(report)*2,decisions=report)))


asyncio.run(main())
