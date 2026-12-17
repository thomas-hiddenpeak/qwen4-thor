"""Small source, cache and stored projection cases. No external access."""
from hashlib import sha256

PNG = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAAKE'
       'APFkHeRLAAAAAElFTkSuQmCC')
URI = 'data:image/png;base64,' + PNG
URL = 'https://example.invalid/frame?q=@'
ID = 'chatcmpl_visual'
MID = 'chatmsg_' + sha256((ID+':0').encode()).hexdigest()
MARK = {'mode':'explicit', 'ttl':'12h'}


def examples():
    for name, kind, data in [
            ('text', 'text', dict(text='ok')),
            ('image', 'image_url', dict(image_url=URI)),
            ('video', 'video_frames', dict(video_frames=[PNG, {'url':URI}]))]:
        for typed in (False, True):
            for suffix, marker in [('none', {}), ('cache', {'prompt_cache_breakpoint':MARK}),
                                   ('null', {'prompt_cache_breakpoint':None}),
                                   ('ttl', {'prompt_cache_breakpoint':dict(mode='explicit',ttl='1h')})]:
                part = dict(data, **marker)
                if typed:
                    part['type'] = kind
                valid = suffix == 'none' or (suffix == 'cache' and (typed or name=='text'))
                yield name+('-typed-' if typed else '-inferred-')+suffix, part, valid
    long = 'https://example.invalid/'+'图'*2722+'xx'
    assert len(long.encode())==8192
    for name, source, valid in [
            ('web',URL,True), ('inline',URI,True), ('bare',PNG,True),
            ('long',long,True), ('too-long',long+'x',False),
            ('password','https://test:pw@example.invalid/pic',False),
            ('no-host','https:///pic',False), ('space',URL+' x',False),
            ('control',URL+'\x7f',False), ('backslash',URL+'\\x',False),
            ('empty','data:image/png;base64,',False), ('broken','a',False),
            ('unused-bits','AB==',False), ('bad-alphabet','__8=',False),
            ('wrong-media','data:text/plain;base64,'+PNG,False)]:
        for nested in (False,True):
            url = dict(url=source,detail='high') if nested else source
            yield 'source-'+name+('-obj' if nested else ''), dict(type='image_url',image_url=url),valid
    for name, source, valid in [
            ('inline',URI,True), ('bare',PNG,True), ('remote',URL,False),
            ('broken','a',False), ('unused-bits','AB==',False),
            ('webp','data:image/webp;base64,'+PNG,False)]:
        for pos in (0,1):
            frames = [URI,URI]
            frames[pos] = {'url':source,'detail':'auto'} if pos else source
            yield 'frame-'+name+str(pos),dict(type='video_frames',video_frames=frames),valid


def page(part):
    def image(value):
        obj = dict(url=value) if isinstance(value,str) else dict(value)
        if obj['url']==PNG:
            obj['url']=URI
        return dict(type='image_url',image_url=obj)
    if 'text' in part:
        visible = [dict(part,type='text')]
    else:
        visible = [image(frame) for frame in
                   (part['video_frames'] if 'video_frames' in part else [part['image_url']])]
        if 'prompt_cache_breakpoint' in part:
            visible[-1]['prompt_cache_breakpoint'] = part['prompt_cache_breakpoint']
    row = dict(role='user', id=MID, content=part.get('text'), content_parts=visible,
               original_content_parts=[part])
    return dict(object='list', data=[row], first_id=MID, last_id=MID, has_more=False)
