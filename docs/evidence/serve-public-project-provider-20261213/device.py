"""Exercise the registered package against the project's public GitHub record."""
import argparse
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
HOST = 'api.github.com'
COMMIT = '29b9ccf67dbaf6e25ea435025b9aaee59917a90f'
PATH = '/repos/thomas-hiddenpeak/qwen4-thor/git/commits/' + COMMIT
URL = 'https://' + HOST + PATH
CA = '/etc/ssl/certs/ca-certificates.crt'
REJECTED = 'q4t-public-provider-deliberately-invalid'
LAB_ADDRESS = '198.18.0.23'


def fetch_options(pinned):
    options = dict(ports=[443], allowed_hosts=[HOST], public_networks=not pinned,
                   allow_http=False, max_redirects=0, ca_file=CA, timeout_ms=10000)
    if pinned:
        addresses = {row[4][0] for row in socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)}
        assert addresses == {LAB_ADDRESS}, 'The reviewed lab route changed'
        options['allowed_networks'] = [LAB_ADDRESS + '/32']
    return options


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_record(record, git_object):
    header = b'commit %d\0' % len(git_object)
    assert hashlib.sha1(header + git_object).hexdigest() == record['sha'] == COMMIT
    headers, message = git_object.split(b'\n\n', 1)
    tree, = [line[5:].decode() for line in headers.splitlines() if line.startswith(b'tree ')]
    parents = [line[7:].decode() for line in headers.splitlines() if line.startswith(b'parent ')]
    assert tree == record['tree']['sha'] and parents == [p['sha'] for p in record['parents']]
    assert message.decode().rstrip('\n') == record['message'].rstrip('\n')
    return tree


def provider_probe(output, git_object):
    probes = []
    for name, status in (('anonymous', 200), ('rejected', 401)):
        headers = {'User-Agent': 'q4t-project-receipt', 'Accept-Encoding': 'identity'}
        if name == 'rejected':
            headers['Authorization'] = 'Bearer ' + REJECTED
        with closing(HTTPSConnection(HOST, context=ssl.create_default_context(cafile=CA), timeout=10)) as conn:
            conn.request('GET', PATH, headers=headers)
            response = conn.getresponse()
            body = response.read(65537)
            assert len(body) <= 65536 and REJECTED.encode() not in body
            probes.append(dict(case=name, status=response.status, request_id=response.getheader('x-github-request-id'),
                               sha256=digest(body), body=json.loads(body)))
            (output / 'origin.json').write_text(json.dumps(probes, indent=2) + '\n')
            assert response.status == status, (name, response.status)
            if name == 'anonymous':
                check_record(probes[-1]['body'], git_object)
    return probes


def exercise(port, ca, keys, model, _issued, output, git_object):
    context = ssl.create_default_context(cafile=ca)
    requests = []
    wires = {}

    def call(name, method, path, data=None, *, status=200, tenant='alpha', raw=False):
        assert name not in wires and len(requests) < 18
        with closing(HTTPSConnection('127.0.0.1', port, context=context, timeout=205)) as conn:
            headers = {'Authorization': 'Bearer ' + keys[tenant]}
            if data is not None:
                headers['Content-Type'] = 'application/json'
            conn.request(method, '/v1' + path, None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            body = response.read((2 << 20) + 1)
            assert len(body) <= 2 << 20 and all(k.encode() not in body for k in [REJECTED, *keys.values()])
            wires[name] = body.decode()
            requests.append(dict(name=name, http=response.status, sha256=digest(body)))
            (output/'http.json.gz').write_bytes(gzip.compress(json.dumps(wires).encode(), mtime=0))
            (output/'requests.json').write_text(json.dumps(requests, indent=2) + '\n')
            assert response.status == status, (name, response.status, status)
            return body if raw else json.loads(body)

    network = dict(type='allowlist', allowed_domains=[HOST])
    common = dict(model=model, temperature=0, reasoning={'effort':'none'}, max_output_tokens=750)
    auto = dict(type='container_auto', network_policy=network)
    denied = call('denied', 'POST', '/responses',
                  dict(common, max_output_tokens=64, input='Read the project record.',
                       tools=[dict(type='shell', environment=auto)]), tenant='beta', status=403)
    assert denied['error']['code'] == 'shell_network_denied'
    workspace = call('workspace', 'POST', '/containers', dict(name='project-release', network_policy=network))['id']
    reference = dict(type='container_reference', container_id=workspace)
    command = 'curl -fsS ' + URL + ' > commit.json; cat commit.json'
    program = ('const r=await tools.shell({commands:[' + json.dumps(command)
               + ']}); text(JSON.parse(r.output[0].stdout).tree.sha);')
    prompt = ('Call the programmatic tool once with this exact JavaScript. '
              'Return only the exact tree hash that the tool printed.\n' + program)
    reply = call('query', 'POST', '/responses', dict(common, store=True, input=prompt, max_tool_calls=2,
                 tools=[dict(type='programmatic_tool_calling'),
                        dict(type='shell', environment=reference, allowed_callers=['programmatic'])],
                 tool_choice=dict(type='programmatic_tool_calling')))
    assert reply['status'] == 'completed'
    def item(kind):
        result, = [row for row in reply['output'] if row['type'] == kind]
        return result
    row = item('shell_call_output')['output'][0]
    assert row['outcome']['exit_code'] == 0 and not row['stderr']
    tree = check_record(json.loads(row['stdout']), git_object)
    assert tree not in prompt and item('program_output')['result'] == tree
    part, = item('message')['content']
    assert part['text'].strip() == tree
    rid = '/responses/' + reply['id']
    assert call('stored', 'GET', rid) == reply
    call('foreign-response', 'GET', rid, tenant='beta', status=404)
    container = '/containers/' + workspace
    f, = call('files', 'GET', container + '/files')['data']
    assert f['path'] == '/mnt/data/commit.json'
    content = container + '/files/' + f['id'] + '/content'
    downloaded = call('download', 'GET', content, raw=True)
    assert downloaded == row['stdout'].encode() and len(downloaded) == f['bytes']
    call('foreign-download', 'GET', content, tenant='beta', status=404)

    bad_policy = dict(network, domain_secrets=[dict(name='REJECTED_KEY', domain=HOST, value=REJECTED)])
    rejected = call('error-workspace', 'POST', '/containers', dict(name='project-rejection', network_policy=bad_policy))
    assert 'domain_secrets' not in rejected['network_policy']
    command = 'printf pending > partial.txt; curl -fsS -H "Authorization: Bearer $REJECTED_KEY" ' + URL
    failure = call('upstream-error', 'POST', '/responses', dict(common, store=False, max_tool_calls=1,
                   input='Call the shell once with exactly this command:\n' + command,
                   tools=[dict(type='shell', allowed_callers=['direct'], environment=dict(
                       type='container_reference', container_id=rejected['id']))], tool_choice=dict(type='shell')), status=502)
    assert failure['error']['code'] == 'shell_resource_failed'
    rejected_path = '/containers/' + rejected['id']
    assert not call('rolled-back', 'GET', rejected_path + '/files')['data']
    chat = call('independent-chat', 'POST', '/chat/completions',
                dict(model=model, temperature=0, reasoning_effort='none', max_tokens=64,
                     messages=[dict(role='user', content='What is 17 + 25? Reply only with the number.')]))
    assert chat['choices'][0]['message']['content'].strip() == '42'
    for name, path in [('response', rid), ('container', container), ('error-container', rejected_path)]:
        assert call('delete-' + name, 'DELETE', path)['deleted']
        call('gone-' + name, 'GET', path, status=404)
    return dict(endpoint=URL, tree=tree, response_id=reply['id'], workspace=workspace, file_id=f['id'],
                file_bytes=len(downloaded), error_workspace=rejected['id'], requests=requests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pin-lab-route', action='store_true')
    for key in ('repo', 'host', 'issued', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    repo = args.repo.resolve()
    previous = repo / 'docs/evidence/serve-program-file-citation-20261213'
    sys.path[:0] = [str(previous), str(repo)]
    import business
    import device as registered
    from tools.serve_service import package
    from tools.evalscope import gpu_exclusive
    from tools.serve_recovery.child import verify_lease
    verify_lease(int(os.environ['Q4T_MANAGED_LEASE_FD']), gpu_exclusive.common_lock())
    stage = args.output.resolve().parent
    git_object = subprocess.check_output(['git', 'cat-file', 'commit', COMMIT], cwd=repo)
    (stage / 'release-commit.raw').write_bytes(git_object)
    provider_probe(stage, git_object)
    policy = stage / 'provider-policy.json'
    with policy.open('x') as stream:
        json.dump(dict(version=1, endpoint=URL, scopes=['client:alpha'],
                       fetch=fetch_options(args.pin_lab_route)), stream)
    binary = args.host.resolve() / 'build/service/engine/q4t'
    checked = json.loads(subprocess.check_output([str(binary), 'shell-network-policy-check', str(policy)]))
    assert checked['endpoints'] == 1 and checked['method'] == 'GET' and not checked['request_override']
    base_command = package.command
    def command(*a, **kw):
        return [*base_command(*a, **kw), '--shell-network-policy-file', str(policy)]
    with patch.object(package, 'command', command), patch.object(business, 'run', lambda *a: exercise(*a, git_object)):
        registered.main(args)


if __name__ == '__main__':
    main()
