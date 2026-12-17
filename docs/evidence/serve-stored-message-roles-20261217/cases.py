"""Use original single-page IDs and keep each case independent of the next page."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())
WIRE = ROOT / 'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz'


def pages():
    native = json.loads(gzip.decompress(WIRE.read_bytes()))
    completion = native[3]['path'].split('/')[4]
    first = json.loads(native[3]['body'])
    assert first['has_more'] and len(first['data']) == 2
    user, assistant = first['data']
    assert user['role'] == 'user' and assistant['role'] == 'assistant'
    assert 'original_content_parts' in assistant and 'refusal' in assistant
    yield 'original', completion, first, True
    valid_name = '查' * 1365 + 'a'
    voice = dict(id='audio_ref')
    for role in ('user', 'system', 'developer'):
        for name, fields, valid in (
                ('plain', dict(content='', audio=None, name=valid_name), True),
                ('parts', dict(content='x', content_parts=[dict(type='text', text='x')]), True),
                ('missing', dict(content=None), False),
                ('empty-parts', dict(content=None, content_parts=[]), False),
                ('voice', dict(audio=voice), False),
                ('refusal', dict(refusal='cannot answer'), False),
                ('refusal-null', dict(refusal=None), False),
                ('name', dict(name=valid_name + 'b'), False)):
            value = deepcopy(first)
            value['data'][0].update(role=role, **fields)
            yield role + '-' + name, completion, value, valid
    for name, fields, valid in (
            ('null', dict(content=None, content_parts=None), True),
            ('voice', dict(content=None, content_parts=None, audio=voice), True),
            ('refusal', dict(content=None, content_parts=None, refusal='no'), True),
            ('name-limit', dict(content='ok', content_parts=None, name=valid_name), True),
            ('name', dict(content='ok', content_parts=None, name=valid_name + 'b'), False),
            ('empty-parts', dict(content=None, content_parts=[]), False)):
        value = deepcopy(first)
        value['data'][1] = dict(id=assistant['id'], role='assistant', **fields)
        yield 'assistant-' + name, completion, value, valid
