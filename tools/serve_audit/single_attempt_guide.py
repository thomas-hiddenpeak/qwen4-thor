"""Show safe next steps for single-attempt SDK calls. Offline, no network I/O."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
from typing import NamedTuple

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
DELETE = sdk.recovery.beta_delete.TARGET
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


def classify(rows, versions, *, table=sdk.recovery.CURRENT_TABLE):
    index = {(r['method'], r['target'], r['sdk']): r for r in rows}
    require(len(index) == len(rows), 'Duplicate SDK route')
    expected = {(*op, version) for op in RULES for version in versions}
    actual = {k for k, r in index.items() if r['single_attempt_only'] == 'yes'}
    # A demonstrated rejection of retries is still not a deletion receipt.
    guarded = {k for k, r in index.items() if sdk.recovery.beta_delete.TABLE in r['evidence'].split()}
    guards = set() if table == sdk.recovery.ITEM_READS else {('DELETE', DELETE, v) for v in versions}
    require(guarded == guards and actual == expected - guards,
            'Unclassified or missing single-attempt route or version')
    for method, target, version in sorted(expected):
        row = index[method, target, version]
        upload = target in (UPLOAD + 'complete', UPLOAD + 'cancel')
        sources = 'native_tls_fixture offline_variant' if upload else 'offline_variant'
        if (method, target, version) in guarded:
            sources = 'offline_variant thor_tls'
            require(row['outcomes'] == '409/stored_write_outcome_unknown disconnect'
                    and not row['single_attempt_only'], 'Changed beta deletion guard')
        require(row['publication_revision'] == '794' and row['scope'] == 'official'
                and row['sources'] == sources and int(row['observations']) > 0
                and (sdk.recovery.UPLOAD_SESSION in row['evidence'].split()) == upload,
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


class DirectResult(NamedTuple):
    stage: str
    module: str
    reader: str
    accepted: str
    rejected: str
    lost: str
    success: str | int = 'accepted'
    example_path: str = ''
    beta_header: str | None = None
    method: str = 'POST'


# Pin one good, one damaged and one lost reply in each recorded SDK mode.
# Never use the count of all samples: some deliberately use old clients.
AUDIO = 'serve-audio-results-20261221'
BATCH = 'serve-batch-results-wire-20261221'
WINDOW = 'serve-input-count-wire-20261220'
COMPUTE_SELECTORS = 'serve-compute-selectors-20261221'
WRITE = 'serve_responses/write_client'
GRANTS = 'serve-unconfirmed-direct-20261221'
UPLOAD_EXAMPLE = '/v1/uploads/upload_'+'1'*32+'/'
CANCEL_EXAMPLES = {
    '/v1/batches/{batch_id}': ('batch', '/v1/batches/batch_demo', None),
    '/v1/evals/{eval_id}/runs/{run_id}': ('evals', '/v1/evals/eval_demo/runs/evalrun_demo', None),
    '/v1/threads/{thread_id}/runs/{run_id}': ('thread', '/v1/threads/thread_demo/runs/run_demo', 'assistants=v2'),
    '/v1/vector_stores/{vector_store_id}/file_batches/{batch_id}': (
        'vector', '/v1/vector_stores/vs_demo/file_batches/vsfb_demo', 'assistants=v2'),
}
DIRECT = {
    STORE+'/search': DirectResult('serve-vector-search-direct-20261221', 'serve_responses/vector_search',
        'search_vector_store_once', 'anchor', 'anchor-query', 'anchor-lost', 'page', '/v1/vector_stores/vs_demo/search'),
    UPLOAD+'complete': DirectResult(GRANTS, WRITE, 'complete_upload_once',
        'complete/anchor', 'complete/anchor-id', 'complete/anchor-lost', 'completed', UPLOAD_EXAMPLE+'complete'),
    UPLOAD+'cancel': DirectResult(GRANTS, WRITE, 'cancel_upload_once',
        'cancel/anchor', 'cancel/anchor-id', 'cancel/anchor-lost', 'cancelled', UPLOAD_EXAMPLE+'cancel'),
    CHATKIT: DirectResult(GRANTS, WRITE, 'cancel_chatkit_session_once',
        'chatkit/anchor', 'chatkit/anchor-id', 'chatkit/anchor-lost', 'cancelled',
        '/v1/chatkit/sessions/cksess_demo/cancel', 'chatkit_beta=v1'),
    DELETE: DirectResult('serve-delete-direct-20261221', WRITE, 'delete_response_once',
        'beta/anchor', 'beta/anchor-id', 'beta/anchor-lost', 'deleted', '/v1/responses/resp_demo',
        method='DELETE'),
    '/v1/audio/speech': DirectResult(AUDIO, 'serve_audio/client', 'create_speech',
        'speech/wire', 'speech/partial', 'speech/0'),
    '/v1/audio/transcriptions': DirectResult(AUDIO, 'serve_audio/client', 'create_transcription',
        'transcriptions/json', 'transcriptions/cut', 'transcriptions/0'),
    '/v1/audio/translations': DirectResult(AUDIO, 'serve_audio/client', 'create_translation',
        'translations/text', 'translations/srt-cut', 'translations/0'),
    '/v1/completions': DirectResult('serve-completions-result-20261221',
        'serve_completions/client', 'create_completion', 'batch-json', 'short', 'status-0'),
    '/v1/decisions': DirectResult('serve-decision-results-20261221', WRITE, 'create_decision',
        'project', 'tie-later-original', 'disconnect'),
    '/v1/embeddings': DirectResult(BATCH, WRITE, 'create_embeddings', 'embeddings/default/original',
        'embeddings/default/short-batch', 'embeddings/default/disconnect'),
    '/v1/moderations': DirectResult(BATCH, WRITE, 'create_moderation', 'moderations/text/original',
        'moderations/text/short-batch', 'moderations/text/disconnect'),
}
for job, (label, example, header) in CANCEL_EXAMPLES.items():
    DIRECT[job+'/cancel'] = DirectResult(
        'serve-cancel-direct-20261221', WRITE, 'cancel_job_once', label+'/anchor', label+'/anchor-id',
        label+'/disconnect', 'cancelled', example+'/cancel', header)
for selection, suffix in (('standard', ''), ('beta', '?beta=true')):
    for action, module, reader, success in (
            ('input_tokens', WRITE, 'count_response_input_tokens', 68),
            ('compact', 'serve_responses/compact_client', 'compact_window', 'window')):
        prefix = f'{selection}/{action}/'
        DIRECT['/v1/responses/' + action + suffix] = DirectResult(
            WINDOW, module, reader, prefix+'original', prefix+'partial', prefix+'disconnect', success)


def direct_first_send(spec, language):
    if language == 'python':
        function = f'tools/{spec.module}.py:{spec.reader}'
        return f'{function} {function}_async'
    if spec.reader == 'compact_window' and spec.stage == WINDOW:
        # The reader must receive the pending APIPromise, not a parsed value.
        return ('tools/serve_responses/write_client.mjs:singleWriteClient '
                'tools/serve_responses/stream_client.mjs:readCompactWindow')
    first, *rest = spec.reader.split('_')
    method = first + ''.join('ChatKit' if word == 'chatkit' else word.capitalize() for word in rest)
    return f'tools/{spec.module}.mjs:{method}'


def direct_checks(row, spec, capture):
    language, version = row['sdk'].split('-')
    entries = ('sync', 'async_') if language == 'python' else ('node',)
    require(capture.get('version') == version and set(capture) == {'version', *entries},
            'Direct result SDK or modes changed')
    path, _, selector = row['target'].partition('?')
    require(selector in ('', 'beta=true'), 'Unexpected SDK selector')
    query = [['beta', 'true']] if selector else []
    trace = [[spec.method, '/gateway'+(spec.example_path or path), query, '0', spec.beta_header]]
    cases = ((spec.accepted, spec.success), (spec.rejected, 'reject'), (spec.lost, 'lost'))
    checked = 0
    for entry in entries:
        for auth in (('key',) if version == '2.8.1' else ('key', 'workload')):
            for name, expected in cases:
                item = capture[entry].get(auth+'/'+name)
                require(item == dict(trace=trace, outcome=expected)
                        and type(item['outcome']) is type(expected),
                        f'Direct result mismatch for {row["sdk"]} {entry} {row["target"]} {auth}/{name}')
                checked += 1
    return checked


def with_direct_results(rows, records, *, selectors=False):
    require({(spec.method, path) for path, spec in DIRECT.items()} == RULES.keys(), 'Missing direct result rule')
    for row in rows:
        spec = DIRECT.get(row['target'])
        rule = RULES.get((row['method'], row['target']))
        require(spec and rule and (row['next_step'], row['get_target'], row['resend_risk']) == rule
                and row['original_result_receipt'] == row['automatic_retry'] == 'no',
                'Direct checks cannot authorize retries or confirm a lost result')
        if selectors and spec.stage == WINDOW:
            spec = spec._replace(stage=COMPUTE_SELECTORS)
        capture = records.get(spec.stage, {}).get(row['sdk'], {})
        language = row['sdk'].split('-')[0]
        pending = language == 'node' and spec.reader == 'compact_window' and spec.stage == WINDOW
        checked = direct_checks(row, spec, capture)
        if spec.stage == COMPUTE_SELECTORS:
            selected = spec._replace(accepted='agent/' + spec.accepted, rejected='agent/' + spec.rejected,
                                     lost='agent/' + spec.lost, beta_header='responses_multi_agent=v1')
            checked += direct_checks(row, selected, capture)
        row.update(direct_first_send=direct_first_send(spec, language),
                   direct_phase='protect_first_send_then_read_pending' if pending else 'send_and_check_once',
                   direct_source=spec.stage, direct_delivery='source_checkout',
                   direct_checks=checked)
    return rows


def build(*, table=sdk.recovery.ITEM_READS, selectors=False):
    """Prior upload and beta deletion publications predate the explicit selectors."""
    catalogue = sdk.build(table=table)
    require((sdk.EVIDENCE / table / 'sdk.csv').read_bytes() == catalogue.encode(),
            'Stale SDK recovery index')
    inputs = sdk.inputs()
    verify_packages(inputs['reference']['publication'],
                    bound_record(sdk.EVIDENCE, files.STAGE, 'readback.json'))
    rows = list(classify(list(csv.DictReader(io.StringIO(catalogue))), inputs['versions'], table=table))
    rows = with_reads(rows, {stage: read_pairs(stage) for stage in (CANCEL_READ, OTHER_READ)})
    stages = {spec.stage for spec in DIRECT.values()}
    if selectors:
        stages.remove(WINDOW)
        stages.add(COMPUTE_SELECTORS)
    records = {stage: bound_record(sdk.EVIDENCE, stage, 'observed.json.gz') for stage in sorted(stages)}
    return with_direct_results(rows, records, selectors=selectors)


def current():
    return build(table=sdk.recovery.CURRENT_TABLE, selectors=True)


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
        view = select(current(), **vars(args))
    except ValueError as exc:
        cli.error(str(exc))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(view[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(view)
