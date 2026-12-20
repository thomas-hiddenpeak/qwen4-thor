"""Exercise each review's added controls on its observed PR source."""
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

import openai

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import compact_client as api

fixtures = runpy.run_path(str(Path(__file__).with_name('cases.py')))
out = {}
prefix = {'input': '/input-', 'web': '/web-'}.get(next(iter(sys.argv[2:]), ''), '/review-')
for row, content, status, headers in fixtures['cases']('python-'+openai.__version__):
    if prefix not in row['key']:
        continue
    wire = SimpleNamespace(content=content, status_code=status, headers=headers)
    try:
        api._compact_reply(SimpleNamespace(http_response=wire))
        accepted = True
    except ValueError:
        accepted = False
    out[row['key']] = dict(expected=row['valid'], actual=accepted)
print(json.dumps(out))
