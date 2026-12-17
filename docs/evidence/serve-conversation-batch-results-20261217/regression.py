"""Check unchanged decisions using their original fixtures and native observations."""
from pathlib import Path
import json, sys, gzip

here=Path(__file__).resolve().parent
root=here.parents[2]
w=root/'build'/here.name
old=here.parent/'serve-inline-tool-pairing-20261217'
sys.path[:0]=[str(old),str(root)]
import compare
from replay import real,previous
from tools.serve_protocol.check_contract import load_validators

rows=compare.bodies()|dict(real())|dict(previous())
data=compare.validate(lambda: rows,explicit=True)
assert data==json.load(gzip.open(old/'observations.json.gz'))['decisions']
from edges import storage
checks=load_validators()
store={}
for key,body in storage():
    store[key]=[checks[k].is_valid(body) for k in ('conversation_create','conversation_items_create')]
    orig=json.load(gzip.open(here.parent/'serve-inline-discovery-20261217/observations.json.gz'))
    assert store[key]==[orig[g]['conversation/'+key]['accepted'] for g in ['edges-native']]+[
        orig['alternate']['append']['conversation/'+key]['accepted']]
with (w/'regression.json').open('x') as f:
    json.dump(dict(direct=data,archival=store),f)
print('pairing',len(data),'archival',len(store)*2)
