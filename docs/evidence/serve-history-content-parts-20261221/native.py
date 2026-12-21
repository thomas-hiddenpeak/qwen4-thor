"""Native in-process readback using a temporary object store and a fixed reply."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def parts():
    text = dict(type='input_text', text='hello')
    output = dict(type='output_text', text='ok', annotations=[], logprobs=[])
    return dict(
        input=[text],
        empty=[dict(text,text='')],
        no_text=[dict(type='input_text')],
        null=[dict(text,text=None)],
        number=[dict(text,text=7)],
        extra=[dict(text,extra=True)],
        cache=[dict(text,prompt_cache_breakpoint=dict(mode='explicit',ttl='12h'))],
        cache_null=[dict(text,prompt_cache_breakpoint=None)],
        cache_bad=[dict(text,prompt_cache_breakpoint=dict(mode='unknown'))],
        output=[output],
        no_scores=[dict(type='output_text', text='ok', annotations=[])],
        no_annotations=[dict(type='output_text', text='ok')],
        refusal=[dict(type='refusal',refusal='decline')],
        no_refusal=[dict(type='refusal')],
        mixed=[text,output],
        unknown=[text,dict(type='future_part')],
        summary=[dict(type='summary_text', text='ok')],
        plain=[dict(type='text', text='ok')],
        reasoning=[dict(type='reasoning_text',text='ok')],
        blank=[])


def inputs(kind, content):
    if kind in ('user','assistant'):
        msg = dict(type='message', role=kind, content=content)
        if kind == 'assistant' and any(p['type'] in ('output_text','refusal') for p in content):
            msg.update(id='out_message',status='completed')
        return [msg]
    call = dict(type=kind+'_call', name='lookup', call_id='c')
    call.update(dict(arguments='{}') if kind == 'function' else dict(input='q'))
    return [call, dict(type=kind+'_call_output', call_id='c', output=content)]


def exercise(send):
    for kind in ('user','assistant','function','custom_tool'):
        for name,content in parts().items():
            items = inputs(kind,content)
            label = kind+'/'+name
            if 'id' in items[0]:
                items[0]['id'] += '_'+name
            target = '/v1/conversations'
            saved = send('create/'+label, dict(op='POST',path=target,body=dict(items=items)))
            if saved['status'] == 200:
                path = target+'/'+saved['value']['id']+'/items?order=asc'
                assert send('conversation/'+label,dict(op='GET',path=path))['status'] == 200
            else:
                assert saved['status'] == 400, (label,saved)
            # Use a distinct message identity, independent of any prior append.
            other = inputs(kind,content)
            if 'id' in other[0]:
                other[0]['id'] += '_input_'+name
            result = send('inputs/'+label, dict(op='page',body=dict(model='cpu',input=other)))
            assert result['status'] in (200,400), (label,result)


if __name__ == '__main__':
    binary, work, output, link = map(Path,sys.argv[1:])
    assert sha256(binary.read_bytes()).hexdigest() == json.loads(link.read_bytes())['binary']
    records = {}
    with tempfile.TemporaryDirectory(dir=work) as folder, subprocess.Popen(
            [binary,Path(folder)/'store'],text=True,stdin=-1,stdout=-1) as child:
        def send(name, task):
            print(json.dumps(task), file=child.stdin, flush=True)
            reply = json.loads(child.stdout.readline())
            records[name] = dict(task=task, reply=reply)
            return reply
        exercise(send)
        child.stdin.close()
        assert child.wait(timeout=15) == 0
    with output.open('x') as stream:
        json.dump(records,stream,separators=(',',':'))
        stream.write('\n')
