"""Read the actual SDK events to EOF and check the pinned project result."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import warnings

import openai
from pydantic import BaseModel, ValidationError
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader

assert __debug__


class Disconnect(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __init__(self, wire):
        self.wire = wire

    def __iter__(self):
        yield self.wire
        raise httpx.ReadError('fixture disconnect')

    async def __aiter__(self):
        yield self.wire
        raise httpx.ReadError('fixture disconnect')


class release(BaseModel):
    revision: int


data = json.load(sys.stdin)
parent,first,body,rid = (data[k] for k in ('parent','initial','request','id'))
program,child = parent['output']
calls = reader.response_client_calls(parent,request=first,response_id=parent['id'])
assert calls==[child]
expected = data['revision']
proof = {child['call_id']:json.dumps(dict(revision=expected))}
assert reader.verified_response_tool_submission(parent,proof,body,request=first,response_id=parent['id'])==body


def field(v,name):
    return v.get(name) if isinstance(v,dict) else getattr(v,name,None)


def parsed(reply):
    return [field(reply,'status'),field(field(reply,'output_parsed'),'revision')]


def confirm(reply,request):
    text = reader.response_structured_text(reply,request=request,response_id=rid)
    if text is None:
        return 'withheld'
    items = field(reply,'output')
    # This exact workflow authorizes one program followed by assistant messages.
    if not items or any(field(item,'type')!='message' or field(item,'role')!='assistant'
                        for item in items[1:]):
        return 'program-conflict'
    result = items[0]
    if not (field(result,'type')=='program_output' and field(result,'status')=='completed'
            and field(result,'call_id')==program['call_id'] and field(result,'result')==str(expected)):
        return 'program-conflict'
    # The reader checked the uncoerced JSON against the exact integer schema.
    return 'delivered' if json.loads(text)==dict(revision=expected) else 'answer-conflict'


async def run(sync):
    def send(req):
        assert req.url.host=='q4t.invalid' and not req.url.query
        assert req.headers['x-stainless-retry-count']=='0'
        if req.method=='GET':
            assert row['lookup'] and posted and not gets and req.url.path=='/v1/responses/'+rid
            gets.append(rid)
            return httpx.Response(200,json=row['saved'])
        assert req.method=='POST' and req.url.path=='/v1/responses'
        assert not posted
        posted.update(json.loads(req.content))
        target = deepcopy(body)
        if not stream:
            target.pop('stream_options')
            target.pop('stream')
        if high:
            fmt = posted['text']['format']
            assert fmt['name']=='release' and fmt['type']=='json_schema' and fmt['strict'] is True
            schema = fmt['schema']
            assert schema['required']==['revision'] and schema['properties']['revision']['type']=='integer'
            assert schema['type']=='object' and schema['additionalProperties'] is False
            target['text']['format'] = fmt
        assert posted==target, (mode,posted.keys()-target.keys(),target.keys()-posted.keys(),
                                [k for k in target if target.get(k)!=posted.get(k)])
        def expanded(snap):
            snap['text']['format'] = posted['text']['format']
            return snap
        if not stream:
            return httpx.Response(200,json=expanded(deepcopy(row['saved'])))
        records = deepcopy(row['events'])
        for event in records:
            if 'response' in event:
                expanded(event['response'])
        wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in records)
        payload = {'stream':Disconnect(wire.encode())} if name=='drop' else {'content':wire.encode()}
        return httpx.Response(200,headers={'content-type':'text/event-stream'},**payload)

    http = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(send),trust_env=False,follow_redirects=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
                                                         http_client=http,max_retries=0)
    results = {}
    try:
        for name,row in data['plan'].items():
            for mode in ('parse','stream','json','events'):
                high,stream = mode in ('parse','stream'),mode in ('stream','events')
                if (row['stream_only'] and not stream) or (row['lookup'] and mode!='events'):
                    continue
                posted,gets = {},[]
                request = deepcopy(body)
                if not stream or high:
                    request.pop('stream')
                if not stream:
                    request.pop('stream_options')
                if high:
                    request.pop('text')
                    request['text_format'] = release
                cursor = reader.ResponseStreamCursor(rid)
                raw,checked = None,None
                warning = False
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    try:
                        if mode=='stream':
                            manager = sdk.responses.stream(**request)
                            if sync:
                                with manager as events:
                                    terminal = reader.read_response_terminal(events,cursor=cursor,request=posted)
                                    try:
                                        raw = parsed(events.get_final_response())
                                    except RuntimeError as exc:
                                        assert name in ('failed','truncated') and 'response.completed' in str(exc)
                                        raw = type(exc).__name__
                            else:
                                async with manager as events:
                                    terminal = await reader.read_response_terminal_async(events,cursor=cursor,request=posted)
                                    try:
                                        raw = parsed(await events.get_final_response())
                                    except RuntimeError as exc:
                                        assert name in ('failed','truncated') and 'response.completed' in str(exc)
                                        raw = type(exc).__name__
                        else:
                            method = sdk.responses.parse if high else sdk.responses.create
                            reply = method(**request)
                            reply = reply if sync else await reply
                            if stream:
                                options = dict(cursor=cursor,request=posted)
                                if row['lookup']:
                                    options.update(retrieval_include=[],
                                                   retrieve_stored=sdk.responses.with_raw_response.retrieve)
                                terminal = (reader.read_response_terminal(reply,**options) if sync
                                            else await reader.read_response_terminal_async(reply,**options))
                            else:
                                terminal = reply
                                if high:
                                    raw = parsed(reply)
                        checked = confirm(terminal,posted)
                    except (httpx.ReadError,openai.APIConnectionError) as exc:
                        cause = exc.__cause__ if isinstance(exc,openai.APIConnectionError) else exc
                        assert name=='drop' and isinstance(cause,httpx.ReadError) and str(cause)=='fixture disconnect'
                        checked = 'disconnect:'+type(exc).__name__
                    except reader.ResponseStreamProtocolError as exc:
                        assert exc.response_id==rid
                        checked = str(exc)
                    except ValidationError as exc:
                        assert high and posted and name=='prose' and 'Checking' in str(exc)
                        checked = 'sdk:'+type(exc).__name__
                    warning = bool(caught)
                assert posted and gets==([rid] if row['lookup'] and name!='drop' else [])
                results[name+'/'+mode] = [raw,checked,cursor.terminal,cursor.sequence_number,warning,len(gets)]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
