"""Exercise validation errors and a successful typed Chat stream with a pinned OpenAI client."""
import json
import ssl
import sys

import openai


def run(config):
    captures = []
    def capture(response):
        request = response.request
        row = dict(method=request.method, path=request.url.path, query=request.url.query.decode('ascii'),
                   status=response.status_code,
                   request_id=response.headers.get('x-request-id'),
                   content_type=response.headers.get('content-type', '').split(';')[0])
        if response.status_code >= 400:
            response.read()
            row['error'] = response.json()['error']
        captures.append(row)

    tls = ssl.create_default_context(cafile=config['certificate'])
    transport = openai.DefaultHttpxClient(verify=tls, event_hooks={'response': [capture]}, trust_env=False)
    outcomes = []
    with openai.OpenAI(base_url=config['base'], api_key=config['key'], http_client=transport,
                       max_retries=0, timeout=45) as client:
        for case in config['cases']:
            body = dict(case['body'])
            if 'enable_thinking' in body:
                body['extra_body'] = {'enable_thinking': body.pop('enable_thinking')}
            name = case['name']
            caller = client.chat.completions.create if case['api'] == 'chat' else client.responses.create
            if name == 'chat_stream':
                content, finishes, ids = [], [], set()
                stream = caller(**body)
                chunks = 0
                with stream:
                    for chunk in stream:
                        chunks += 1
                        ids.add(chunk.id)
                        for choice in chunk.choices:
                            if choice.delta.content:
                                content.append(choice.delta.content)
                            if choice.finish_reason is not None:
                                finishes.append(choice.finish_reason)
                outcomes.append(dict(name=name, text=''.join(content), finish=finishes,
                                     ids=sorted(ids), chunks=chunks))
                continue
            try:
                caller(**body)
            except openai.APIStatusError as exc:
                outcomes.append(dict(name=name, kind=type(exc).__name__, status=exc.status_code,
                                     code=exc.code, type=exc.type, param=exc.param, request_id=exc.request_id))
            else:
                raise ValueError('invalid request was accepted: ' + name)
    return dict(language='python', version=openai.__version__, captures=captures, outcomes=outcomes)


if __name__ == '__main__':
    print(json.dumps(run(json.load(sys.stdin))))
