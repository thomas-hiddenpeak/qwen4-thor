import json,sys
import importlib.util
from pathlib import Path
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w))
from scenarios import clients
sys.argv=[str(w/'python.py'),str(w/'client/tools/serve_responses/stream_client.py')]
spec=importlib.util.spec_from_file_location('actor',w/'python.py')
actor=importlib.util.module_from_spec(spec);spec.loader.exec_module(actor)
from contextlib import contextmanager
for k,row in clients(w/'dispatch.json.gz').items():
 if k not in ('function/async/recover','function/ok/recover','function/alias-conflict/recover','function/null-async/recover'):continue
 api,args,options,result=actor.prepare(row,False)
 with api,api.responses.create(**args) as stream:
    list(stream)
    r=api.responses.retrieve(row['id'])
    item=r.output[0]
    print(k,type(item).__name__,sorted(item.model_fields_set),repr(item.model_extra),{key:getattr(item,key,'missing') for key in ('async','async_')})
    print({key:value for key,value in vars(item).items() if 'async' in key})
