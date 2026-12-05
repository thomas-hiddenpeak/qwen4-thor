"""Join scoped device errors and SDK wire replays to the published method matrix."""
import csv
from collections import defaultdict
import hashlib
import io
import json

from .speech_pressure_matrix import ENDPOINTS, require


BASELINE = 'serve-session-speech-streams-20261205'
CAMPAIGN = 'serve-sdk-client-errors-20261205'
SPEECH = 'serve-managed-weight-charge-20261204'
CHATKIT = 'serve-chatkit-attachment-projection-20261205'
THREAD = '/chatkit/threads/{thread_id}'
NEW_COLUMNS = ('device_error_context', 'replayed_sdk_error')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked_bytes(path, expected):
    data = path.read_bytes()
    require(digest(data) == expected, f'{path.name} differs from the signed-off source')
    return data


def pressure_errors(evidence, clients):
    folder = evidence / SPEECH
    accepted = json.loads((folder / 'delivery.json').read_bytes())['speech_sdk_matrix']
    profiles = json.loads(checked_bytes(folder / 'profiles.json', accepted['original_profile_evidence']))
    managed = json.loads(checked_bytes(folder / 'managed.json', accepted['managed_business_evidence']))
    original = checked_bytes(folder / 'sdk-recovery.csv', accepted['matrix_sha256'])
    replay = json.loads(checked_bytes(folder / 'sdk-replay.json', accepted['cpu_replay_sha256']))
    primary_client = accepted['observed_device_client']
    leases = {('native_tls', role): record['receipts']['lease']
              for role, record in profiles['capacities'].items()}
    leases['managed_loopback', 'primary'] = managed['lease']
    expected_codes = {ENDPOINTS[kind]: kind + '_resource_exhausted' for kind in ('asr', 'tts')}
    device = []
    seen = {}
    for row in csv.DictReader(io.StringIO(original.decode())):
        if row['step'] != 'pressure':
            continue
        transport, role, path = row['transport'], row['role'], row['path']
        identity = transport, role, path
        require(identity not in seen and (transport, role) in leases and path in expected_codes
                and row['status'] == '503' and row['method'] == 'POST' and row['sdk'] == primary_client
                and row['result'] == expected_codes[path] and row['lease_sha256'] == leases[transport, role],
                'unbound pressure observation')
        seen[identity] = row['response_sha256']
        label = f'{transport}/{role}/503/{row["result"]}'
        device.append((('POST', path, primary_client), label))
    require(set(seen) == {(transport, role, path) for transport, role in leases for path in expected_codes}
            and len(device) == accepted['pressure_refusals'] == 6, 'incomplete device pressure cases')
    actor = replay['receipt']
    require(set(replay['actor_results']) == set(clients) and actor['actual_device_sdk'] == primary_client
            and actor['new_device_requests'] == actor['new_model_starts'] == 0,
            'unexpected origin for the recorded responses')
    decoded = []
    for client, exchanges in replay['actor_results'].items():
        paths = set()
        for exchange in exchanges:
            if exchange['status'] != 503:
                continue
            path = exchange['path'].removeprefix('/v1')
            require(path in expected_codes and path not in paths and exchange['method'] == 'POST'
                    and exchange['sdk_status'] == 503 and exchange['code'] == expected_codes[path]
                    and exchange['exception'] == 'InternalServerError'
                    and exchange['response_sha256'] == seen['native_tls', 'primary', path],
                    'SDK pressure error differs from the measured body')
            paths.add(path)
            decoded.append((('POST', path, client), f'pressure/503/{exchange["code"]}/InternalServerError'))
        require(paths == set(expected_codes), 'incomplete SDK pressure replay')
    return device, decoded


def thread_errors(qualification, record, clients):
    result = qualification['result']
    capture = record['captured_denial']
    replay = record['replay']
    thread = result['stored_thread']['thread']
    expected_path = '/v1/chatkit/threads/' + thread
    original = replay['captured_device_responses'][-1]
    body = capture['body_utf8'].encode()
    require(result['status'] == 'PASS' and result['consumed'] and result['same_guardian']
            and result['programs']['primary'] != result['programs']['fallback']
            and result['lease_status'] == 'COMPLETED' and result['fallback']['foreign_http'] == 404
            and record['lease_sha256'] == result['lease']
            and record['qualified_result_sha256'] == replay['real_managed_result_sha256'] == qualification['raw_result_sha256'],
            'unbound managed fallback')
    require(record['native_client'] == 'node-7.47.0' and capture['method'] == 'GET'
            and capture['http_status'] == original['status'] == 404 and original['phase'] == 'fallback'
            and capture['path'] == original['path'] == expected_path
            and capture['request_id'] == original['trace'] == result['request_traces'][8]
            and digest(body) == original['sha256'] and json.loads(body)['error']['code'] == 'object_not_found',
            'unbound managed denial')
    device = [(('GET', THREAD, record['native_client']), 'managed_loopback/fallback/404/object_not_found')]
    traces = [r['trace'] for r in replay['captured_device_responses']]
    require(len(traces) == len(set(traces)) == 4 and set(replay['versions']) == set(clients)
            and replay['native_requests'] == replay['model_starts'] == 0
            and replay['loopback_exchanges'] == len(traces) * len(clients), 'unbound SDK replay')
    decoded = []
    for client, observed in replay['versions'].items():
        require(observed['original_traces'] == traces and observed['error_status'] == 404
                and observed['error_code'] == 'object_not_found', 'SDK replay lost the captured denial')
        decoded.append((('GET', THREAD, client), 'managed_fallback/404/object_not_found'))
    return device, decoded


def annotate(baseline, device, decoded):
    table = csv.DictReader(io.StringIO(baseline))
    require(table.fieldnames and not set(NEW_COLUMNS).intersection(table.fieldnames), 'unexpected matrix columns')
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=[*table.fieldnames, *NEW_COLUMNS], lineterminator='\n')
    writer.writeheader()
    groups = []
    for observations in (device, decoded):
        index = defaultdict(list)
        for key, value in observations:
            require(value not in index[key], 'duplicate error observation')
            index[key].append(value)
        groups.append(index)
    seen = set()
    historical_error_pairs = 0
    for row in table:
        key = row['method'], row['path'], row['sdk']
        require(key not in seen and None not in row and None not in row.values(), 'invalid or duplicate matrix row')
        seen.add(key)
        existing_statuses = row['historical_http_status_counts'].split()
        historical_error_pairs += any(400 <= int(term.partition('=')[0]) < 600 for term in existing_statuses)
        for field, group in zip(NEW_COLUMNS, groups):
            row[field] = ' '.join(group.get(key, ()))
        writer.writerow(row)
    require(all(group.keys() <= seen for group in groups), 'verified method or SDK missing from the parent matrix')
    result = out.getvalue()
    return result, dict(matrix_sha256=digest(result.encode()), input_matrix_sha256=digest(baseline.encode()),
                        method_version_rows=len(seen), historical_error_pairs=historical_error_pairs,
                        device_observations=len(device),
                        scoped_device_pairs=len(groups[0]), replay_observations=len(decoded),
                        scoped_replay_pairs=len(groups[1]))


def build(evidence, directory, baseline, clients):
    parent = json.loads((evidence / BASELINE / 'session-speech.json').read_bytes())
    require(digest(baseline.encode()) == parent['coverage']['matrix_sha256']
            and set(parent['sdk_versions']) == set(clients), 'unexpected parent matrix or clients')
    device, decoded = pressure_errors(evidence, clients)
    qualification = json.loads((evidence / CHATKIT / 'qualification.json').read_bytes())
    record = json.loads((directory / 'chatkit.json').read_bytes())
    thread_device, thread_decoded = thread_errors(qualification, record, clients)
    return annotate(baseline, device + thread_device, decoded + thread_decoded)
