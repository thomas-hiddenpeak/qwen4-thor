"""Read a stored Chat audio response and continue it using a stock Python SDK."""
import base64
import hashlib
import importlib
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import openai


def run(config):
    assert config['version'] == openai.__version__
    assert urlsplit(config['base']).hostname == '127.0.0.1'
    directory = Path(config['output'])
    directory.mkdir(mode=0o700)
    rows = []

    def observe(response):
        request = response.request
        slot = len(rows) + 1
        assert slot <= 4
        (directory / f'{slot:02}.request').write_bytes(request.read())
        rows.append(dict(method=request.method, path=request.url.path,
                         query=request.url.query.decode('ascii'),
                         status=response.status_code,
                         id=response.headers.get('x-request-id')))
        # Pass each chunk on to the SDK as it arrives.
        original = response.stream
        module = importlib.import_module(type(response).__module__.split('.')[0])

        class RecordedStream(module.SyncByteStream):
            def __iter__(self):
                with (directory / f'{slot:02}.wire').open('xb') as sink:
                    for part in original:
                        if sink.tell() + len(part) > 2 << 20:
                            raise ValueError('recorded response exceeds its limit')
                        sink.write(part)
                        yield part

            def close(self):
                original.close()

        response.stream = RecordedStream()

    def api(key):
        transport = openai.DefaultHttpxClient(trust_env=False,
                                              event_hooks={'response': [observe]})
        return openai.OpenAI(api_key=key, base_url=config['base'],
                             http_client=transport, max_retries=0, timeout=75,
                             _strict_response_validation=True)

    expected = config['receipt']
    with api(config['owner']) as owner, api(config['other']) as other:
        saved = owner.chat.completions.retrieve(expected['chat_id'])
        audio = saved.choices[0].message.audio
        wav = base64.b64decode(audio.data, validate=True)
        digest = hashlib.sha256(wav).hexdigest()
        assert (saved.id, audio.id, audio.transcript, audio.expires_at) == (
            expected['chat_id'], expected['audio_id'], expected['spoken'],
            expected['expires_at'])
        assert digest == expected['wav_sha256'] and len(wav) == expected['wav_bytes']
        try:
            other.chat.completions.retrieve(saved.id)
        except openai.NotFoundError as err:
            assert err.status_code == 404 and err.code == 'object_not_found'
            error = type(err).__name__
        else:
            raise ValueError('the foreign client retrieved the stored response')
        prior = {'role': 'assistant', 'audio': {'id': audio.id}}
        question = {'role': 'user', 'content': config['follow']}
        parts, usage, finish = [], [], []
        with owner.chat.completions.create(
                model=config['model'], messages=[prior, question], temperature=0,
                max_completion_tokens=64, stream=True,
                stream_options={'include_usage': True, 'include_obfuscation': False},
                extra_body={'enable_thinking': False}) as stream:
            for event in stream:
                if event.usage:
                    usage.append(event.usage.prompt_tokens)
                for choice in event.choices:
                    if choice.delta.content:
                        parts.append(choice.delta.content)
                    if choice.finish_reason:
                        finish.append(choice.finish_reason)
        assert ''.join(parts) == expected['spoken'] and len(parts) > 1
        assert finish == ['stop'] and usage == [config['prompt_tokens']]
        if config['ordinary']:
            result = owner.chat.completions.create(
                model=config['model'], temperature=0, max_completion_tokens=32,
                messages=[{'role': 'user', 'content': config['ordinary_prompt']}],
                extra_body={'enable_thinking': False})
            assert result.choices[0].message.content.strip() == '42'
    for i, row in enumerate(rows, 1):
        for ext, field in (('request', 'body'), ('wire', 'wire')):
            row[field] = hashlib.sha256((directory / f'{i:02}.{ext}').read_bytes()).hexdigest()
    return dict(sdk='python-' + openai.__version__, strict=True, error=error,
                wav_sha256=digest, wav_bytes=len(wav), chunks=len(parts),
                finish=finish[0], prompt_tokens=usage[0], requests=rows)


if __name__ == '__main__':
    print(json.dumps(run(json.load(sys.stdin))))
