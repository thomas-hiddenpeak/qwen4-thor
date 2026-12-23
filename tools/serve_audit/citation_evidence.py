"""Join negotiated Responses streams and upstream error bodies to the SDK method matrix."""
import csv
import gzip
import io
import json

from .sdk_error_evidence import checked_bytes, digest
from .speech_pressure_matrix import require


CAMPAIGN = 'serve-mediawiki-fulltext-20261205'
RETRIEVE = '/responses/{response_id}'
CHAT = '/chat/completions'


def read_citations(directory, clients):
    info = json.loads((directory / 'sdk-citations.json').read_bytes())
    lag = json.loads((directory / 'replica-lag-business.json').read_bytes())
    packed = checked_bytes(directory / 'sdk-citation-wires.json.gz', info['archived_wire_sha256'])
    wires = json.loads(gzip.decompress(packed))
    require(all(digest(body.encode()) == key for key, body in wires.items()), 'citation wire digest differs')
    tls, loop = info['real_tls'], info['loopback']
    require(tls['requests'] == len(clients) == len(set(clients)) == 6 and
            tls['model_starts'] == 1 and tls['new_generations'] == 0 and tls['model_exit'] == 0 and
            tls['listener_ports_released'] and tls['monitor_reaped'] and
            set(info['clients']) == set(clients) and loop['model_starts'] == loop['native_requests'] == 0 and
            loop['exchanges'] == 5 * len(clients) and loop['lag_device_lease'] == lag['lease_sha256'],
            'device and loopback request accounting differs')
    real = lag['observations']['light']
    rid, url = info['stored_response'], info['source']
    owner_path = '/v1/responses/' + rid
    require(rid == real['response'] and url == real['source'] and
            real['statuses'] == [503, 200, 200, 200, 404], 'uncorroborated retained response')
    shared = loop['shared_device_json']
    require([x['sha256'] for x in shared] == [real['requests'][i]['sha256'] for i in (0, 1, 2, 4)] and
            [(x['method'], x['path'], x['status']) for x in shared] ==
            [('POST', '/v1' + CHAT, 503), ('POST', '/v1' + CHAT, 200),
             ('POST', '/v1' + CHAT, 200), ('GET', owner_path, 404)], 'shared device bodies differ')
    unavailable, foreign = (json.loads(wires[shared[i]['sha256']])['error']['code'] for i in (0, 3))
    require(unavailable == loop['upstream_503_code'] == 'web_search_provider_unavailable' and
            foreign == loop['foreign_404_code'] == 'object_not_found', 'captured error code differs')
    traces = set()
    for client, run in info['clients'].items():
        check_reader(client, run, rid, url, owner_path, real, shared, wires, traces)
    return info, real, unavailable, foreign


def check_reader(client, run, rid, url, owner_path, real, shared, wires, traces):
    request = run['tls_request']
    lang, version = client.split('-', 1)
    require(request['package'] == version and request['lang'] == ('js' if lang == 'node' else 'python') and
            request['status'] == 200 and request['path'] == owner_path and request['trace'] and
            request['trace'] not in traces and run['strict_python'] == (lang == 'python'),
            'stream belongs to another request or client')
    traces.add(request['trace'])
    suffix = 'in-memory' if client in ('python-2.8.1', 'node-6.34.0') else 'in_memory'
    wire = request['sha256']
    require(wire in wires and run['loopback_response_sha256'] == [
        shared[0]['sha256'], shared[1]['sha256'], shared[2]['sha256'], wire, shared[3]['sha256']],
        'client did not replay its negotiated stream')
    events = [json.loads(line[6:]) for line in wires[wire].splitlines() if line.startswith('data: {')]
    require(len(events) == run['tls_events'] == real['events'] and events[0]['type'] == 'response.created' and
            events[-1]['type'] == 'response.completed' and
            [e['sequence_number'] for e in events] == list(range(len(events))) and
            all(e['response']['id'] == rid and e['response']['prompt_cache_retention'] == suffix
                for e in events if 'response' in e), 'invalid negotiated event sequence')
    reply = next(item for item in events[-1]['response']['output'] if item['type'] == 'message')
    part = reply['content'][0]
    citation = part['annotations'][0]
    require(part['text'] == run['answer'] == real['offline'] and
            citation['type'] == 'url_citation' and citation['url'] == url == run['source'] and
            part['text'][citation['start_index']:citation['end_index']] == '[source](<' + url + '>)' and
            run['response'] == rid and run['retention'] == suffix and
            run['decoded_503'] == 'InternalServerError' and run['decoded_404'] == 'NotFoundError',
            'SDK citation, cache dialect or error class differs')


def annotate(directory, baseline, clients):
    info, real, unavailable, foreign = read_citations(directory, clients)
    table = csv.DictReader(io.StringIO(baseline))
    output = io.StringIO()
    field = 'cited_response_stream_read'
    require(table.fieldnames and field not in table.fieldnames, 'expected the previous SDK matrix')
    writer = csv.DictWriter(output, [*table.fieldnames, field], lineterminator='\n')
    writer.writeheader()
    observed = set()
    counts = dict(device_observations=0, scoped_device_pairs=0, replay_observations=0, scoped_replay_pairs=0)
    native_client = 'node-' + real['sdk']
    require(native_client in clients, 'native client outside SDK matrix')
    for row in table:
        key = row['method'], row['path']
        client = row['sdk']
        row[field] = ''
        if key in (('POST', CHAT), ('GET', RETRIEVE)):
            require(client in clients and (key, client) not in observed, 'duplicate or unknown citation row')
            observed.add((key, client))
            if key[0] == 'GET':
                row[field] = f'native_tls/light/{info["clients"][client]["tls_events"]}'
                failure, error = f'404/{foreign}', 'NotFoundError'
            else:
                failure, error = f'503/{unavailable}', 'InternalServerError'
            if client == native_client:
                row['device_error_context'] = ' '.join(filter(None, (row['device_error_context'], 'native_tls/light/' + failure)))
            row['replayed_sdk_error'] = ' '.join(filter(None, (row['replayed_sdk_error'], 'web_search/' + failure + '/' + error)))
        for name, total, pairs in [('device_error_context','device_observations','scoped_device_pairs'),
                                   ('replayed_sdk_error','replay_observations','scoped_replay_pairs')]:
            counts[total] += len(row[name].split())
            counts[pairs] += bool(row[name])
        writer.writerow(row)
    require(len(observed) == 2 * len(clients), 'missing SDK method row')
    result = output.getvalue()
    return result, dict(matrix_sha256=digest(result.encode()), citation_parent_matrix_sha256=digest(baseline.encode()),
                        cited_response_tls_pairs=len(clients), citation_device_errors=2,
                        citation_replayed_errors=len(observed), **counts)
