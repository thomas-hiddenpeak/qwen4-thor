"""Use one installed OpenAI Python reader against a real retained Response."""
import base64
import hashlib
import json
import os
import ssl
import sys

import openai


def main():
    plan = json.load(sys.stdin)
    tls = ssl.create_default_context(cafile=plan['ca'])
    with openai.DefaultHttpxClient(verify=tls, trust_env=False, timeout=120) as http:
        sdk = openai.OpenAI(base_url=plan['base'], api_key=os.environ['Q4T_AUDIO_TEST_KEY'],
                            max_retries=0, http_client=http)
        if plan['operation'] == 'create':
            stream = sdk.responses.create(
                model=plan['model'], input=plan['input'], max_output_tokens=1600,
                reasoning={'effort': 'none'}, temperature=0, stream=True, store=True,
                extra_body={'q4t_audio': {'voice': 'Ryan', 'format': 'pcm16'},
                            'stream_options': {'include_obfuscation': False}})
        else:
            stream = sdk.responses.retrieve(
                plan['id'], stream=True, extra_query={'include_obfuscation': 'false'})
        rows = []
        data = []
        transcripts = []
        with stream:
            for event in stream:
                rows.append({'type': event.type, 'sequence': event.sequence_number,
                             'sdk_type': type(event).__name__})
                if event.type == 'response.audio.delta':
                    data.append(event.delta)
                if event.type == 'response.audio.transcript.delta':
                    transcripts.append(event.delta)
                if event.type in ('error', 'response.failed', 'response.incomplete'):
                    raise RuntimeError(str(event)[:1200])
                if event.type == 'response.completed':
                    final = event.response
        samples = base64.b64decode(''.join(data), validate=True)
        assert final.status == 'completed' and samples
        print(json.dumps(dict(version=openai.__version__, id=final.id, rows=rows,
                              sha256=hashlib.sha256(samples).hexdigest(),
                              bytes=len(samples), transcript=''.join(transcripts))))
if __name__ == '__main__':
    main()
