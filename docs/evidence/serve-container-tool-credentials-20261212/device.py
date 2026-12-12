"""Exercise private Python container grants, public replay and evaluation resources on Thor."""
import gzip
import hashlib
import importlib.util
import json
import secrets
import ssl
import sys
import time
from http.client import HTTPSConnection
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('shell_resource', HERE.parent / 'serve-shell-resource-20261212/device.py')
shell = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shell)


def acceptance(fixture, port, ca, keys, sdks, out):
    _, _, credentials, endpoint, receipt, observed, _, _ = fixture
    context = ssl.create_default_context(cafile=ca)
    requests = {}
    private = [v.encode() for v in (*keys.values(), *credentials.values())]

    def call(label, method, path, body=None, *, expect=200, role='alpha', multipart=None, stream=False):
        connection = HTTPSConnection('127.0.0.1', port, context=context, timeout=95)
        try:
            headers = {'Authorization': 'Bearer ' + keys[role]}
            if body is not None:
                headers['Content-Type'] = multipart or 'application/json'
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
            connection.request(method, '/v1' + path, body, headers)
            response = connection.getresponse()
            raw = response.read(8 << 20)
            assert len(raw) < 8 << 20 and all(token not in raw for token in private), label
            (out / (label + '.wire.gz')).write_bytes(gzip.compress(raw, mtime=0))
            requests[label] = {'status': response.status, 'sha256': hashlib.sha256(raw).hexdigest()}
            if response.status != expect:
                raise ValueError(f'{label} returned {response.status}, expected {expect}')
            return shell.unpack(raw) if stream else json.loads(raw)
        finally:
            connection.close()

    model = call('capabilities', 'GET', '/capabilities')['model']
    evidence = 'project-' + receipt
    boundary = 'q4t' + secrets.token_hex(12)
    upload = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
              f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="release.txt"\r\n'
              f'Content-Type: text/plain\r\n\r\n{evidence}\n\r\n--{boundary}--\r\n').encode()
    file = call('file', 'POST', '/files', upload, multipart='multipart/form-data; boundary=' + boundary)
    network = dict(type='allowlist', allowed_domains=['127.0.0.1'],
                   domain_secrets=[dict(name='RELEASE_KEY', domain='127.0.0.1', value=credentials['direct'])])
    python = dict(type='code_interpreter', container=dict(type='auto', file_ids=[file['id']], network_policy=network))
    common = dict(model=model, reasoning={'effort': 'none'}, temperature=0, store=True,
                  max_output_tokens=600, max_tool_calls=1)
    prompt = ("Call the Python code interpreter once with this exact code:\n"
              "print(open('/mnt/data/release.txt').read().strip())\n"
              "Then answer only with the printed text.")
    opts = dict(common, input=prompt, tools=[python], tool_choice={'type': 'code_interpreter'},
                include=['code_interpreter_call.outputs'], stream=True, stream_options={'include_obfuscation': False})
    events = call('python', 'POST', '/responses', opts, stream=True)
    assert events[-1]['type'] == 'response.completed'
    assert [event['sequence_number'] for event in events] == list(range(len(events)))
    response = events[-1]['response']

    def item(resource, kind):
        rows = [row for row in resource['output'] if row['type'] == kind]
        assert len(rows) == 1, kind
        return rows[0]

    def answer(resource):
        return ''.join(p['text'] for p in item(resource, 'message')['content'] if p['type'] == 'output_text').strip()

    execution = item(response, 'code_interpreter_call')
    assert execution['status'] == 'completed'
    assert execution['outputs'][0]['logs'].strip() == answer(response) == evidence
    assert 'domain_secrets' not in response['tools'][0]['container']['network_policy'] and not observed
    route = '/responses/' + response['id']
    stored = call('stored', 'GET', route + '?include[]=code_interpreter_call.outputs')
    assert stored == response
    cursor = len(events) // 2
    suffix = call('suffix', 'GET', route + f'?stream=true&include_obfuscation=false&starting_after={cursor}'
                  '&include[]=code_interpreter_call.outputs', stream=True)
    assert suffix == events[cursor + 1:]
    call('foreign', 'GET', route, role='beta', expect=404)
    cid = execution['container_id']
    info = call('container', 'GET', '/containers/' + cid)
    assert info['network_policy'] == {'type': 'allowlist', 'allowed_domains': ['127.0.0.1']}
    call('foreign-container', 'GET', '/containers/' + cid, expect=404, role='beta')

    # The operator-owned fixture distinguishes the original grant from any other request.
    command = f'curl -fsS -H "Authorization: Bearer $RELEASE_KEY" {endpoint}'
    reference = dict(type='shell', environment=dict(type='container_reference', container_id=cid))
    shell_request = dict(common, tools=[reference], tool_choice={'type': 'shell'},
                         input='Call the shell once with exactly this command:\n' + command
                               + '\nThen answer only with the text printed by the tool.')
    result = call('authorized-reference', 'POST', '/responses', shell_request)
    assert item(result, 'shell_call_output')['output'][0]['stdout'] == answer(result) == receipt
    assert [r['credential'] for r in observed] == ['direct'] and observed[0]['valid']

    definition = dict(name='Project release receipt', data_source_config=dict(type='custom', include_sample_schema=True,
                      item_schema={'type': 'object', 'properties': {'receipt': {'type': 'string'}}, 'required': ['receipt']}),
                      testing_criteria=[dict(name='Receipt', type='string_check', input='{{sample.output_text}}',
                                             operation='eq', reference='{{item.receipt}}')])
    evaluation = call('eval', 'POST', '/evals', definition, expect=201)
    runs = '/evals/' + evaluation['id'] + '/runs'
    source = dict(type='responses', model=model,
                  input_messages=dict(type='template', template=[dict(role='user', content=prompt)]),
                  sampling_params=dict(temperature=0, tools=[python], max_completion_tokens=600, reasoning_effort='none'),
                  source=dict(type='file_content', content=[dict(item={'receipt': evidence})]))
    evaluation_run = call('eval-run', 'POST', runs, dict(data_source=source), expect=201)
    path = runs + '/' + evaluation_run['id']
    def check_run(run):
        assert 'domain_secrets' not in run['data_source']['sampling_params']['tools'][0]['container']['network_policy']
    check_run(evaluation_run)
    listed = call('eval-list', 'GET', runs)
    assert [r['id'] for r in listed['data']] == [evaluation_run['id']]
    check_run(listed['data'][0])
    for i in range(12):
        time.sleep(3)
        run = call(f'eval-read-{i}', 'GET', path)
        check_run(run)
        if run['status'] in ('completed', 'failed', 'canceled'):
            break
    assert run['status'] == 'completed' and run['result_counts']['passed'] == 1
    outputs = call('eval-output', 'GET', path + '/output_items')['data']
    assert len(outputs) == 1 and outputs[0]['status'] == 'pass'
    sample = outputs[0]['sample']
    assert sample['output'][0]['content'].strip() == evidence and 'input_tools' not in sample
    call('foreign-eval', 'GET', path, role='beta', expect=404)
    object_files = list((out / 'objects').rglob('*.json'))
    assert object_files
    for record in object_files:
        data = record.read_bytes()
        assert all(token not in data for token in private), record.name
    return dict(receipt=receipt, file_text=evidence, response=response['id'], container=cid, eval_run=run['id'],
                shell=result['id'], cursor=cursor, frames=len(events), requests=requests, endpoint=observed,
                object_files_scanned=len(object_files))


if __name__ == '__main__':
    out = Path(sys.argv[sys.argv.index('--out') + 1]).resolve()
    with shell.release_endpoint(out.parent / 'fixture') as fixture:
        command = shell.driver.package.command
        def configure(*args, **kwargs):
            return command(*args, **kwargs) + ['--shell-network-policy-file', str(fixture[0])]
        shell.driver.package.command = configure
        shell.driver.run = lambda *args: acceptance(fixture, *args)
        shell.driver.main()
