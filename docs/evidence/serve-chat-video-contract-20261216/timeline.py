"""A valid PNG transport repeated as separate frames. No pixel decode or model."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
sys.path[:0] = [str(ROOT), str(ROOT/'docs/evidence/serve-assistant-history-relations-20261216')]
from relations import schemas

URL = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC'
       'AAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


def video(count=2, times=..., **settings):
    part = dict(video_frames=[URL if i%2 == 0 else dict(url=URL,detail='auto') for i in range(count)], **settings)
    if times is not ...:
        part['video_timestamps'] = times
    return part


def request(parts, earlier=()):
    msgs = [dict(role='user', content=[dict(type='text', text='计时'), *row]) for row in [*earlier, parts]]
    return dict(messages=msgs, store=True, enable_thinking=False, parse_response=False)


def cases():
    for name, count, times in (
        ('omitted', 2, ...), ('min-max', 2, [0,86400]), ('negative-zero', 2, [-0.0,0.1]),
        ('odd', 3, [1,1.25,2]), ('max-frames', 32, list(range(32))),
        ('short', 3, [0,1]), ('long', 2, [0,1,2]), ('repeat', 2, [1,1]),
        ('last-repeat', 32, list(range(31))+[30]), ('backwards', 3, [1,3,2]),
        ('first-negative', 2, [-1,1]), ('end-over', 2, [0,86400.01]),
        ('null', 2, None), ('boolean', 2, [False,1]), ('bad-element', 2, [1,'2']),
        ('too-few', 1, [0]), ('too-many', 33, list(range(33))), ('empty-time', 2, []),
        ('near-distinct', 2, [1,1.0000000000000002]),
        ('double-equal', 2, [1,'EXACT-DECIMAL']), ('reversed-zero', 2, [0,-0.0])):
        yield name, request([video(count, times)])
    image = dict(type='image_url', image_url=URL)
    yield 'two-videos', request([video(3, [2,3,4]), video(2,[0,1],type='video_frames')])
    yield 'later-repeat', request([image,video(2,[1,1])], [[video()]])
    yield 'eight-sources', request([video(10,list(range(10)))], [[image]*7])
    yield 'nine-sources', request([video(),image], [[image]*7])
    yield 'nine-videos', request([video()]*9)
    yield 'eight-across', request([image]*4, [[video()]*4])
    yield 'nine-across', request([image]*4, [[video()]*5])


def raw():
    return {k:json.dumps(v,ensure_ascii=False,separators=(',',':')).replace('"EXACT-DECIMAL"','1.00000000000000001')
            for k,v in cases()}


def page(req):
    """Project as chat_storage.cpp does, without attempting to persist invalid data."""
    data = []
    for i, msg in enumerate(req['messages']):
        parts = msg['content']
        visible = []
        for part in parts:
            if 'text' in part:
                visible.append(part)
            else:
                for frame in part['video_frames'] if 'video_frames' in part else [part['image_url']]:
                    visible.append(dict(type='image_url', image_url=frame if isinstance(frame, dict) else dict(url=frame)))
        row = dict(id='chatmsg_'+str(i), role='user', content='计时', content_parts=visible)
        if any('video_frames' in p or isinstance(p.get('image_url'),str) for p in parts):
            row['original_content_parts'] = parts
        data.append(row)
    return dict(object='list', data=data, first_id=data[0]['id'], last_id=data[-1]['id'], has_more=False)


def inputs():
    for name, schema, _ in schemas(ROOT/'docs'):
        if name in ('text','messages'):
            continue
        wrap = page if name in ('application','stored') else (
            (lambda x:dict(request=x)) if name == 'preflight' else (lambda x:x))
        yield name, schema, wrap
