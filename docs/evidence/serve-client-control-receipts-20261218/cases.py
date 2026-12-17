"""Pinned recorded inputs and synthetic control receipts for in-memory transport tests."""
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit.stored_write_matrix import CREATION, ORIGINAL, bound_record


def fixtures():
    src = bound_record(here.parent, ORIGINAL, 'observation.json.gz')['after']['business']
    caps = json.loads(bound_record(here.parent, CREATION, 'wire.json.gz')['capabilities.wire'])
    rows = []
    for kind in ('chat', 'create', 'conversation', 'append'):
        row = next(r for r in src['requests'] if r['name'].endswith('-'+kind+'-lookup'))
        request = json.loads(row['body'])
        assert request.pop('q4t_replay_only') is True and row['status'] == 200 and '?' not in row['path']
        reply = json.loads(src['wire'][row['name']])
        rows.append(dict(kind=kind, target=row['path'], body=request, reply=reply, key=row['stored']))
    return dict(capabilities=caps, rows=rows)
