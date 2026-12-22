"""Vary one Chat token probability at a time in the recorded project reply."""
from pathlib import Path
import json
import runpy

FIXTURE = Path(__file__).resolve().parent.parent/'serve-chat-generation-fields-20261222/cases.py'
TOKENS = {
    'zero':'0', 'signed':'-0.0', 'large-zero':'0e1000001', 'ordinary':'-0.25',
    'close':'-0.99999999999999999', 'small':'-5e-324', 'large':'-1.5e20',
    'underflow':'-1e-400', 'positive-tiny':'1e-400', 'positive':'1e-30',
    'overflow':'-1e309', 'string':'"-1"', 'boolean':'false', 'null':'null',
}


def cases():
    source = runpy.run_path(str(FIXTURE))
    for family in ('content','refusal'):
        for which in ('token','alternative'):
            reply = source['example'](family)
            row = reply['choices'][0]['logprobs'][family][0]
            if which=='alternative':
                row = row['top_logprobs'][0]
            row['logprob'] = '#score'
            parts = source['events'](reply,None)
            for variant,literal in TOKENS.items():
                def encode(value):
                    return json.dumps(value,ensure_ascii=False).replace('"#score"',literal)
                stream = ''.join('data: '+encode(part)+'\n\n' for part in parts)+'data: [DONE]\n\n'
                yield '/'.join([family,which,variant]),dict(
                    id=reply['id'],family=family,which=which,literal=literal,
                    reply=encode(reply),sse=stream)
