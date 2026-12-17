"""Reuse the authenticated hashes of the two existing Thor captures."""
from pathlib import Path
import runpy


def fixtures():
    root = next(p for p in Path(__file__).resolve().parents if (p/'docs/evidence').is_dir())
    proof = root/'docs/evidence'

    def load(name):
        return runpy.run_path(str(proof/('serve-'+name+'-20261218')/'cases.py'))['fixtures']()

    result = load('response-control-targets')
    writes = load('client-control-receipts')
    result['writes'] = writes['capabilities']
    for row in writes['rows']:
        result['rows'].append(dict(row, name=row['kind']))
    return result


def eval_fixtures():
    import json
    proof = next(p for p in Path(__file__).resolve().parents if (p/'docs/evidence').is_dir())/'docs/evidence'
    data = json.loads((proof/'serve-evals-20261125/issued-six-sdk-wire.json').read_bytes())
    replies = [r for r in data['python-3.55.1']['requests'] if r['method']=='POST'][:3]
    info = dict(header='Idempotency-Key', lookup_field='q4t_replay_only', lookup_value=True,
                match='same_client_key_target_and_body', replay='current_resource',
                missing_receipt='stored_write_outcome_unknown',
                post_paths=['/v1/evals', '/v1/evals/{eval_id}', '/v1/evals/{eval_id}/runs'])
    rows = [dict(name=name,target=r['path'],body={'name':'first'},key='test-recovery',reply=r['reply'])
            for r,name in zip(replies, ['eval_create','eval_update','eval_run'], strict=True)]
    return dict(rows=rows,writes=dict(evals=dict(write_receipts=info)),evals=True)
