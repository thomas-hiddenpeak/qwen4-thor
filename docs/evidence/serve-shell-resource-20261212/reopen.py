"""Read the previous process's state and execute a fresh scoped auto-container program."""
import argparse
import gzip
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys

from device import HERE, driver, release_endpoint, unpack


def run(prior, fixture, port, ca, keys, sdks, dest):
    _, _, credentials, endpoint, receipt, network, _, _ = fixture
    context = ssl.create_default_context(cafile=ca)
    recorded = {}

    def call(label, method, route, *, body=None, status=200, role='alpha'):
        connection = HTTPSConnection('127.0.0.1', port, context=context, timeout=120)
        headers = {'Authorization': 'Bearer ' + keys[role]}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        try:
            connection.request(method, '/v1' + route,
                               json.dumps(body) if body is not None else None, headers)
            reply = connection.getresponse()
            raw = reply.read(8 << 20)
            assert len(raw) < 8 << 20 and all(value.encode() not in raw
                for value in [*credentials.values(), *keys.values()])
            (dest / (label + '.wire.gz')).write_bytes(gzip.compress(raw, mtime=0))
            recorded[label] = dict(status=reply.status, sha256=hashlib.sha256(raw).hexdigest())
            assert reply.status == status, (label, reply.status)
            return raw
        finally:
            connection.close()

    def old(label):
        return gzip.decompress((prior / (label + '.wire.gz')).read_bytes())

    caps = json.loads(call('capabilities', 'GET', '/capabilities'))
    hosted = caps['responses']['shell']['hosted']
    assert hosted['network'] == 'allowlist' and hosted['resource_reader'] == driver.package.SHELL_RESOURCE_READER
    assert driver.package.declares_hosted_shell(caps)
    stored = json.loads(old('direct-stored'))
    route = '/responses/' + stored['id']
    assert call('original-stored', 'GET', route) == old('direct-stored')
    events = unpack(call('original-replay', 'GET', route + '?stream=true&include_obfuscation=false'))
    assert events == unpack(old('direct')) and events[-1]['response'] == stored
    cancelled = json.loads(old('cancelled'))
    assert call('original-cancelled', 'GET', '/responses/' + cancelled['id']) == old('cancelled')
    original_program = json.loads(old('program'))
    assert json.loads(call('original-program', 'GET', '/responses/' + original_program['id'])) == original_program
    call('foreign', 'GET', route, role='beta', status=404)

    expected = [e for e in events if e['type'].startswith('response.shell_call_output_content.')]
    assert {e['type'] for e in expected} == {'response.shell_call_output_content.delta',
                                              'response.shell_call_output_content.done'}
    readers = {}
    directory = HERE.parent / 'serve-hosted-shell-output-20261212'
    for label in ('python-3.55.1', 'node-7.47.0'):
        runtime = sdks['sdks'][label]
        args = ([sdks['node'], directory/'reader.mjs'] if label.startswith('node')
                else [runtime, '-B', directory/'reader.py'])
        payload = dict(id=stored['id'], ca=str(ca), sdk=runtime, base=f'https://127.0.0.1:{port}/v1')
        env = dict(os.environ, Q4T_SHELL_TEST_KEY=keys['alpha'],
                   NODE_EXTRA_CA_CERTS=str(ca), NO_PROXY='127.0.0.1')
        operation = subprocess.run(args, input=json.dumps(payload), text=True, capture_output=True,
                                   env=env, timeout=55)
        assert operation.returncode == 0, label + ' could not retrieve stored response'
        value = json.loads(operation.stdout)
        assert value == dict(id=stored['id'], version=label.split('-', 1)[1], events=expected)
        readers[label] = value
    (dest/'readers.json').write_text(json.dumps(readers, indent=2) + '\n')

    network_policy = dict(type='allowlist', allowed_domains=['127.0.0.1'])
    shell = dict(type='shell', allowed_callers=['programmatic'],
                 environment=dict(type='container_auto', network_policy=network_policy))
    request = dict(model=caps['model'], temperature=0, reasoning={'effort': 'none'},
                   max_output_tokens=64, store=True, tools=[dict(type='programmatic_tool_calling'), shell],
                   input='Read the release receipt.')
    denied = json.loads(call('no-secret-foreign', 'POST', '/responses', body=request, status=403, role='beta'))
    assert denied['error']['code'] == 'shell_network_denied' and not network

    network_policy['domain_secrets'] = [dict(name='RELEASE_KEY', domain='127.0.0.1', value=credentials['program'])]
    command = f'curl -fsS -H "Authorization: Bearer $RELEASE_KEY" {endpoint}'
    code = 'const r = await tools.shell({commands:' + json.dumps([command]) + '}); text(r.output[0].stdout);'
    request.update(input='Call the programmatic tool once with this exact JavaScript:\n' + code +
                   '\nThen respond only with the text printed by the tool.',
                   max_output_tokens=1000, max_tool_calls=2, tool_choice={'type': 'programmatic_tool_calling'})
    fresh = json.loads(call('fresh-program-auto', 'POST', '/responses', body=request))
    assert fresh['status'] == 'completed' and receipt not in request['input']
    items = {value['type']: value for value in fresh['output']}
    assert items['shell_call_output']['output'][0]['stdout'] == receipt
    assert items['program_output']['result'] == receipt
    assert ''.join(p['text'] for p in items['message']['content'] if p['type'] == 'output_text').strip() == receipt
    assert fresh['tools'][1]['environment']['network_policy'] == dict(type='allowlist', allowed_domains=['127.0.0.1'])
    assert network == [dict(method='GET', path='/release', credential='program', valid=True)]
    assert all(value.encode() not in p.read_bytes() for value in credentials.values()
               for p in (dest/'objects').glob('*.json'))
    return dict(direct=stored['id'], program=original_program['id'], cancelled=cancelled['id'],
                original_sequence=len(events), reader_requests=len(readers), fresh=fresh['id'],
                fresh_receipt=receipt, network=network, requests=recorded)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--restore-from', type=Path, required=True)
    options, remaining = parser.parse_known_args()
    prior = options.restore_from.resolve(strict=True)
    source = json.loads((prior/'execution.json').read_bytes())
    assert source['status'] == 'PASSED' and source['exit_code'] == 0 and source['ports_free']
    assert source['before'] == source['after']
    sys.argv[1:] = remaining
    out = Path(remaining[remaining.index('--out') + 1]).resolve()
    with release_endpoint(out.parent/'fixture') as fixture:
        original_command = driver.package.command

        def restore(core, manifest, *, state_directory):
            shutil.copytree(prior/'objects', state_directory.parent/'objects')
            return original_command(core, manifest, state_directory=state_directory) + [
                '--shell-network-policy-file', str(fixture[0])]

        driver.package.command = restore
        driver.run = lambda *args: run(prior, fixture, *args)
        driver.main()
