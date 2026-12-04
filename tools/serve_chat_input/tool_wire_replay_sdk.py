"""Decode recorded Chat input errors, function calls and a streamed continuation with the official Python SDK."""
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
import openai


def main():
    cfg = json.load(sys.stdin)
    endpoint = urlsplit(cfg['base'])
    assert (endpoint.scheme, endpoint.hostname, endpoint.path) == ('http', '127.0.0.1', '/v1')
    assert openai.__version__ == cfg['version']
    client = openai.OpenAI(base_url=cfg['base'], api_key='q4t-loopback', max_retries=0, timeout=8)
    results = []
    tool = None
    with client:
        for index, request in enumerate(cfg['requests']):
            if index < 6:
                try:
                    client.chat.completions.create(**request)
                except openai.BadRequestError as exc:
                    err = exc.response.json()['error']
                    assert exc.status_code == 400 and exc.param == err['param'] == cfg['params'][index]
                    assert exc.code == err['code'] == 'invalid_request'
                    results.append(dict(status=400, exception=type(exc).__name__, param=exc.param, code=exc.code))
                else:
                    raise AssertionError('bad Chat history succeeded')
            elif index == 6:
                value = client.chat.completions.create(**request)
                assert len(value.choices) == 1 and value.choices[0].finish_reason == 'tool_calls'
                call, = value.choices[0].message.tool_calls
                assert call.type == 'function' and call.function.name == 'read_project_release'
                assert json.loads(call.function.arguments) == {'record': 'files_expiration'}
                data = Path(cfg['document']).read_bytes()
                assert hashlib.sha256(data).hexdigest() == cfg['document_sha256']
                rec = json.loads(data)['publication']
                tool = dict(id=call.id, value={'revision': rec['publication_revision'], 'desired': rec['desired']})
                results.append(dict(status=200, call_id=call.id, tool=call.function.name, result=tool['value']))
            elif index == 7:
                returned = request['messages'][-1]
                assert returned['role'] == 'tool' and returned['tool_call_id'] == tool['id']
                assert json.loads(returned['content']) == tool['value']
                text = ''
                finished = []
                usage = None
                with client.chat.completions.create(**request) as stream:
                    for event in stream:
                        if event.usage is not None:
                            usage = event.usage
                        for choice in event.choices:
                            text += choice.delta.content or ''
                            if choice.finish_reason:
                                finished.append(choice.finish_reason)
                assert finished == ['stop'] and usage is not None and usage.completion_tokens > 0
                assert json.loads(text) == tool['value']
                results.append(dict(status=200, finish=finished, output=json.loads(text), tokens=usage.completion_tokens))
            else:
                assert index == 8
                value = client.chat.completions.create(**request)
                assert value.choices[0].message.content.strip() == '42'
                results.append(dict(status=200, independent_chat='42'))
    print(json.dumps(dict(sdk='python-' + openai.__version__, results=results)))


if __name__ == '__main__':
    main()
