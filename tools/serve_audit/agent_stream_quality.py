"""Check free-text model outcomes and precisely attributed structured Agent follow-ups."""
import json
import re

from .agent_registry_business import GENERIC
from .producer_sdk_evidence import require
from .session_speech_business import agent_turn, digest, structured_body


def outcomes(records, publication, attempts):
    original = {r['sdk']: r for r in records}
    revision = publication['publication_revision']
    missing = {s for s, r in original.items() if not r['exact_release_answer']}
    require(set(attempts) == missing, 'structured Agent follow-up set differs from original free-text results')
    traces = {r['create_trace'] for r in records}
    sessions = {r['session'] for r in records}
    turns = {r['turn'] for r in records}
    rows = []
    for sdk, rec in sorted(attempts.items()):
        who = rec['actor']
        require(sdk == who['sdk'] and who['strict'] is True and who['named'] == (sdk not in GENERIC) and
                sdk.startswith('python-') and len(who['requests']) == 1, 'wrong Agent follow-up SDK accessor')
        row, = who['requests']
        req, raw = rec['packets']
        require(json.loads(req) == structured_body(publication) and
                (row['method'], row['path'], row['role'], row['query'], row['status'], row['media'], row['beta'],
                 row['lang'], row['version']) ==
                ('POST', '/v1/agents/sessions', 'owner', '', 201, 'text/event-stream', 'agents=v1',
                 'python', sdk.split('-', 1)[1]) and re.fullmatch('req-[0-9a-f]{32}', row['trace']),
                'structured Agent request, selector or schema differs')
        sid, tid, count, value = agent_turn(who, raw)
        require(row['trace'] not in traces and sid not in sessions and tid not in turns,
                'structured Agent attempt reused a request or turn')
        traces.add(row['trace'])
        sessions.add(sid)
        turns.add(tid)
        # An object with a duplicate revision key must not pass through a last-key-wins parser.
        obj = json.loads(value, object_pairs_hook=lambda pairs: pairs)
        require(isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], tuple) and
                obj[0][0] == 'publication_revision' and type(obj[0][1]) is int and obj[0][1] == revision,
                'structured Agent returned an incorrect revision')
        rows.append(dict(sdk=sdk, original=original[sdk]['create_trace'], trace=row['trace'],
                         response_sha256=digest(raw), session=sid, turn=tid, events=count, answer=value))
    return dict(free_text_exact=len(records)-len(missing), free_text_total=len(records),
                original_failures={s: original[s]['agent_answer'] for s in sorted(missing)},
                structured_followups=rows)
