"""Exercise stopped, isolated conversation histories with production handlers."""
import sys
from pathlib import Path
import base64
import json
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'docs/evidence/serve-history-phases-20261219'))
from native import ROOT as API, session, success


def samples(version):
    # Keep result contracts attached to the original call in stored histories.
    schema = dict(type='object', properties=dict(rev=dict(type='integer')),
                  required=['rev'], additionalProperties=False)

    def fn(name, **extra):
        params = dict(type='object', additionalProperties=False, properties={}, required=[])
        return dict(type='function', name=name, strict=True, parameters=params, **extra)

    tools = [fn('version', output_schema=schema), fn('video')]
    prompt = dict(role='user', content='What are the revision and the first and last video colors?')
    calls = [dict(type='function_call', name=name, arguments='{}', call_id='c'+name)
             for name in ['version', 'video']]
    version_result = dict(type='function_call_output', call_id='cversion', output=json.dumps(dict(rev=version)))
    return tools, prompt, calls, version_result


def run(before, after, work):
    version = json.loads((ROOT / 'docs/evidence/serve-combined-delivery-20261217/issued.json')
                         .read_bytes())['publication']['publication_revision']
    tools, prompt, calls, a = samples(version)
    extra = dict(type='additional_tools', role='developer', tools=tools)
    prior = [extra, prompt, *calls]
    reason = dict(type='reasoning', summary=[dict(type='summary_text', text='checking')], id='rs_fixture')
    video = (ROOT/'tests/fixtures/file_video/transition.mp4').read_bytes()
    with session(before, work) as call:
        fid = success(call('upload', body=dict(name='clip.mp4', data=base64.b64encode(video).decode())))['id']
        clip = dict(type='input_file', file_id=fid)
        b = dict(type='function_call_output', call_id='cvideo', output=[clip])
        bad = dict(a, output='{"rev":"wrong"}')
        saved = success(call('POST', path=API, body=dict(items=prior)))['id']
        prefix = success(call('POST', path=API, body=dict(items=[prompt])))['id']
        path = API + '/' + saved + '/items'
        page = success(call('GET', path=path+'?order=asc'))['data']
        refs = [dict(type='item_reference', id=i['id']) for i in page]
    data = dict(page=page, refs=refs, records={})
    for engine in dict.fromkeys((before, after)):
        with session(engine, work) as call:
            rows = data['records'][engine.name] = {}

            def pair(label, incoming, **options):
                req = dict(model='cpu', input=incoming, **options)
                result = [call(op, body=req) for op in ('prepare','count')]
                rows[label] = dict(body=req, result=result)

            assert success(call('GET', path=path+'?order=asc'))['data'] == page
            for label, items in [('first', [b]), ('second', [a]), ('both', [b,a]),
                                 ('invalid', [b,bad]), ('badid', [a,dict(b,call_id='x')]),
                                 ('ambiguous', [dict(a,call_id=None), b]), ('forward', [a,b]),
                                 ('by_name', [dict(b,call_id=None,name='video'),a])]:
                pair(label+'-conv', items, conversation=saved)
                pair(label+'-ref', refs+items)
                pair(label+'-page', page+items)
                pair(label+'-explicit', [prompt,*calls,*items], tools=tools)
            pair('prefix', [*calls,a], conversation=prefix, tools=tools)
            pair('duplicate', [calls[0],calls[0],a,b], conversation=prefix, tools=tools)
            pair('async', [dict(calls[0], **{'async':True}),calls[1]], tools=tools)
            pair('pending', [dict(calls[0], **{'async':True}),calls[1],b], tools=tools)
            pair('steer', [*calls,prompt,a,dict(role='developer', content='continue')], tools=tools)
            pair('reason', [prompt,reason,*calls,a], tools=tools)
            pair('missing', [a,dict(b,output=[dict(type='input_file',file_id='file_unknown')])],
                 conversation=saved)
            assert success(call('GET', path=path+'?order=asc'))['data'] == page
            if engine == after:
                data['rejected'] = call('POST', path=path, body=dict(items=[b,bad]))
                assert success(call('GET', path=path+'?order=asc'))['data'] == page
                data['accepted'] = success(call('POST', path=path, body=dict(items=[b,a])))['data']
    with session(after, work) as call:
        data['reopen'] = success(call('GET', path=path+'?order=asc'))['data']
        pair('continued', 'again', conversation=saved)
    return data


if __name__ == '__main__':
    b = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(b/'before', b/sys.argv[1], tmp)))
