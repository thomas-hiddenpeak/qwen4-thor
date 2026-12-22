"""Derive Chat result parts from the retained parallel and audio/refusal histories."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
HISTORY = runpy.run_path(str(HERE.parent / 'serve-chat-conditional-history-20261219' / 'verify.py'))
VOICE = HERE.parent / 'serve-audio-refusal-citations-20261220' / 'https.json.gz'
WIRE = json.loads(gzip.decompress(VOICE.read_bytes()))['wire']


def cases():
    rows = {}

    def add(name, value, *, source='tools', prefix=None):
        fixture = deepcopy(HISTORY['replies']()[source])
        reply = fixture['reply']
        assistant = reply['choices'][0]['message']
        if source == 'legacy':
            outputs = [dict(role='function', name='read', content=value)]
            assistant = {k:v for k,v in assistant.items() if k != 'tool_calls'}
        else:
            outputs = [dict(role='tool', tool_call_id=c['id'], content=deepcopy(value))
                       for c in assistant['tool_calls']]
        history = deepcopy(prefix or HISTORY['SEED']['messages'])
        body = dict(model=reply['model'], messages=history+[assistant]+outputs)
        rows[name] = dict(body=body, prefix=history, reply=reply, error=source=='bad-args',
                          results={k:deepcopy(value) for k in fixture['results']})

    text = dict(text='版本 794😀')
    marker = dict(mode='explicit', ttl='12h')
    mixed = [dict(text=''),dict(type='text', text='第一段\n'),dict(text, prompt_cache_breakpoint=marker)]
    add('omitted',[text])
    add('typed',[dict(text,type='text')])
    add('mixed',mixed)
    add('error',mixed, source='bad-args')
    add('empty',[dict(text='')])
    add('plain','794')
    add('legacy-null',None,source='legacy')
    add('legacy-array',[text],source='legacy')
    for label, op in (('short','short_json'),('long','long_sse')):
        prior = json.loads(WIRE[op+'.request'])['messages']
        add(label, mixed, prefix=prior)
        add(label+'-null', [dict(text,type=None)], prefix=prior)
    for label, bad in {
        'null': [dict(text,type=None)], 'number': [dict(text=794)],
        'extra': [dict(text,name='unexpected')], 'wrong': [dict(text,type='refusal')],
        'empty-list': [], 'missing': [{}], 'bad-marker': [dict(text,prompt_cache_breakpoint=None)],
        'image': [dict(type='image_url',image_url='https://example.org/file')],
        'content-null': None,
    }.items():
        add('invalid-'+label,bad)
    return rows


def projected(name, sample):
    """Derive public rows for new writes, reusing actual voice pages for the prefix."""
    from hashlib import sha256
    cid = 'chatcmpl-text-parts'
    rows = []
    if name in ('short', 'long'):
        rows = json.loads(WIRE[name+'_messages.wire'])['data']
        assert len(rows) == len(sample['prefix'])
        assert rows[0]['original_content_parts'] == sample['prefix'][0]['content']
    restored = deepcopy(sample['body']['messages'])
    if name == 'long':
        del restored[0]['refusal']  # public page lifts the refusal fragment
    for message in restored[len(rows):]:
        row = dict(deepcopy(message), content_parts=None)
        row.setdefault('name', None)
        parts = row['content']
        if isinstance(parts,list):
            assert row['role'] == 'tool'
            row['content'] = ''.join(part['text'] for part in parts)
            row['content_parts'] = [dict(part,type='text') for part in parts]
            if any('type' not in part for part in parts):
                row['original_content_parts'] = parts
        rows.append(row)
    for index, row in enumerate(rows):
        row['id'] = 'chatmsg_' + sha256(f'{cid}:{index}'.encode()).hexdigest()

    def page(items, more):
        return dict(object='list', first_id=items[0]['id'], last_id=items[-1]['id'], has_more=more, data=items)

    pages = [page(rows[:-1],True),page(rows[-1:],False)]
    bad = deepcopy(pages)
    changed = bad[0]['data'] + bad[1]['data']
    for row in reversed(changed):
        if row['role']=='tool' and row['content_parts']:
            row['content_parts'][0]['text'] += '!'
            break
    else:
        bad[1]['data'][0]['id'] += '!'
    return dict(cid=cid, pages=pages, bad=bad, restored=restored)
