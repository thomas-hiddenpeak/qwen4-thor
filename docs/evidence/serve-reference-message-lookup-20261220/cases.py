"""Compare appends by ID with and without a trusted earlier public read."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'serve-message-append-history-20261220'
SCORES = '?include=message.output_text.logprobs'
IMAGE = '?include=message.input_image.image_url'
TARGET = '/v1/conversations/conv_snapshot/items'


def page(items):
    return dict(object='list', data=items, first_id=items[0]['id'], last_id=items[-1]['id'], has_more=False)


def fixtures():
    history = runpy.run_path(str(BASE/'cases.py'))['fixtures']()
    prior = {r['name']:r for r in history['rows']}
    data = json.loads(gzip.decompress((HERE/'native.json.gz').read_bytes()))
    assert len(data['rows']) == 78 and data['files'] == 210
    rows = []

    def add(label, original, reply, *, refs=None, path=TARGET, key='sample', accepted=False,
            visible=True, posts=1, tools=None):
        source = refs if refs is not None else [dict(id=item['id']) for item in reply['data']]
        rows.append(dict(name=label, local=original, body=dict(items=source), target=path, key=key,
                         reply=reply, valid=accepted, visible=visible, posts=posts, tools=tools))

    for raw in data['rows']:
        label, kind = raw['name'].split('/')
        assert raw['lookup'] == 200 and raw['changed'] == raw['missing'] == 409
        assert raw.get('fresh') == (None if label in ('valid','empty') else [400,'items[0]'])
        expected = deepcopy(raw['original'])
        assert raw['body']['items'] == [dict(id=expected['id'], **{
            'short':{}, 'null':{'type':None}, 'tagged':{'type':'item_reference'}}[kind])]
        if kind == 'null':
            assert '?' not in raw['target']
            for part in expected['content']:
                part['logprobs'] = []
        else:
            assert raw['target'].endswith(SCORES)
        assert page([expected]) == raw['reply']
        visible = label in ('valid','empty','utf16','utf8','url_zero','file_oversize','container_oversize')
        if kind == 'null' and label.startswith(('sample_', 'candidate_')):
            visible = True  # No token details in this projection.
        select = dict(refs=raw['body']['items'], path=raw['target'], key=raw['key'], visible=visible)
        add('native/'+raw['name'], [raw['original']], raw['reply'], accepted=True, **select)
        changed = deepcopy(raw['reply'])
        changed['data'][0]['content'][1]['text'] = 'same ID, different statement'
        add('changed/'+raw['name'], [raw['original']], changed, **select)

    output = data['rows'][0]['original']
    for key, value in [('phase','commentary'),('phase',None),('status','incomplete')]:
        add('substitute/'+key+'/'+str(value), [output], page([dict(output, **{key:value})]), path=TARGET+SCORES)
    for key in ('annotations','logprobs'):
        changed = deepcopy(output)
        changed['content'][1][key] = []
        add('substitute/'+key, [output], page([changed]), path=TARGET+SCORES)
    hidden, shown, file = [prior['prior/reference/'+name]['reply']['data'][0]
                           for name in ('original-hidden','original-included','original-file')]
    add('image/mask', [shown], page([hidden]), accepted=True)
    add('image/already-hidden', [hidden], page([hidden]), accepted=True)
    add('image/visible', [shown], page([shown]), path=TARGET+IMAGE, accepted=True)
    add('image/unavailable', [hidden], page([shown]), path=TARGET+IMAGE, posts=0)
    add('image/leak', [shown], page([shown]), visible=False)
    swapped = deepcopy(shown)
    next(p for p in swapped['content'] if p['type']=='input_image')['image_url']='https://example.invalid/other'
    add('image/different', [shown], page([swapped]), path=TARGET+IMAGE)
    add('file/same', [file], page([file]), accepted=True)
    add('file/change-role', [file], page([dict(file, role='developer')]))
    old = prior['legacy/exact']['reply']['data'][0]
    add('phase/legacy', [old], page([old]), accepted=True)
    add('phase/substitution', [old], page([dict(old, phase='final_answer')]))
    tool = dict(type='function_call_output', id='result_x', call_id='job', status='completed', output='v1')
    batch = [old, tool, output]
    refs = [dict(id=x['id']) for x in batch]
    mixed = dict(refs=refs, path=TARGET+SCORES, tools=[tool])
    add('mixed/ok', [old, output], page(batch), accepted=True, **mixed)
    add('mixed/partial', [old], page(batch), accepted=True, **mixed)
    add('mixed/text', [old], page([dict(old, content=[]),tool,output]), **mixed)
    add('mixed/tool', [old], page([old,dict(tool,output='v2'),output]), visible=False, **mixed)
    add('mixed/order', [old, output], page(batch[::-1]), visible=False, **mixed)
    for key, saved in [('empty',[]),('double',[old,old]),('stray',[output]),('other-type',[tool]),
                       ('truncated',[dict(old,content='no')]),('bad-tag',[dict(old,role='invalid')]),
                       ('phase',[dict(old,phase=False)]),('extra',[dict(old,private=True)])]:
        add('local/'+key, saved, page([old]), posts=0)
    for key, ref in [('extra', dict(id=old['id'], role='user')),('false', dict(id=old['id'], type=False)),
                     ('explicit',old)]:
        add('local/'+key+'-ref', [old], page([old]), refs=[ref], posts=0)
    assert len(rows) == len({r['name'] for r in rows})
    return dict(rows=rows, writes=history['writes'])
