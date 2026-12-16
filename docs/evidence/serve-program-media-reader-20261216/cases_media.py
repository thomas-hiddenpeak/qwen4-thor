"""Perturb the result consistently, keeping the answer, output ID and parent unchanged."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
SOURCE = ROOT/'docs/evidence/serve-program-inline-files-20261216'
sys.path[:0] = [str(SOURCE),str(ROOT/'docs/evidence/serve-response-call-identity-20261214')]
import business


def cases():
    wire = json.loads(gzip.decompress((SOURCE/'http.json.gz').read_bytes()))
    resource = json.loads(wire['saved']['body'])
    frames = business.events(wire['answer']['body'])
    request = wire['answer']['request']
    prefix = 'q4t_program_content_v1\n'
    original = resource['output'][0]['result']
    assert original.startswith(prefix)
    note, video = json.loads(original[len(prefix):])
    images, times = video['video_frames'], video['video_timestamps']
    assert len(images)==len(times)==7
    one = dict(type='input_image',image_url=images[0],detail='original')
    valid = {
        'native':original, 'ordinary':'text precedes '+prefix+'{}',
        'quoted':prefix+json.dumps([dict(type='input_text',text=prefix+'[]')]),
        'image':prefix+json.dumps([note,one]), 'upper-time':prefix+json.dumps([
            dict(video,video_frames=images[:2],video_timestamps=[0,86400])])}
    variants = {
        'short-times':dict(video,video_timestamps=times[:-1]),
        'unordered':dict(video,video_timestamps=times[::-1]),
        'bool':dict(video,video_timestamps=[False]+times[1:]),
        'over':dict(video,video_timestamps=times[:-1]+[86401]),
        'no-time':{k:v for k,v in video.items() if k!='video_timestamps'},
        'one':dict(video,video_timestamps=[0],video_frames=images[:1]),
        'many':dict(video,video_timestamps=list(range(17)),video_frames=[images[0]]*17),
        'detail':dict(video,detail='original'), 'unknown':dict(video,file_id='other'),
        'truncated':dict(video,video_frames=images[:-1]+[images[-1][:-8]]),
        'opaque':dict(video,video_frames=images[:-1]+['data:image/png;base64,YQ==']),
        'uri':dict(video,video_frames=images[:-1]+['https://example.invalid/other']),
        'extra-padding':dict(video,video_frames=images[:-1]+[images[-1]+'=']),
        'unknown-type':dict(type='unknown'), 'raw':dict(type='input_file',file_id='other'),
        'image-uri':dict(one,image_url='https://example.invalid/img'),
        'image-mime':dict(one,image_url=images[0].replace('png','jpeg')),
        'text':dict(note,text=1)}
    invalid={k:prefix+json.dumps([part]) for k,part in variants.items()}
    invalid.update(shape=prefix+'{}', duplicate=prefix+r'[{"type":"input_text","text":"","\u0074ext":"x"}]',
                   capacity=prefix+json.dumps([dict(type='input_text',text='')]*257))
    rows={}
    for ok,values in [(True,valid),(False,invalid)]:
        for label,value in values.items():
            changed=deepcopy(frames)
            stored=deepcopy(resource)
            for target in (stored['output'][0],changed[-1]['response']['output'][0],
                           changed[2]['item'],changed[3]['item']):
                assert target['result']==original
                target['result']=value
            for mode in ('stored','full','resume','lookup'):
                raw=changed if mode=='full' else changed[-1:] if mode=='resume' else changed[:2] if mode=='lookup' else []
                start=17 if mode=='resume' else None
                body=(''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in raw)
                      if raw else json.dumps(stored))
                rows[mode+'-'+label]=dict(id=stored['id'], request=request, wire=body,
                    start=start, stream=bool(raw), valid=ok, status='completed', calls=[],
                    last=18 if raw else None, lookup=json.dumps(stored) if mode=='lookup' else None)
    return rows


if __name__=='__main__':
    import sdk
    config,file,run=sys.argv[1:]
    rows=cases()
    if run=='before':
        for r in rows.values():
            r['valid']=True
    data=sdk.run(json.loads(Path(config).read_bytes()), rows)
    with Path(file).open('x') as writer:
        json.dump(data,writer,separators=(',',':'))
    print({name:(sum(decisions.values()),len(decisions)-sum(decisions.values())) for name,decisions in data.items()})
