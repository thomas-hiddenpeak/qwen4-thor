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

cfg = json.loads(sys.stdin.readline())
directory = Path(cfg['path'])
action = cfg['action']
url = cfg['url']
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
    assert req.url.query == b'beta=true'
    assert 'OpenAI-Beta' not in req.headers
    emit(path=req.url.raw_path.decode(), named=bool(getattr(getattr(client, 'beta', None), 'responses', None)))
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
    row = app._wire(resource)
    emit(response={k: row.get(k) for k in ('id', 'status', 'usage', 'model', 'metadata', 'previous_response_id')},
         output=[v for v in row['output'] if v['type'] != 'reasoning'])
    return recover(resource, original, response_id)


write, read, recover = app._save, app._read_revision, app.responses._recovered
app._save, app._read_revision, app.responses._recovered = save, read_once, observe
opts = dict(trust_env=False, follow_redirects=False,
            event_hooks={'request':[send], 'response':[headers]})
opts['verify'] = ssl.create_default_context(cafile=cfg['ca'])
with openai.OpenAI(base_url=url, api_key=cfg['token'], max_retries=2, timeout=35,
                   http_client=httpx.Client(**opts)) as client:
    job = app.ResponsesReleaseLookup(directory, client, **cfg['config'])
    print('ready', flush=True)
    assert sys.stdin.readline() == 'go\n'
    try:
        proof = (job.start if cfg['start'] else job.resume)(capabilities=cfg['caps'])
    except app.responses.ResponsePending as exc:
        emit(pending=exc.status, rid=exc.response_id)
    except ValueError as exc:
        assert action == 'wrong-selector' and str(exc) == 'unrelated Responses operation'
        emit(wrong_selector=True)
    else:
        emit(proof=proof)
