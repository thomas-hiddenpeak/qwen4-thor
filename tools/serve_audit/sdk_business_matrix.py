"""Join observed HTTP results with method access, typed stream and recovery evidence."""
import csv
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re

from tools.serve_audit import citation_evidence, sdk_error_evidence
from tools.serve_audit.sdk_business_evidence import Catalog
from tools.serve_audit.model_inference_evidence import model_inference_campaigns
from tools.serve_audit.stream_sdk_evidence import stream_campaigns
from tools.serve_audit import assistant_stream_evidence, issued_typed_streams
from tools.serve_audit import session_speech_evidence, stored_audio_recovery
from tools.serve_audit import eval_client_evidence, media_message_recovery


LATEST_CAMPAIGN = eval_client_evidence.DIRECTORY

def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def indexed_rows(data, columns):
    rows = csv.DictReader(io.StringIO(data))
    require(rows.fieldnames == columns, 'unexpected method matrix columns')
    result = {}
    for row in rows:
        key = (row['method'], row['path'])
        require(key not in result and None not in row, 'duplicate or malformed matrix row')
        result[key] = row
    return result


def post_recovery_groups(sources):
    groups = set()
    for name, source in sources.items():
        phase = source.get('phase')
        if phase not in ('restore', 'after_recovery') and not name.endswith('-restore'):
            continue
        generation = source.get('generation')
        require(source.get('incident') and isinstance(generation,int) and generation >= 2,
                'unbound recovery source')
        if phase not in ('restore', 'after_recovery'):
            prior = sources.get(name.removesuffix('restore')+'prepare', {})
            require(prior.get('generation') == generation-1 and prior.get('incident') == source['incident'] and
                    prior.get('receipt_sha256') == source['receipt_sha256'], 'unbound recovery generation')
        groups.add(name)
    return groups


def historical(evidence):
    matrix = evidence / 'serve-sdk-method-matrix-20261127'
    business = evidence / 'serve-sdk-business-index-20261128'
    coverage = read(evidence / 'serve-prompt-voice-20261201/sdk-coverage.json')
    auth, assigned = read(matrix / 'matrix.json'), read(business / 'sources.json')
    versions = coverage['sdk_versions']
    require(set(auth['sdk_versions']) == set(versions) and len(versions) == 6 and
            sha(matrix / 'methods.csv') == auth['csv_sha256'] and
            sha(matrix / 'challenges.json') == auth['capture_sha256'] and
            auth['catalog_sha256'] == assigned['method_catalog_sha256'] and
            auth['backend_submissions'] == 0, 'authentication matrix identity')
    for filename in ('sources.json', 'business.csv'):
        require(sha(business / filename) == coverage['sources_sha256'][filename], 'issued SDK source changed')
    access = indexed_rows((matrix / 'methods.csv').read_text(),
                          ['method', 'path', 'python_accessor', 'node_accessor', *versions])
    rows = indexed_rows((business / 'business.csv').read_text(), ['method', 'path', *versions])
    require(rows.keys() == access.keys() and len(rows) == auth['methods'] == assigned['methods'],
            'method catalogues differ')
    cells, total, source_counts = {}, Counter(), Counter()
    restored = post_recovery_groups(assigned['sources'])
    for method, row in rows.items():
        for sdk in versions:
            mode = access[method][sdk]
            require(mode in ('resource', 'legacy_cancel', 'generic'), 'unknown SDK method access')
            counts, groups, recovery = Counter(), set(), []
            for entry in row[sdk].split():
                match = re.fullmatch(r'([^/ ]+)/([1-5][0-9]{2})=([1-9][0-9]*)', entry)
                require(match is not None, 'malformed historical status or count')
                tag, code, amount = match.groups()
                suite, sep, suffix = tag.partition('@')
                require(suite in assigned['sources'] and (tag, code) not in groups, 'unbound or duplicate source')
                if sep:
                    require(suffix == 'legacy-path' and mode == 'legacy_cancel' and
                            method == ('POST','/evals/{eval_id}/runs/{run_id}/cancel'), 'misassigned legacy path')
                groups.add((tag, code))
                counts[int(code)] += int(amount)
                source_counts[suite] += int(amount)
                if suite in restored:
                    recovery.append(entry)
            total.update(counts)
            cells[(*method, sdk)] = dict(sdk_access=mode, historical_http=counts, recovery_http=recovery,
                                         typed_validation=[], streams=[], recovered_streams=[], recorded_terminal=[])
    positive = {key for key, row in cells.items() if any(200 <= c < 300 for c in row['historical_http'])}
    negatives = {key for key, row in cells.items() if any(400 <= c < 600 for c in row['historical_http'])}
    for missing in assigned['unassigned']:
        source_counts[missing['suite']] += 1
    require(len(cells) == auth['sdk_invocations'] and sum(total.values()) == assigned['assigned_requests'] and
            len(positive) == coverage['successful_method_version_pairs'] and
            len({key[:2] for key in positive}) == coverage['declared_and_observed'] and
            source_counts == {name:r['requests'] for name,r in assigned['sources'].items()}, 'business accounting differs')
    errors_by_method = Counter(key[:2] for key in negatives)
    summary = dict(methods=len(rows), sdk_versions=versions, auth_capture_targets=auth['wire_targets'],
                   auth_replays=auth['sdk_invocations'], historical_suites=len(assigned['sources']),
                   historical_assigned=sum(total.values()), historical_unassigned=len(assigned['unassigned']),
                   historical_success_pairs=len(positive), historical_error_pairs=len(negatives),
                   historical_methods_with_errors=len(errors_by_method),
                   historical_methods_with_errors_in_all_six=sum(n == len(versions) for n in errors_by_method.values()),
                   historical_recovery_suites=len(restored),
                   historical_post_recovery_http_requests=sum(assigned['sources'][n]['requests'] for n in restored),
                   historical_recovery_pairs=sum(bool(r['recovery_http']) for r in cells.values()),
                   historical_http=dict(sorted(total.items())))
    return cells, summary


def stream_evidence(evidence, cells, versions):
    directory = evidence / 'serve-model-inference-sdk-20261128'
    # The issuer verifier checks each SDK transcript, traces, answer and package.
    list(model_inference_campaigns(directory, versions))
    for sdk in versions:
        row = read(directory/'sdk-wire'/(sdk+'.json'))
        chunks = row['chunks']
        require(chunks and all(c['object'] == 'text_completion' for c in chunks) and
                [x['finish_reason'] for c in chunks for x in c['choices'] if x['finish_reason']] == ['stop'],
                'legacy Completions stream lacks its terminal')
        cells['POST','/completions',sdk]['streams'].append('text_completions')
    directory = evidence / 'serve-responses-search-stream-sdk-20261128'
    for suite, packets, source in stream_campaigns(directory, versions):
        for sdk, wire in packets:
            if wire['method'] == 'POST':
                method = ('POST','/responses')
            else:
                require(wire['query'] == 'stream=true', 'unbound Responses stream selector')
                method = ('GET','/responses/{response_id}')
            row = cells[*method,sdk]
            if suite == 'stream-tls':
                row['streams'].append('responses_events')
            elif source['phase'] == 'after_recovery':
                row['recovered_streams'].append(suite)
    terminal = read(directory/'terminal-clients.json')
    require(terminal['model_starts'] == 0 and terminal['requests'] == 4 * len(versions),
            'unexpected recorded-terminal campaign')
    for state in ('failed', 'incomplete'):
        for sdk in versions:
            answer = terminal['outcomes'][state][sdk]
            require(answer['event_status'] == state and answer['helper'], 'missing SDK terminal result')
            cells['GET','/responses/{response_id}',sdk]['recorded_terminal'].append(state)


def recovered_readers(evidence, directory, proof, cells, versions):
    archive = evidence/'serve-mediawiki-search-20261202'
    issued, managed = read(archive/'delivery.json'), read(archive/'managed.json')
    packages = read(archive/'packages.json')
    require(proof['revision'] == issued['publication']['publication_revision'] == 660 and
            sha(archive/'delivery.json') == proof['delivery_sha256'] and
            sha(archive/'managed.json') == proof['managed_sha256'] == issued['evidence_sha256']['managed.json'] and
            sha(archive/'packages.json') == managed['package_receipt_sha256'] == issued['evidence_sha256']['packages.json'] and
            proof['inspection_inputs_sha256'] == issued['inspection_inputs_sha256'], 'unbound recovered readers')
    roles = {'primary': 'gateway_sigabrt_version_takeover', 'fallback': 'model_sigkill_same_guardian'}
    require(managed['six_sdk_retrieval'] and set(proof['archived_run_sha256']) == set(managed['roles']) == set(roles),
            'missing recovered configuration')
    recovered = 0
    for role,fault in roles.items():
        path = directory/'sdk-recovery-wire'/(role+'.json')
        require(sha(path) == proof['archived_run_sha256'][role], 'retained SDK transcript changed')
        packet = read(path)
        result = managed['roles'][role]
        profile = 'light' if role == 'fallback' else 'primary'
        business = result['business']
        require(result['managed_fault'] == fault and result['role'] == role and result['status'] == 'PASS' and
                result['manifest'] == packages['roles'][profile]['guardian'] == issued['publication'][role] and
                result['new_generation'] == result['old_generation'] + 1 and result['model_starts'] == 2 and
                result['strict_samples'] > 0 and all(result['cleanup'].values()), 'unbound fault or package')
        terminal = packet['tail']
        require(len(terminal) == 2 and terminal == business['stream_tail'] and
                terminal[1]['type'] == 'response.completed' and terminal[1]['sequence'] == terminal[0]['sequence']+1 and
                packet['parent_id'] == business['parent'] and packet['id'] == business['follow'] and
                packet['id'] != packet['parent_id'] and packet['parent_output_sha256'] == business['response_output_sha256'] and
                packet['peer_reads'] == [404]*4, 'invalid recovered owner, response or terminal')
        sequence = [event['sequence'] for event in terminal]
        primary_sdk = 'node-'+packet['sdk']
        peers = {'python-'+ver: reply for ver,reply in packet['python'].items()}
        other = packet['other_node']
        peers['node-'+other['sdk']] = other
        require(set(peers) == set(versions)-{primary_sdk} and primary_sdk in versions and
                packet['cache_retention'] == business['wire_cache_retention'][packet['sdk']] and
                packet['input_ids'] == business['owner_inputs'] and packet['answer'] == business['answer'],
                'SDK identities or primary reader differ')
        for sdk,reply in peers.items():
            language,version = sdk.split('-',1)
            require(reply['sdk'] == version and reply['tail'] == sequence and reply['id'] == packet['id'] and
                    reply['parent_id'] == packet['parent_id'] and reply['inputs'] == packet['input_ids'] and
                    reply['peer'] == 404 and reply['answer'] == packet['answer'] and
                    reply['cache_retention'] == business['wire_cache_retention'][version] and
                    (language != 'python' or reply['strict'] is True), 'wrong recovered SDK reader')
        for sdk in versions:
            cells['GET','/responses/{response_id}',sdk]['recovered_streams'].append('mediawiki-'+role)
            recovered += 1
    return recovered


def render(cells):
    output = io.StringIO(newline='')
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(('method','path','sdk','sdk_access','historical_http_status_counts','typed_business_validation',
                     'typed_device_stream','post_recovery_stream','recorded_terminal_replay','post_recovery_http'))
    for (verb,path,sdk),row in cells.items():
        observed = ' '.join(f'{code}={n}' for code,n in sorted(row['historical_http'].items()))
        writer.writerow([verb,path,sdk,row['sdk_access'],observed,
                         *(' '.join(row[k]) for k in ('typed_validation','streams','recovered_streams','recorded_terminal','recovery_http'))])
    return output.getvalue()


def verify_selected(original, selected, sdk, model, verify):
    original_traces = verify(original, sdk, model)
    if selected['language']+'-'+selected['version'] != sdk:
        raise ValueError('wrong selector SDK')
    if len(selected['captures']) != 2 or len(selected['outcomes']) != 2:
        raise ValueError('expected the two Responses validation cases')
    expected = {item['name']: (wire, item) for wire, item in
                zip(original['captures'], original['outcomes'], strict=True)}
    traces = set()
    names = ('responses_metadata', 'responses_model')
    for name, wire, received in zip(names, selected['captures'], selected['outcomes'], strict=True):
        previous, reply = expected[name]
        trace = wire['request_id']
        if (not isinstance(trace, str) or not trace.strip() or trace in traces or trace in original_traces or
                received['request_id'] != trace or received['name'] != name):
            raise ValueError('wrong SDK exception identity')
        if (wire['method'],wire['path'],wire.get('query')) != ('POST','/v1/responses',''):
            raise ValueError('expected the unqualified public Responses route')
        if previous.get('query', '') != '':
            raise ValueError('initial Responses route conflicts with the selected route')
        if {k:v for k,v in wire.items() if k not in ('query','request_id')} != {
                k:v for k,v in previous.items() if k not in ('query', 'request_id')}:
            raise ValueError('raw error changed with the captured selector')
        if {k:v for k,v in received.items() if k != 'request_id'} != {
                k:v for k,v in reply.items() if k != 'request_id'}:
            raise ValueError('typed Responses validation changed')
        traces.add(trace)
    return traces


def current_records(directory, cells, versions, verify):
    proof = read(directory/'business.json')
    require(proof['scope'] == 'native_tls_on_device' and proof['status'] == 'PASS' and
            proof['model_starts'] == 1 and proof['generation_submissions'] == len(versions) and
            proof['sdk_requests'] == 4 * len(versions) and proof['lease']['status'] == 'COMPLETED' and
            proof['lease']['sampled_external_owners'] == 0 and proof['cleanup']['ports_free'] and
            proof['cleanup']['protected_unchanged'] and set(proof['captures']) == set(versions),
            'missing accepted native SDK business')
    selectors = proof['selector_verification']
    require(selectors['sdk_requests'] == 2 * len(versions) and selectors['model_starts'] == 1 and
            selectors['generation_submissions'] == selectors['generated_tokens'] == 0 and
            selectors['primary'] == proof['primary'] and selectors['engine'] == proof['engine'] and
            selectors['protocol'] == proof['protocol'] and selectors['lease']['status'] == 'COMPLETED' and
            selectors['cleanup'] == proof['cleanup'] and selectors['lease']['sampled_external_owners'] == 0 and
            selectors['original_plan_sha256'] == proof['observed_inputs']['plan.json'] and
            selectors['original_result_sha256'] == proof['observed_inputs']['result.json'] and
            set(selectors['captures']) == set(versions), 'missing route-specific validation')
    catalog = Catalog(dict.fromkeys((method, path) for method, path, _ in cells))
    seen = set()
    for sdk in versions:
        path = directory/'sdk-wire'/(sdk+'.json')
        require(sha(path) == proof['captures'][sdk], 'SDK capture changed')
        packet = read(path)
        ids = verify(packet, sdk, proof['model'])
        require(not ids & seen, 'SDK trace reused across clients')
        seen.update(ids)
        selected_path = directory/'sdk-query-wire'/(sdk+'.json')
        require(sha(selected_path) == selectors['captures'][sdk], 'selector capture changed')
        selected = read(selected_path)
        new_ids = verify_selected(packet, selected, sdk, proof['model'], verify)
        require(not seen & new_ids, 'selector trace reused across clients')
        seen.update(new_ids)
        # Preserve the original path-only Responses record, then resolve the new captures.
        attributable = []
        for wire, result in zip(packet['captures'], packet['outcomes'], strict=True):
            method = catalog.match(wire, client=sdk)
            if result['name'].startswith('responses_'):
                require(method is None, 'unexpected selector in the original receipt')
            else:
                require(method == ('POST', '/chat/completions'), 'unbound Chat request')
                attributable.append((method, result))
        for wire, result in zip(selected['captures'], selected['outcomes'], strict=True):
            method = catalog.match(wire, client=sdk)
            require(method == ('POST', '/responses'), 'unbound Responses request')
            attributable.append((method, result))
        for method, result in attributable:
            row = cells[*method, sdk]
            if result['name'] == 'chat_stream':
                row['streams'].append('chat_completions')
            else:
                row['typed_validation'].append(f"{result['status']}/{result['code']}/{result['param']}")
    require(len(seen) == proof['total_sdk_requests'] == proof['sdk_requests'] + selectors['sdk_requests'],
            'real SDK request count differs')
    return proof


def retry_contract(evidence, versions):
    result = read(evidence/'serve-inference-http-errors-20261127/sdk-retries-six-20261201.json')
    require(result['status'] == 'PASS' and set(result['gateways']) == {'native','nginx'} and
            result['sdk_versions'] == versions and result['model_starts'] == 0, 'unexpected retry campaign')
    count = 0
    for role in result['gateways'].values():
        selected = {}
        for row in role['cases']:
            sdk = row['language']+'-'+row['version']
            key = (sdk,row['code'])
            require(key not in selected and row['trace_verified'], 'unverified duplicate retry case')
            selected[key] = row['attempts']
            count += len(row['attempts'])
        for sdk in versions:
            require([selected[sdk,k] for k in ('gateway_rate_limit','service_recovering','service_binding_unavailable')]
                    == [[429,429,200],[503,503,200],[503]], 'retry or irreversible submission changed')
    require(count == result['total_http_attempts'] and result['duplicate_backend_submissions'] == 0,
            'gateway retry accounting differs')
    return dict(scope=result['scope'], cases=result['total_cases'], http_attempts=count,
                duplicate_submissions=0, gateways=sorted(result['gateways']))


def assemble(evidence, directory, verify):
    cells, summary = historical(evidence)
    versions = summary['sdk_versions']
    stream_evidence(evidence, cells, versions)
    proof = current_records(directory, cells, versions, verify)
    issued = evidence/'serve-hosted-tool-history-20261203/delivery.json'
    release = read(issued)['publication']
    require(sha(issued) == proof['delivered_sha256'] and
            (release['publication_revision'], release['engine'], release['primary']) ==
            (proof['revision'], proof['engine'], proof['primary']), 'device run differs from the accepted release')
    reader_count = recovered_readers(evidence, directory, proof['prior_recovery_streams'], cells, versions)
    table = render(cells)
    negatives = [key for key,row in cells.items()
                 if row['typed_validation'] or any(400 <= code < 600 for code in row['historical_http'])]
    per_method = Counter(key[:2] for key in negatives)
    summary.update(observed_business_error_pairs=len(negatives),
                   methods_with_business_errors_in_all_six=sum(n == len(versions) for n in per_method.values()),
                   current_revision=proof['revision'], current_validation_errors=proof['sdk_requests']-proof['generation_submissions'],
                   current_chat_streams=proof['generation_submissions'], current_sdk_requests=proof['total_sdk_requests'],
                   current_selector_requests=proof['selector_verification']['sdk_requests'],
                   current_error_responses=proof['total_sdk_requests'] - proof['generation_submissions'],
                   current_model_starts=proof['model_starts'] + proof['selector_verification']['model_starts'],
                   typed_stream_pairs=sum(bool(r['streams']) for r in cells.values()),
                   prior_recovery_reader_observations=reader_count,
                   recovered_stream_pairs=sum(bool(r['recovered_streams']) for r in cells.values()),
                   retry_peer=retry_contract(evidence,versions),
                   matrix_sha256=hashlib.sha256(table.encode()).hexdigest())
    return table, summary


def stored_chat_matrix(evidence, directory, verify):
    record, wire = stored_audio_recovery.load(directory)
    baseline = evidence / 'serve-inference-sdk-matrix-20261204'
    require(record['baseline'] == f'{baseline.name}/matrix.csv', 'unknown recovery baseline')
    original, previous = assemble(evidence, baseline, verify)
    table = stored_audio_recovery.matrix(original.encode(), record, wire)
    rows = list(csv.DictReader(io.StringIO(table)))
    return table, {
        'methods': previous['methods'],
        'sdk_versions': previous['sdk_versions'],
        'method_version_rows': len(rows),
        'post_recovery_http_pairs': sum(bool(row['post_recovery_http']) for row in rows),
        'post_recovery_stream_pairs': sum(bool(row['post_recovery_stream']) for row in rows),
        'baseline_matrix_sha256': previous['matrix_sha256'],
        'stored_chat_recovery': stored_audio_recovery.verify(record, wire),
        'matrix_sha256': hashlib.sha256(table.encode()).hexdigest(),
    }


def published_matrix(evidence, directory, verify):
    if directory.name == eval_client_evidence.DIRECTORY:
        original, previous = published_matrix(evidence, evidence / eval_client_evidence.PARENT, verify)
        table, observed = eval_client_evidence.annotate(directory, original)
        require(observed == read(directory / 'matrix.json'), 'strict Evals SDK matrix differs')
        return table, {**previous, **observed}
    if (directory / 'media-recovery.json').is_file():
        parent = evidence / media_message_recovery.PARENT
        original, previous = published_matrix(evidence, parent, verify)
        table, observation = media_message_recovery.annotate(directory, parent, original)
        require(observation == read(directory / 'recovery-matrix.json'),
                'stored message recovery matrix differs')
        return table, {**previous, **observation}
    if (directory / 'sdk-citations.json').is_file():
        original, previous = published_matrix(evidence, evidence / sdk_error_evidence.CAMPAIGN, verify)
        table, observed = citation_evidence.annotate(directory, original, previous['sdk_versions'])
        require(observed == read(directory / 'citation-matrix.json'), 'cited stream matrix differs')
        return table, {**previous, **observed}
    if (directory / 'sdk-errors.json').is_file():
        original, previous = published_matrix(evidence, evidence / sdk_error_evidence.BASELINE, verify)
        table, observed = sdk_error_evidence.build(evidence, directory, original, previous['sdk_versions'])
        require(observed == read(directory / 'sdk-errors.json'), 'scoped SDK error receipt differs')
        return table, {**previous, **observed}
    if (directory / 'session-speech.json').is_file():
        source = evidence / 'serve-assistant-streams-20261205'
        original, previous = published_matrix(evidence, source, verify)
        table, coverage = session_speech_evidence.published(evidence, directory, original, previous['sdk_versions'])
        fields = ('matrix_sha256', 'sdk_stream_pairs', 'typed_stream_pairs', 'generic_stream_pairs', 'byte_stream_pairs',
                  'official_sdk_sse_methods', 'verified_sdk_sse_methods', 'official_stream_pairs', 'deferred_stream_pairs')
        return table, {**previous, **{name: coverage[name] for name in fields},
                       'declared_sdk_sse_methods': len(coverage['sdk_sse_methods'])}
    if (directory / 'assistant-streams.json').is_file():
        source = evidence / 'serve-issued-stream-matrix-20261205'
        original, previous = published_matrix(evidence, source, verify)
        table, observation = assistant_stream_evidence.published(evidence, directory, original, previous['sdk_versions'])
        return table, {**previous, 'matrix_sha256': observation['matrix_sha256'],
                       'typed_stream_pairs': observation['typed_stream_pairs'],
                       'assistant_device_streams': len(observation['assistant_streams']),
                       'assistant_device_typed_events': observation['typed_events']}
    receipt = directory / 'issued-streams.json'
    if receipt.is_file():
        source = evidence / 'serve-stored-audio-sdk-20261205'
        original, previous = stored_chat_matrix(evidence, source, verify)
        versions = previous['sdk_versions']
        table, coverage = issued_typed_streams.annotate(
            original, versions, issued_typed_streams.issued_exchanges(evidence, versions))
        require(read(receipt) == coverage, 'issued typed-stream receipt differs')
        return table, {
            **previous,
            'matrix_sha256': coverage['matrix_sha256'],
            'issued_stream_source_sha256': coverage['source_matrix_sha256'],
            'typed_stream_pairs': coverage['typed_stream_pairs'],
            'reused_issued_streams': len(coverage['reused_streams']),
        }
    if (directory / 'observations.json').is_file():
        return stored_chat_matrix(evidence, directory, verify)
    return assemble(evidence, directory, verify)


if __name__ == '__main__':
    import argparse
    from tools.serve_audit.inference_contract_cases import verify

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?', help='Published campaign directory (default: latest)')
    parser.add_argument('--evidence', type=Path, default=Path(__file__).resolve().parents[2]/'docs/evidence')
    parser.add_argument('--summary', action='store_true')
    args = parser.parse_args()
    directory = args.directory or args.evidence / LATEST_CAMPAIGN
    table, summary = published_matrix(args.evidence, directory, verify)
    if args.summary:
        print(json.dumps(summary, indent=2))
    else:
        print(table, end='')
