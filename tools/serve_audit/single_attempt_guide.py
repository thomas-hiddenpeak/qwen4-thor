"""Show safe next steps for single-attempt SDK calls. Offline, no network I/O."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.serve_audit import file_receipt_matrix as files
from tools.serve_audit import sdk_recovery_matrix as sdk
from tools.serve_audit.creation_recovery_matrix import bound_record, require

# Exact SDK routes only. A GET describes the resource now, never the writer.
CANCEL = {
    '/v1/batches/{batch_id}': 'cancelled',
    '/v1/evals/{eval_id}/runs/{run_id}': 'canceled',
    '/v1/threads/{thread_id}/runs/{run_id}': 'cancelled',
    '/v1/vector_stores/{vector_store_id}/file_batches/{batch_id}': 'cancelled',
}
DELETE = '/v1/responses/{response_id}?beta=true'
CHATKIT = '/v1/chatkit/sessions/{session_id}/cancel'
UPLOAD = '/v1/uploads/{upload_id}/'
STORE = '/v1/vector_stores/{vector_store_id}'
CANCEL_LOOKUP = 'serve-upload-cancel-lookup-20261219'
CHATKIT_LOOKUP = 'serve-chatkit-session-status-20261220'
CANCEL_READ = 'serve-cancellation-readback-20261220'
OTHER_READ = 'serve-read-after-loss-20261220'
COMPUTE = (
    '/v1/audio/speech', '/v1/audio/transcriptions', '/v1/audio/translations',
    '/v1/completions', '/v1/decisions', '/v1/embeddings', '/v1/moderations',
    '/v1/responses/compact', '/v1/responses/compact?beta=true',
    '/v1/responses/input_tokens', '/v1/responses/input_tokens?beta=true',
)
# No fallback policy for future routes, SDK variants or newly issued packages.
RULES = {
    **{('POST', p + '/cancel'): ('read_status', p, 'may_cancel_active_work') for p in CANCEL},
    ('DELETE', DELETE): ('read_visibility', DELETE, 'may_delete_visible_response'),
    ('POST', STORE + '/search'): ('read_activity', STORE, 'new_search_may_extend_retention'),
    ('POST', CHATKIT): ('unconfirmed', '', 'may_revoke_session'),
    ('POST', UPLOAD + 'complete'): ('unconfirmed', '', 'may_publish_file'),
    ('POST', UPLOAD + 'cancel'): ('unconfirmed', '', 'may_discard_parts'),
    **{('POST', p): ('no_result_receipt', '', 'new_execution') for p in COMPUTE},
}


def verify_packages(publication, readback):
    require(publication['publication_revision'] == readback['revision'] == 794,
            'Recheck lookup capabilities for the new deployment')
    for role in ('primary', 'fallback'):
        package = readback['pair'][role]
        require(package['manifest'] == publication[role] and
                package['parameters']['/v1/uploads'] == [],
                'Recheck Upload receipt support on ' + role)


def classify(rows, versions):
    index = {(r['method'], r['target'], r['sdk']): r for r in rows}
    require(len(index) == len(rows), 'Duplicate SDK route')
    expected = {(*op, version) for op in RULES for version in versions}
    actual = {k for k, r in index.items() if r['single_attempt_only'] == 'yes'}
    require(actual == expected, 'Unclassified or missing single-attempt route or version')
    for method, target, version in sorted(actual):
        row = index[method, target, version]
        require(row['publication_revision'] == '794' and row['scope'] == 'official'
                and row['sources'] == 'offline_variant' and int(row['observations']) > 0,
                'Changed scope of single-attempt evidence')
        action, get, risk = RULES[method, target]
        read = {}
        if get:
            read = index.get(('GET', get, version))
            require(read and read['declaration'] == 'exact_success'
                    and read['publication_revision'] == row['publication_revision']
                    and any(s.startswith('200=') and int(s[4:]) > 0
                            for s in read['historical_http_status_counts'].split()),
                    'Missing same-version GET evidence for ' + get)
        result = {k: row[k] for k in ('method', 'target', 'sdk', 'sdk_access', 'observed_access',
                                       'publication_revision', 'single_attempt_only', 'observations',
                                       'sources', 'outcomes', 'evidence')}
        yield dict(result, next_step=action, original_result_receipt='no', get_target=get, get_access=read.get('sdk_access', ''),
                   get_history=read.get('historical_http_status_counts', ''),
                   cancelled_status=CANCEL.get(get, ''), resend_risk=risk, automatic_retry='no',
                   newer_completed_upload_evidence=files.STAGE if target == UPLOAD + 'complete' else '',
                   newer_cancelled_upload_evidence=CANCEL_LOOKUP if target == UPLOAD + 'cancel' else '',
                   newer_chatkit_status_evidence=CHATKIT_LOOKUP if target == CHATKIT else '')


def read_pairs(stage):
    path = sdk.EVIDENCE/stage/'checks.csv'
    record = json.loads((path.parent/'change-validation.json').read_bytes())
    body = path.read_bytes()
    require(sha256(body).hexdigest() == record['artifacts'][f'docs/evidence/{stage}/checks.csv'],
            'Changed readback evidence for ' + stage)
    return list(csv.DictReader(io.StringIO(body.decode())))


def with_reads(rows, tables):
    # These are observations of the current resource, never proof of the
    # original operation. Keep the historical single-send columns intact.
    expected = {(r['method'], r['target'], r['sdk']): r for r in rows if r['get_target']}
    seen = set()
    for row in rows:
        row.update(offline_read_pairs=0, read_pair_evidence='', prior_dispatch_caveat='')
    for stage, entries in tables.items():
        for item in entries:
            key = item['original_method'], item['original_target'], item['sdk']
            row = expected.get(key)
            require(row and key not in seen and item['get_target'] == row['get_target']
                    and item['observed_access'] == row['observed_access']
                    and stage == (CANCEL_READ if row['next_step'] == 'read_status' else OTHER_READ)
                    and int(item['pairs']) > 0, 'Inconsistent original or readback route')
            seen.add(key)
            row.update(offline_read_pairs=int(item['pairs']), read_pair_evidence=stage)
            if row['next_step'] == 'read_activity' and row['sdk'].startswith('node-'):
                row['prior_dispatch_caveat'] = 'legacy_page_redirect_counted_at_fetch_only'
    require(seen == expected.keys(), 'Missing paired readback evidence')
    return rows


def build():
    catalogue = sdk.build()
    require((sdk.EVIDENCE / sdk.recovery.CURRENT_TABLE / 'sdk.csv').read_bytes() == catalogue.encode(),
            'Stale SDK recovery index')
    inputs = sdk.inputs()
    verify_packages(inputs['reference']['publication'],
                    bound_record(sdk.EVIDENCE, files.STAGE, 'readback.json'))
    rows = list(classify(list(csv.DictReader(io.StringIO(catalogue))), inputs['versions']))
    return with_reads(rows, {stage: read_pairs(stage) for stage in (CANCEL_READ, OTHER_READ)})


def select(rows, *, method=None, path=None, sdk=None):
    if path and path.startswith('/') and not path.startswith('/v1/'):
        path = '/v1' + path
    matches = [r for r in rows if all(value is None or r[field] == value
               for field, value in [('method', method), ('target', path), ('sdk', sdk)])]
    require(matches, 'No exact single-attempt match. Check the version, method and selector.')
    return matches


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--method', type=str.upper)
    cli.add_argument('--path', help='Exact SDK template with or without /v1. Keep ?beta=true.')
    cli.add_argument('--sdk')
    args = cli.parse_args()
    try:
        view = select(build(), **vars(args))
    except ValueError as exc:
        cli.error(str(exc))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(view[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(view)
