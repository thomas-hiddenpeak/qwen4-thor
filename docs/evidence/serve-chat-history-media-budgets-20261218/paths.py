"""Inspect the error leaves inside the request union on a small copy of each schema."""
from pathlib import Path
from copy import deepcopy
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT),str(HERE.parent/'serve-assistant-history-relations-20261216')]
from relations import schemas
from tools.serve_protocol.check_contract import Validator
from tools.ci.selected_unit import schema_versions_match


def set_budget(obj):
    if isinstance(obj,list):
        for item in obj:
            set_budget(item)
    elif isinstance(obj,dict):
        for key,value in obj.items():
            if key=='x-q4t-file-sources':
                assert value['max_bytes']==50000000
                value['max_bytes']=8
            else:
                set_budget(value)


def leaves(error):
    if error.context:
        for child in error.context:
            yield from leaves(child)
    else:
        yield error


assert schema_versions_match()
result={}
for name,schema,_ in schemas(ROOT/'docs'):
    if name not in ('chat','preflight'):
        continue
    schema=deepcopy(schema)
    set_budget(schema)
    picture=dict(type='image_url',image_url=dict(url='data:image/png;base64,iVBORw0KGgo='))
    doc=dict(type='file',file=dict(file_data='JVBERi0='))
    for parts in ([picture,doc],[doc,picture]):
        msg=dict(messages=[dict(role='user',content=parts)])
        body=msg if name=='chat' else dict(request=msg)
        err,=Validator(schema).iter_errors(body)
        matched=[x for x in leaves(err) if x.message=='file input shared budget exceeded']
        result[name+'-'+parts[1]['type']]=[list(leaf.absolute_path) for leaf in matched]
print(json.dumps(result,indent=2))
