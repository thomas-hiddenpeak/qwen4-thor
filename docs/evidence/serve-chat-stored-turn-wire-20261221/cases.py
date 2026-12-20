"""Retain real tool and answer resources. Controlled input pages are identified separately."""
from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REAL = HERE.parent/'serve-chat-mixed-history-20261212/http.json.gz'
OMIT = object()


def page(data, more):
    return json.dumps(dict(object='list', data=data, has_more=more,
                           first_id=data[0]['id'], last_id=data[-1]['id']))


def fixtures():
    rows = {}
    archive = json.loads(gzip.decompress(REAL.read_bytes()))
    first, last = archive[:2]
    cid = json.loads(first['body'])['id']

    def controlled(key, sent, stored, normalized, verdict, *, legacy=False):
        # Only the caller's saved input and the page are varied. A completed
        # tool response must stay private if these two records disagree.
        def history(item):
            result = [dict(role='user', content='before'), dict(role='assistant', content=None, **item)]
            if legacy:
                result.append(dict(role='function', name='lookup', content=None))
            return result+[dict(role='user', content='next')]

        wire = [dict(row, name=row.get('name'), content_parts=None,
                     id='chatmsg_'+sha256(f'{cid}:{n}'.encode()).hexdigest())
                for n,row in enumerate(history(stored))]
        for size in (2, 100):
            pages = [page(wire[i:i+size], i+size<len(wire)) for i in range(0,len(wire),size)]
            rows[f'{key}-{size}'] = dict(id=cid, tag='a'*32, size=size, finish='tool_calls',
                request=dict(first['request'], store=True, messages=history(sent)),
                wire=[first['body'], *pages], stored=history(normalized), verdict=verdict)

    def variants(label, base, field, choices, legacy=False):
        def fields(v):
            return dict(base) if v is OMIT else {**base, field:v}
        for i, left in enumerate(choices):
            for j, right in enumerate(choices):
                controlled(f'{label}-{i}-{j}', fields(left), fields(right), base,
                           'ok' if i==j else 'lost', legacy=legacy)

    variants('calls', {}, 'tool_calls', (OMIT, None))
    variants('legacy', dict(function_call=dict(name='lookup', arguments='{}')),
             'tool_calls', (OMIT, None, []), legacy=True)
    variants('alias', dict(reasoning='trace'), 'reasoning_content', (OMIT, None))
    variants('other-alias', dict(reasoning_content='trace'), 'reasoning', (OMIT, None))
    audio = dict(audio=dict(id='audio_r'))
    controlled('audio', audio, audio, audio, 'ok')
    controlled('audio-reply', dict(audio=dict(id='audio_r', expires_at=42, transcript='hi', data='AQ==')),
               audio, audio, 'full')
    controlled('audio-other', dict(audio=dict(id='audio_s')), audio, audio, 'changed')

    # Real history predates history headers. Model the conditional GETs with
    # one synthetic identity. The capture used limits of 2 then 10. Keep
    # the first page intact and split the four remaining records at 2.
    tail = json.loads(archive[4]['body'])['data']
    assert len(tail)==4
    original = dict(id=json.loads(last['body'])['id'], tag='a'*32, finish='stop', size=2,
                    request=last['request'],
                    wire=[last['body'], archive[3]['body'], page(tail[:2],True), page(tail[2:],False)],
                    stored=deepcopy(last['request']['messages']), verdict='ok')
    rows['real'] = original

    def edit(key, verdict='changed'):
        row = rows[key] = deepcopy(original)
        row['verdict'] = verdict
        return row['request']['messages']

    legal = edit('defaults', 'ok')
    legal[0]['name'] = legal[1]['refusal'] = None
    del legal[3]['content']
    edit('synthesized', 'ok')[1]['refusal'] = 'No writes.'
    edit('unseen-null', 'lost')[1]['tool_calls'] = None
    edit('result')[4]['content'] = '{"revision":763}'
    edit('args')[3]['tool_calls'][0]['function']['arguments'] = '{"other":true}'
    edit('refusal')[1]['content'][1]['refusal'] = 'Yes '
    order = edit('order')
    order[0], order[2] = order[2], order[0]
    edit('new-history', 'switch')
    rows['new-history']['switch'] = 2

    # One media source becomes two public images. Compare the original
    # frames, order and timing, even where public pictures look identical.
    frames = [b64encode((HERE.parents[2]/'tests/fixtures/file_images'/f).read_bytes()).decode()
              for f in ('original.png', 'original.jpg')]
    clip = dict(type='video_frames', video_frames=frames, video_timestamps=[0, 1])
    images = [dict(type='image_url', image_url=dict(url=f'data:image/{mime};base64,'+frame))
              for mime,frame in zip(('png','jpeg'),frames,strict=True)]
    for label in ('frames', 'timing', 'swap-frames', 'replace-source'):
        edit(label, 'ok' if label=='frames' else 'changed')
        row = rows[label]
        p = json.loads(row['wire'][1])
        p['data'][0].update(content=None, content_parts=images, original_content_parts=[clip])
        row['wire'][1] = json.dumps(p)
        row['stored'][0]['content'] = [clip]
        part = deepcopy(clip)
        row['request']['messages'][0]['content'] = [part]
        if label=='timing':
            part['video_timestamps'][1] = 2
        if label=='swap-frames':
            part['video_frames'].reverse()
        if label=='replace-source':
            part['video_frames'][0] = images[0]['image_url']['url']

    # These two captured completions share an ID but the questions and
    # answers differ. Simulate a server that ignores a stale GET condition.
    stage = HERE.parent/'serve-chat-history-guard-20261217'
    wire = json.loads(gzip.decompress((stage/'wire.json.gz').read_bytes()))
    records = {r['name']:r for r in json.loads(gzip.decompress((stage/'requests.json.gz').read_bytes()))}
    for key in ('a','b'):
        request = json.loads(wire[f'create-{key}.request'])
        stored = request.pop('messages')
        detail = wire[f'detail-{key}.wire']
        tag = records['detail-'+key]['history'][0]
        other = records['detail-'+('b' if key=='a' else 'a')]['history'][0]
        assert tag!=other
        assert json.loads(detail)['choices'][0]['message']['content']==('42' if key=='a' else '43')
        item = dict(id=json.loads(detail)['id'],tag=tag,size=1,finish='stop',request=request,
                    wire=[detail, wire[f'first-{key}.wire'], wire[f'last-{key}.wire']], stored=stored)
        rows['no-input-'+key] = dict(item,verdict='unbound')
        rows['pinned-'+key] = dict(item,verdict='ok',expected=tag)
        rows['stale-'+key] = dict(item,verdict='stale',expected=other)
    assert rows['no-input-a']['id']==rows['no-input-b']['id']
    pinned = rows['pinned-a']
    rows['pinned-wrong-input'] = dict(pinned, verdict='changed', request=dict(
        pinned['request'],messages=rows['pinned-b']['stored']))
    tool = deepcopy(rows['calls-0-0-2'])
    del tool['request']['messages']
    rows['no-input-tool'] = dict(tool, verdict='unbound')
    rows['pinned-tool'] = dict(tool, expected=tool['tag'])
    return rows
