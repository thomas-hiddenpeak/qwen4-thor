"""Import the indicated Python functions from this checkout without calling the service."""
import csv
import importlib
import inspect
import json
from pathlib import Path
import sys

import openai

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
version = 'python-'+openai.__version__
with (HERE/'guide.csv').open(newline='') as f:
    rows = [r for r in csv.DictReader(f) if r['sdk']==version and r['direct_first_send']]
assert len(rows)==20
readers = {}
for row in rows:
    values = row['direct_first_send'].split()
    assert len(values)==2
    for index, value in enumerate(values):
        path, name = value.split(':')
        module = importlib.import_module(path.removesuffix('.py').replace('/','.'))
        assert Path(module.__file__).resolve()==ROOT/path
        call = getattr(module,name)
        assert callable(call) and inspect.iscoroutinefunction(call)==bool(index)
        request = row['target']
        extra = {'beta':True} if '?' in request else {}
        args = [None, {}]
        if row['method']=='DELETE':
            args = [None, '/v1/responses/resp_demo?beta=true']
            extra = {'multi_agent': True}
        elif request.startswith('/v1/uploads/'):
            extra = {'upload_id':'upload_'+'1'*32}
            if request.endswith('/complete'):
                extra['completion'] = {'part_ids':[]}
        elif request.startswith('/v1/chatkit/'):
            args = [None, 'cksess_demo']
            extra = {'expires_at':10}
        elif request.endswith('/search'):
            args = [None, 'vs_demo', {'query':'project'}]
        elif request.endswith('/cancel'):
            args = [None, request]
        inspect.signature(call).bind(*args,**extra)
    readers[row['target']] = values
print(json.dumps({version:readers}))
