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
assert len(rows)==11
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
        inspect.signature(call).bind(None,{},**({'beta':True} if '?' in row['target'] else {}))
    readers[row['target']] = values
print(json.dumps({version:readers}))
