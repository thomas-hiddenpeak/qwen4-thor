"""Generate Chat requests and independently expected visible video pages."""
import base64
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.examples.chat_client import dump_json, load_json


def image(filename):
    return base64.b64encode((ROOT/'tests/fixtures/file_images'/filename).read_bytes()).decode()


PNG = image('original.png')
WEBP = image('webp/lossless.webp')
URI = 'data:image/webp;base64,' + WEBP
GIF = image('gif/opaque.gif')
JPEG = image('original.jpg')
CLIP = dict(type='video_frames', video_frames=[PNG, PNG])


def visible(frame):
    obj = dict(url=frame) if isinstance(frame, str) else deepcopy(frame)
    mime = {PNG: 'png', WEBP: 'webp', JPEG: 'jpeg', GIF: 'gif'}.get(obj['url'])
    if mime:
        obj['url'] = f"data:image/{mime};base64," + obj['url']
    return dict(type='image_url', image_url=obj)


def examples():
    result = {}

    def add(key, valid, **overrides):
        part = CLIP | overrides
        if key.startswith('implicit'):
            part.pop('type')
        if 'image_url' in part:
            part = dict(type='image_url', image_url=part['image_url'])
            parts = [visible(part['image_url'])]
        else:
            parts = [visible(f) for f in part['video_frames']]
        if 'prompt_cache_breakpoint' in part:
            parts[-1]['prompt_cache_breakpoint'] = part['prompt_cache_breakpoint']
        body = dict(model='qwen3.8-flash-next', store=True, messages=[dict(role='user', content=[part])])
        cid = 'chatcmpl_media_' + str(len(result))
        mid = 'chatmsg_' + sha256(f'{cid}:0'.encode()).hexdigest()
        row = dict(id=mid, role='user', content=None, content_parts=parts)
        if parts != [part]:
            row['original_content_parts'] = [part]
        page = dict(object='list', first_id=mid, last_id=mid, has_more=False, data=[row])
        assert key not in result
        result[key] = dict(id=cid, valid=valid, request=dump_json(body), page=dump_json(page))

    add('default', True)
    for value in (None, 'video_frames', 'image_url'):
        add('type-' + str(value), value == 'video_frames', type=value)
    for key, text, valid in (
            ('null', 'null', False), ('bounds', '[0,86400]', True),
            ('bool', '[true,1]', False), ('seconds', '[0,1]', True),
            ('duplicate', '[1,1]', False), ('next', '[1,1.000000000000001]', True),
            ('round-dup', '[1,1.00000000000000001]', False),
            ('above', '[0,86400.000000000001]', False),
            ('under-minus', '[-1e-600,1]', False), ('under-plus', '[1e-600,1]', False),
            ('subnormal', '[5e-324,1]', True), ('zero', '[0e-600,1]', True),
            ('short', '[1]', False)):
        add(key, valid, video_timestamps=load_json(text, exact_numbers=True))
    for value in (None, 'auto', 'high', 'low', 'original'):
        add('detail-' + str(value), value in ('auto', 'low', 'high'), detail=value)
    marker = dict(mode='explicit')
    for name, val in [('None', None), ('explicit', marker), ('30m', dict(marker, ttl='30m')),
                      ('ttl-null', dict(marker, ttl=None)), ('12h', dict(marker, ttl='12h'))]:
        add('marker-' + name, name not in ('None', 'ttl-null'), prompt_cache_breakpoint=val)
    for value in (None, 'auto', 'low', 'high', 'original'):
        add('frame-' + str(value), value == 'auto', video_frames=[PNG, dict(url=PNG, detail=value)])
    add('raw-webp', False, video_frames=[PNG, WEBP])
    add('uri-webp', False, video_frames=[PNG, URI])
    assert len(result) == 34

    for key, text, valid in (
            ('below', '[0,86399.999999999999]', True),
            ('long-above', '[0,86400.' + '0'*1024 + '1]', False),
            ('adjacent', '[1,1.0000000000000002]', True),
            ('near-under', '[2e-324,1]', False), ('near-subnormal', '[3e-324,1]', True),
            ('signed-zero', '[-0.0,1]', True), ('under-last', '[0,1e-600]', False),
            ('backwards', '[2,1]', False), ('outside', '[0,86401]', False)):
        add(key, valid, video_timestamps=load_json(text, exact_numbers=True))
    add('implicit', True)
    add('implicit-marker', False, prompt_cache_breakpoint=marker)
    add('raw-webp-object', False, video_frames=[dict(url=WEBP, detail='auto'), PNG])
    add('uri-webp-object', False, video_frames=[dict(url=URI), PNG])
    add('mixed', True, video_frames=[dict(url=PNG, detail='auto'), PNG], detail='high',
        video_timestamps=[0, 86400], prompt_cache_breakpoint=marker)
    for name, url in [('webp', WEBP), ('webp-uri', URI), ('png', PNG)]:
        add('still-' + name, True, image_url=dict(url=url, detail='original'))
    add('still-null', False, image_url=dict(url=PNG, detail=None))
    for fmt, raw in [('gif', GIF), ('jpeg', JPEG)]:
        add(fmt, True, video_frames=[raw, dict(url=raw, detail='auto')])
        add(fmt+'-uri', True, video_frames=[f'data:image/{fmt};base64,{raw}'] * 2)
    return result
