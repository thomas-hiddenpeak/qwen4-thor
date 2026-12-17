"""Read projections from an existing TLS exchange. Mutate only private copies."""
import gzip
import json
from pathlib import Path
import sys

root=Path.cwd()
sys.path.insert(0,str(root))
from tools.serve_protocol.check_contract import Validator

def cases():
    wire = root/'docs/evidence/serve-response-media-sources-20261218/wire.json.gz'
    replies=json.loads(gzip.decompress(wire.read_bytes()))
    reply=lambda k: json.loads(replies[k+'.wire'])
    visible,hidden=reply('include'),reply('masked')
    image=visible['content'][0]
    file=reply('append-file')['data'][0]['content'][0]
    assert reply('append-image')['data'][0]==hidden
    yield 'original-hidden',hidden,True
    yield 'original-included',visible,True
    yield 'original-file',reply('append-file')['data'][0],True
    image_id=dict(type='input_image',detail='auto',file_id='file_A')
    file_id=dict(type='input_file',file_id='file_A')
    for variant, part, valid in [
            ('image-by-id',image_id,True),('image-id-null-url',dict(image_id,image_url=None),True),
            ('file-by-id',file_id,True),('empty-file',dict(type='input_file',file_data=''),True),
            ('no-source',dict(type='input_image',detail='auto'),False),
            ('null-id-only',dict(type='input_image',detail='auto',file_id=None),False),
            ('two-images',dict(image,file_id='file_B'),False),('bad-image-id',dict(image_id,file_id='bad/id'),False),
            ('image-credentials',dict(image,image_url='https://private@example.invalid/x'),False),
            ('image-base64',dict(image,image_url='data:image/png;base64,AB=='),False),
            ('no-file',dict(type='input_file'),False),('bad-file-id',dict(file_id,file_id='..'),False),
            ('two-files',dict(file,file_id='file_B'),False),('bad-file-data',dict(file,file_data='AB=='),False),
            ('bad-file-url',dict(type='input_file',file_url='file:///private'),False),
            ('bad-filename',dict(file,filename='图'*342),False)]:
        yield variant,dict(visible,content=[part]),valid
    for kind in ('function_call_output','custom_tool_call_output'):
        for label,value,valid in [('image',[image],True),('file',[file],True),
                                  ('opaque','[{"type":"input_file"}]',True),
                                  ('missing',[dict(type='input_file')],False),
                                  ('masked',hidden['content'],False),('double',[dict(image,file_id='extra')],False)]:
            yield kind+'-'+label,dict(type=kind,id='item_x',call_id='call_x',status='completed',output=value),valid


def decisions(defs):
    for route in ('conversation_item','conversation_items','input_items_list','agent_history_input_items_list'):
        validator=Validator({'$defs':defs,'$ref':'#/$defs/'+route})
        for label,row,expected in cases():
            if row['type']=='custom_tool_call_output' and route.startswith('conversation'):
                row.pop('status')
            page=dict(object='list',data=[row],first_id=row['id'],last_id=row['id'],has_more=False)
            body=row if route=='conversation_item' else page
            observed=validator.is_valid(body)
            yield dict(route=route,label=label,accepted=observed,expected=expected)


if __name__=='__main__':
    path=root/'docs/serve-application-v1.schema.json'
    rows=list(decisions(json.loads(path.read_bytes())['$defs']))
    print(len(rows),sum(r['expected'] for r in rows),sum(r['accepted'] for r in rows))
    print('false rejects',[(r['route'],r['label']) for r in rows if r['expected'] and not r['accepted']])
    print('false accepts',sum(not r['expected'] and r['accepted'] for r in rows))
    Path(sys.argv[1]).write_text(json.dumps(rows,indent=2)+'\n')
