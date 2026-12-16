"""Single explicit application action under a bounded SDK transport."""
import json, os, ssl, sys
from pathlib import Path
import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from tools.examples import response_project_receipt as app

cfg = json.load(sys.stdin)
directory = Path(cfg['path'])
action = cfg['action']
url = cfg['url']
offline = url == 'https://q4t.invalid/v1'
count = 0
current = None


def emit(**data):
    print(json.dumps(dict(pid=os.getpid(), sdk=openai.__version__, **data)), flush=True)


def send(req):
    global count, current
    count += 1
    assert count <= min(2, cfg['allowance'])
    assert req.headers['x-stainless-retry-count'] == '0'
    assert str(req.url).startswith(url + '/responses')
    if req.method == 'POST':
        body = json.loads(req.content)
        turn = body['metadata']['turn']
        assert turn in ('call', 'answer')
        operation = (app._load(directory/'intent')['call'] if turn == 'call' else
                     app._load(directory/'result')['answer'])
        assert body.get('q4t_replay_only') in (True, None)
        assert operation['key'] == req.headers['idempotency-key']
        assert operation['body'] == {k:v for k,v in body.items() if k!='q4t_replay_only'}
        current = turn + ('-lookup' if 'q4t_replay_only' in body else '-create')
        emit(request=current, key=operation['key'], body=body, method=req.method, retries=0)
    else:
        rid = str(req.url).split('?')[0].rsplit('/', 1)[1]
        assert req.method == 'GET' and rid.startswith('resp_')
        assert str(req.url).split('?')[0] == url + '/responses/' + rid
        current = next(name+'-get' for name in ('call','answer')
                       if (directory/(name+'-id')).exists()
                       and app._load(directory/(name+'-id'))['id']==rid)
        emit(request=current, rid=rid, method=req.method, retries=0)


def headers(rep):
    emit(http=rep.status_code, mime=rep.headers['content-type'],
         request_id=rep.headers.get('x-request-id'), turn=current)
    assert rep.status_code == 200
    if action == 'drop-' + current:
        assert not rep.is_stream_consumed
        os._exit(74)


def fixture(req):
    wire = cfg['wire'][current]
    if current == 'call-create':
        wire = json.dumps(dict(json.loads(wire), metadata=json.loads(req.content)['metadata']))
    return httpx.Response(200, stream=httpx.ByteStream(wire.encode()),
            headers={'content-type':'text/event-stream' if wire.startswith('event:') else 'application/json'})


def save(path, value):
    write(path, value)
    data = value if path.name != 'intent' else value['call']
    emit(saved=path.name, value=data)
    if action == 'cut-' + path.name:
        os._exit(74)


def read_once(intent):
    source = read(intent)
    emit(read=source)
    return source


def observe(resource, original, response_id):
    emit(response=app._wire(resource))
    return recover(resource, original, response_id)


write, read, recover = app._save, app._read_revision, app.responses._recovered
app._save, app._read_revision, app.responses._recovered = save, read_once, observe
record = app._AnswerEvents.record

def append(log, frame):
    record(log, frame)
    event=json.loads(frame)
    emit(committed=event)
    if action=='cut-delta' and event['type']=='response.output_text.delta':
        os._exit(74)

app._AnswerEvents.record = append
opts = dict(trust_env=False, follow_redirects=False,
            event_hooks={'request':[send], 'response':[headers]})
if offline:
    opts['transport'] = httpx.MockTransport(fixture)
else:
    opts['verify'] = ssl.create_default_context(cafile=cfg['ca'])
with openai.OpenAI(base_url=url, api_key=cfg['token'], max_retries=2, timeout=35,
                   http_client=httpx.Client(**opts)) as client:
    job = app.ResponsesReleaseLookup(directory, client, **cfg['config'])
    try:
        proof = (job.start if cfg['start'] else job.resume)(capabilities=cfg['caps'])
    except app.responses.ResponseStreamProtocolError as exc:
        if not offline or action!='reject':
            raise
        emit(rejected=type(exc).__name__)
    except app.responses.ResponsePending as exc:
        emit(pending=exc.status, rid=exc.response_id)
    else:
        emit(proof=proof)
