"""Reconcile the GitHub exchange, saved project record, failure and cleanup offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def load(name):
    return json.loads((HERE / name).read_bytes())


def main():
    result = load('result.json')
    business = result['business']
    issued = json.loads((HERE.parent / 'serve-python-runtime-release-20261212/issued.json').read_bytes())['publication']
    assert result['manifest'] == issued['primary'] and result['engine'] == issued['engine']
    assert result['registered_revision'] == issued['publication_revision'] == 770
    assert issued['desired'] == 'STOPPED' and result['status'] == 'PASS' and result['model_exit'] == 0
    assert result['starts'] == 1 and result['ports_free'] and result['protected_unchanged']
    assert len(result['protected']) == issued['protected_files'] == 13
    first = load('public-only-result.json')
    first_lease = load('public-only-lease.json')
    assert first_lease['status'] == 'COMMAND_FAILED' and first_lease['child_returncode'] == 1
    assert first['engine'] == result['engine'] and first['protected'] == result['protected']
    assert first['starts'] == 1 and first['status'] == 'INCOMPLETE' and first['model_exit'] == 0
    assert first['ports_free'] and first['protected_unchanged'] and first_lease['nvml_session']['worker_reaped']
    first_wire = json.loads(gzip.decompress((HERE/'public-only-http.json.gz').read_bytes()))
    assert list(first_wire) == ['denied', 'workspace', 'query']
    assert json.loads(first_wire['query'])['error']['code'] == 'shell_resource_failed'
    failed_requests = load('public-only-requests.json')
    assert [x['name'] for x in failed_requests] == list(first_wire)
    assert [x['http'] for x in failed_requests] == [403, 200, 502]
    assert [x['sha256'] for x in failed_requests] == [hashlib.sha256(raw.encode()).hexdigest() for raw in first_wire.values()]
    lease = load('lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['nvml_session']['worker_reaped']
    for entry, rent in zip(load('timing.json'), (first_lease, lease), strict=True):
        assert entry['acquired']['event'] == 'lease_acquired' and entry['acquired']['pid'] == rent['finished']['pid']
        assert entry['seconds'] == round(rent['finished']['monotonic'] - entry['acquired']['monotonic'], 3)
    samples = [json.loads(line) for line in gzip.decompress((HERE/'nvml.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert {pid for observation in samples for pid in observation['pids']} == {result['pid']} and not samples[-1]['pids']

    requests = business['requests']
    names = ['denied', 'workspace', 'query', 'stored', 'foreign-response', 'files', 'download', 'foreign-download',
             'error-workspace', 'upstream-error', 'rolled-back', 'independent-chat', 'delete-response', 'gone-response',
             'delete-container', 'gone-container', 'delete-error-container', 'gone-error-container']
    assert [r['name'] for r in requests] == names
    assert [r['http'] for r in requests] == [403,200,200,200,404,200,200,404,200,502,200,200,200,404,200,404,200,404]
    wire = json.loads(gzip.decompress((HERE/'http.json.gz').read_bytes()))
    assert list(wire) == names
    assert [hashlib.sha256(wire[n].encode()).hexdigest() for n in names] == [r['sha256'] for r in requests]
    decoded = {key: json.loads(value) for key, value in wire.items()}

    canonical = gzip.decompress((HERE/'release-commit.raw.gz').read_bytes())
    identity = hashlib.sha1(b'commit %d\0' % len(canonical) + canonical).hexdigest()
    assert identity == '29b9ccf67dbaf6e25ea435025b9aaee59917a90f'
    expected_url = 'https://api.github.com/repos/thomas-hiddenpeak/qwen4-thor/git/commits/' + identity
    head, message = canonical.split(b'\n\n', 1)
    tree, = [line[5:].decode() for line in head.splitlines() if line.startswith(b'tree ')]
    parents = [line[7:].decode() for line in head.splitlines() if line.startswith(b'parent ')]
    positive, negative = load('origin.json')
    assert [(r['case'], r['status']) for r in (positive, negative)] == [('anonymous', 200), ('rejected', 401)]
    assert positive['request_id'] and negative['request_id'] and positive['request_id'] != negative['request_id']
    assert negative['body']['message'] == 'Bad credentials'
    record = decoded['download']
    assert record == positive['body'] and record['url'] == expected_url == business['endpoint']
    assert record['sha'] == identity and record['tree']['sha'] == tree == business['tree']
    assert [row['sha'] for row in record['parents']] == parents and record['message'].rstrip() == message.decode().rstrip()
    baseline, pinned, rejection = load('reader.json')
    assert [case['status'] for case in (baseline, pinned, rejection)] == [502, 200, 502]
    assert baseline['code'] == rejection['code'] == 'shell_resource_failed'
    assert baseline['fetch']['public_networks'] and 'allowed_networks' not in baseline['fetch']
    assert pinned['fetch'] == rejection['fetch'] == dict(baseline['fetch'], public_networks=False,
                                                        allowed_networks=['198.18.0.23/32'])
    allowed = load('provider-policy.json')
    assert allowed == {'version':1, 'endpoint':expected_url, 'scopes':['client:alpha'], 'fetch':pinned['fetch']}
    assert pinned['fetch']['allowed_hosts'] == ['api.github.com'] and pinned['fetch']['ports'] == [443]
    assert not pinned['fetch']['allow_http'] and pinned['fetch']['max_redirects'] == 0
    assert pinned['commit'] == identity and pinned['sha256'] == hashlib.sha256(wire['download'].encode()).hexdigest()

    rsp = decoded['query']
    assert rsp == decoded['stored'] and rsp['id'] == business['response_id'] and rsp['status'] == 'completed'
    parts = {}
    for kind in ('program', 'program_output', 'shell_call', 'shell_call_output', 'message'):
        parts[kind], = [item for item in rsp['output'] if item['type'] == kind]
    work = decoded['workspace']['id']
    assert work == business['workspace'] == parts['shell_call']['environment']['container_id']
    assert parts['program']['call_id'] == parts['program_output']['call_id']
    assert parts['shell_call']['call_id'] == parts['shell_call_output']['call_id']
    assert parts['shell_call']['action']['commands'] == ['curl -fsS ' + expected_url + ' > commit.json; cat commit.json']
    row, = parts['shell_call_output']['output']
    assert row['outcome'] == {'type':'exit', 'exit_code':0} and row['stderr'] == '' and row['stdout'] == wire['download']
    assert parts['program_output']['result'] == parts['message']['content'][0]['text'].strip() == tree
    file, = decoded['files']['data']
    assert file['path'] == '/mnt/data/commit.json' and file['container_id'] == work and file['id'] == business['file_id']
    assert len(wire['download'].encode()) == file['bytes'] == business['file_bytes']
    assert decoded['denied']['error']['code'] == 'shell_network_denied'
    assert all(tree not in wire[n] for n in ['denied','foreign-response','foreign-download','upstream-error'])
    assert 'domain_secrets' not in decoded['error-workspace']['network_policy']
    assert decoded['upstream-error']['error']['code'] == 'shell_resource_failed' and 'Bad credentials' not in wire['upstream-error']
    assert decoded['rolled-back']['data'] == [] and decoded['independent-chat']['choices'][0]['message']['content'].strip() == '42'
    for label, resource in [('response', rsp['id']), ('container', work), ('error-container', business['error_workspace'])]:
        deleted = decoded['delete-' + label]
        assert deleted['id'] == resource and deleted['deleted'] and decoded['gone-' + label]['error']['code']
    clients = load('clients.json')
    assert set(clients) == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    cases = [('denied',403,'PermissionDeniedError'),('foreign-response',404,'NotFoundError'),
             ('upstream-error',502,'InternalServerError')]
    for name, client in clients.items():
        assert client['tree'] == tree and client['version'] == name.split('-')[1]
        assert client['calls'] == ['stored', *[key for key, _, _ in cases]]
        assert client['errors'] == [dict(case=k, status=s, code=decoded[k]['error']['code'], exception=t) for k,s,t in cases]
    print('Verified the release commit, upstream error, tenant isolation, independent Chat, cleanup and six SDK readers.')


if __name__ == '__main__':
    main()
