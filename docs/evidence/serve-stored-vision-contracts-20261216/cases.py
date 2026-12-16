"""Generate native requests and matching public Chat pages from a real PNG."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

work = Path(__file__).resolve().parent
prior = Path('docs/evidence/serve-stored-chat-replay-20261216/clients.json.gz')
fixture = json.loads(gzip.decompress(prior.read_bytes()))['standard']['visual']['offline']
png = next(p['image_url'] for m in fixture for p in m['content'] if isinstance(p, dict) and 'image_url' in p)
assert png.startswith('iVBORw0KGgo')
uri = 'data:image/png;base64,' + png
cases = {}


def image(url):
    return dict(type='image_url', image_url=dict(url=url))


def video(url):
    return dict(type='video_frames', video_frames=[uri, url])


def project(value):
    obj = dict(url=value) if isinstance(value, str) else value
    return image(uri) if obj['url'] == png else dict(type='image_url', image_url=obj)


def add(key, *groups):
    pages = []
    messages = []
    for i, group in enumerate(groups):
        uid = 'chatmsg_' + sha256(f'media:{i}'.encode()).hexdigest()
        messages.append(dict(role='user', content=group))
        projected = []
        for part in group:
            if 'video_frames' in part:
                projected.extend(project(frame) for frame in part['video_frames'])
            elif 'image_url' in part:
                projected.append(project(part['image_url']))
            else:
                projected.append(part)
        row = dict(id=uid, role='user', content=None, content_parts=projected)
        if projected != group:
            row['original_content_parts'] = deepcopy(group)
        pages.append(dict(object='list', first_id=uid, last_id=uid, data=[row], has_more=i+1 < len(groups)))
    assert key not in cases
    cases[key] = dict(messages=messages, pages=pages)


still, clip = image(uri), video(png)
audio = dict(type='input_audio', input_audio=dict(data='AQ==', format='wav'))
file = dict(type='file', file=dict(file_id='f1'))
for name, item in [('still', still), ('clip', clip), ('implicit', {'image_url': png})]:
    add(name + '-8', [item] * 5, [item] * 3)
    add(name + '-9', [item] * 5, [item] * 4)
add('mixed-8', [still, clip] * 2, [still] * 3 + [clip])
add('mixed-9', [still, clip] * 2, [still] * 4 + [clip])
add('independent-8', [audio, still] * 4, [clip, audio] * 4 + [file])
add('one-page-9', [still] * 9)
add('many-frames', [still] * 7, [dict(video_frames=[uri] * 32)])
add('implicit-video-9', [still] * 8, [dict(video_frames=[uri, uri])])
add('untyped-raw', [dict(image_url=png)], [dict(video_frames=[png, dict(url=uri, detail='auto')])])
urls = [
    'https://example.invalid/a@b?c=d', 'http://[::1]:9000/#@', 'https://example.invalid?u=a@b',
    'https://', 'https:///empty', 'http://?query', 'https://#fragment',
    'https://name@example.invalid/a', 'http://user:pass@host/', 'https://example.invalid/a b',
    'https://example.invalid/back\\slash', 'http://host/a\t', 'https://host/\x7f',
    'https://a/' + '界' * 2727 + 'z', 'https://a/' + '界' * 2727 + 'zz',
    uri, png, 'data:image/png;base64,AB==', 'data:image/png;base64,AAB=',
    'data:image/png;base64,A==A', 'data:image/png;base64,AA=',
    'data:image/tiff;base64,' + png, 'data:image/png;charset=utf8;base64,' + png,
    'data:image/PNG;base64,' + png, 'file:///tmp/nothing', 'AAAA\n', '!!!!', 'AAB=',
    'data:image/webp;base64,AQ==', 'data:image/gif;base64,AQ==', 'data:image/jpeg;base64,AQ=='
]
for index, url in enumerate(urls):
    add('image-' + str(index), [image(url)])
    if index <= 28:
        add('frame-' + str(index), [video(url)])
wire = ''.join(json.dumps(dict(model='qwen3.8-flash-next', messages=c['messages']))+'\n' for c in cases.values())
output = subprocess.run([work/'probe'], input=wire, text=True, check=True, capture_output=True)
for case, decision in zip(cases.values(), output.stdout.splitlines(), strict=True):
    assert decision == 'accept' or decision.startswith('reject ')
    case['native'] = decision
(work/'cases.json').write_text(json.dumps(cases, ensure_ascii=False))
print(len(cases), [k for k, c in cases.items() if c['native'] == 'accept'])
