"""One known item, recorded public envelopes and field-level controls."""
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'serve-history-function-contract-20261221'
VIEWS = HERE.parent/'serve-history-selectors-20261221'
PUBLIC = HERE.parent/'serve-conversation-public-shapes-20261218'


def cases():
    rows = []
    records = json.loads((PREVIOUS/'references.json').read_bytes())
    saved = records['null-item']
    original = saved['reply']['value']
    conv = saved['task']['path'].split('/')[3]

    def add(name, reply=original, *, code=200, error=None, raw=None, include=(),
            ok=True, identity=None, target=conv):
        if error:
            reply = dict(error=dict(type='invalid_request_error', message='fixture', code=error))
        rows.append(dict(name=name, id=target, item=reply.get('id',original['id']) if identity is None else identity,
                         include=list(include), code=code, raw=json.dumps(reply) if raw is None else raw,
                         ok=ok, error=error))

    add('captured')
    add('lost', code=0)
    for status, error in [(307,'redirect'), (400,'invalid_request'), (401,'unauthorized'),
                          (403,'forbidden'), (404,'object_not_found'), (429,'rate_limit_exceeded'),
                          (503,'conversation_read_memory_exhausted')]:
        add(str(status), code=status, error=error)
    add('explicit')
    add('wrong-id', dict(original, id='other'), identity=original['id'], ok=False)
    add('duplicate-id', raw='{"id":"other",'+json.dumps(original)[1:], ok=False)
    add('partial', code=206, ok=False)
    add('truncated', raw=json.dumps(original)[:-2], ok=False)
    add('projection', dict(id=original['id'],type='reasoning',summary=[],encrypted_content='hidden'), ok=False)
    add('empty', {}, ok=False)
    add('unrecognized', dict(original, type='constructor'), ok=False)
    add('strict', records['strict-item']['reply']['value'], target=records['strict-first']['reply']['value']['id'])
    boundary = len(rows)

    defs = json.loads((HERE.parents[1]/'serve-application-v1.schema.json').read_bytes())['$defs']
    def resolve(ref):
        return defs[ref['$ref'].split('/')[-1]]
    required = {}
    for ref in defs['stored_conversation_item']['anyOf']:
        member = resolve(ref)
        name = resolve(member['properties']['type'])['const']
        required[name] = member['required']
    samples = runpy.run_path(str(PUBLIC/'cases.py'))['native']()
    covered = set()
    for i in range(29):
        sample = samples['conversation_item_'+str(i)+'_valid']
        row = sample['reply']['data'][0]
        kind = row['type']
        covered.add(kind)
        cid = sample['target'].split('/')[3]
        add('stored-'+kind, row, target=cid)
        if kind == 'local_shell_call_output':
            add('empty-result', dict(row, output='', call_id='c'), target=cid)
            add('empty-call-id', dict(row, call_id=''), target=cid, ok=False)
        if kind == 'mcp_approval_response':
            add('mismatched-approval', dict(row, request_id='other'), target=cid, ok=False)
        if kind == 'message':
            # Non-assistant phases occur in retained, pre-upgrade messages.
            add('legacy-phase', dict(row, phase='commentary'), target=cid)
            add('invalid-phase', dict(row, phase='invalid'), target=cid, ok=False)
        add('extra-'+kind, dict(row, q4t_unknown=True), target=cid, ok=False)
        for key in required[kind]:
            bad = row.copy()
            del bad[key]
            add('missing-'+kind+'-'+key, bad, identity=row['id'], target=cid, ok=False)
            if key in ('type', 'id') or (kind, key) == ('tool_search_call', 'arguments'):
                continue
            # Tool discovery arguments are arbitrary JSON. All other
            # required fields have a type or enum, even if nullable.
            wrong = 0 if key == 'approve' else False
            add('invalid-'+kind+'-'+key, dict(row, **{key:wrong}), target=cid, ok=False)
    assert covered == set(required) and len(covered) == 29
    views = json.load(gzip.open(VIEWS/'native.json.gz'))['conversation']
    rules = runpy.run_path(str(VIEWS/'cases.py'))
    selected = rules['OPTIONS']
    # Distinguish the two independent selectors reaching the web search entry.
    for bit,index in enumerate((0,1,1,2,3,4,5,6)):
        shown = views[1 << bit]['data'][index]
        hidden = views[0]['data'][index]
        assert shown != hidden
        name = selected[bit]
        add('shown-'+name, shown, include=[name])
        add('hidden-'+name, hidden)
        add('unrequested-'+name, shown, include=[selected[(bit+1)%8]], ok=False)
    add('all-options', views[-1]['data'][1], include=selected)
    add('null-status', dict(original, status=None), ok=False)
    add('unknown-status', dict(original, status='other'), ok=False)
    data = json.loads((HERE.parent/'serve-history-media-pages-20261221/native.json').read_bytes())
    for name in ('explicit-detail','conflict','empty','cache-false'):
        add('bad-'+name, dict(original, output=data[name]['task']['body'][0]['output']), ok=False)
    assert len({r['name'] for r in rows}) == len(rows)
    return rows, boundary
