"""Compare the expanded fixtures with the published schema using the project test venv."""
from collections import Counter
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from cases import fixtures

defs=json.loads((here.parents[2]/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
validator=Draft202012Validator({'$ref':'#/$defs/conversation_item','$defs':defs})
results={}
for row in fixtures()['rows']:
    key=row['name']
    if key.partition('/')[0] not in ('archive','shape','sdk'):
        continue
    valid=validator.is_valid(row['reply']['data'][0])
    results[key]=valid
    assert valid is row['expected'], key
print(json.dumps(results))
print(Counter(results.values()),file=sys.stderr)
