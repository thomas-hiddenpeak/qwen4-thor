"""Qualify one operator-owned release receipt through both public shell routes."""
from contextlib import contextmanager
import gzip
import hashlib
import hmac
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import secrets
import ssl
import sys
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-responses-audio-20261212'
sys.path.insert(0, str(PREVIOUS))
spec = importlib.util.spec_from_file_location('audio_device', PREVIOUS / 'device.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
from business import unpack


@contextmanager
def release_endpoint(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    tls = driver.certificate(directory / 'tls')
    issued = json.loads((HERE.parent / 'serve-audio-shell-release-20261212/issued.json').read_bytes())
    revision = next(v['publication_revision'] for v in issued.values()
                    if isinstance(v, dict) and v.get('publication_revision') == 766)
    receipt = f'rev{revision}-' + secrets.token_hex(5)
    credentials = {name: secrets.token_urlsafe(32) for name in ('direct', 'program')}
    rows, entered, release = [], threading.Event(), threading.Event()
    class Release(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            header = self.headers.get('Authorization', '')
            role = next((k for k, v in credentials.items()
                         if hmac.compare_digest(header, 'Bearer ' + v)), None)
            valid = role is not None and self.path == '/release' and not self.headers.get('Content-Length')
            rows.append({'method': self.command, 'path': self.path, 'credential': role, 'valid': valid})
            if self.server.stall:
                entered.set()
                release.wait(15)
            data = (receipt if valid else 'denied').encode()
            try:
                self.send_response(200 if valid else 403)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass
    with ThreadingHTTPServer(('127.0.0.1', 0), Release) as server:
        server.stall = False
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls['certificate'], tls['key'])
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        port = server.server_port
        endpoint = f'https://127.0.0.1:{port}/release'
        policy = directory / 'shell-policy.json'
        policy.write_text(json.dumps(dict(version=1, endpoint=endpoint, scopes=['client:alpha'],
            fetch=dict(ports=[port], allowed_networks=['127.0.0.1/32'], public_networks=False,
                       ca_file=tls['certificate'], timeout_ms=7000))))
        policy.chmod(0o600)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield policy, server, credentials, endpoint, receipt, rows, entered, release
        finally:
            release.set()
            server.shutdown()
            thread.join(timeout=2)
            Path(tls['key']).unlink(missing_ok=True)


def acceptance(fixture, port, ca, keys, sdks, dest):
    _, server, credentials, endpoint, receipt, network, entered, release = fixture
    recorded = {}
    def call(label, method, path, body=None, *, status=200, role='alpha', raw=False):
        ctx = ssl.create_default_context(cafile=ca)
        conn = HTTPSConnection('127.0.0.1', port, context=ctx, timeout=120)
        headers = {'Authorization': 'Bearer ' + keys[role]}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        try:
            conn.request(method, '/v1' + path, None if body is None else json.dumps(body), headers)
            http = conn.getresponse()
            data = http.read(8 << 20)
            assert len(data) < 8 << 20 and all(key.encode() not in data for key in [*credentials.values(), *keys.values()])
            (dest / (label + '.wire.gz')).write_bytes(gzip.compress(data, mtime=0))
            recorded[label] = {'status': http.status, 'sha256': hashlib.sha256(data).hexdigest()}
            if http.status != status:
                raise RuntimeError(f'{label} returned {http.status} (expected {status}); see private fixture response')
            return data if raw else json.loads(data)
        finally:
            conn.close()
    caps = call('capabilities', 'GET', '/capabilities')
    assert caps['responses']['shell']['hosted']['network'] == 'allowlist'
    common = dict(model=caps['model'], temperature=0, reasoning={'effort':'none'}, store=True,
                  max_output_tokens=1000)
    def policy(label):
        return dict(type='allowlist', allowed_domains=['127.0.0.1'], domain_secrets=[
            dict(name='RELEASE_KEY',domain='127.0.0.1',value=credentials[label])])
    def tool(env, program):
        return dict(type='shell', environment=env, allowed_callers=['programmatic' if program else 'direct'])
    direct_env = dict(type='container_auto', network_policy=policy('direct'))
    allowed = tool(direct_env, False)
    check = dict(common, input='Read the project receipt.', tools=[allowed])
    tenant = call('tenant-denied', 'POST', '/responses', dict(check, max_output_tokens=64), status=403, role='beta')
    assert tenant['error']['code'] == 'shell_network_denied'
    wider = dict(type='container_auto',network_policy=dict(type='allowlist', allowed_domains=['unlisted.test']))
    call('domain-denied', 'POST', '/responses', dict(check, tools=[tool(wider,False)]), status=403)
    assert not network
    command = f'curl -fsS -H "Authorization: Bearer $RELEASE_KEY" {endpoint}'
    def request(env, program, commands, **extra):
        tools = ([dict(type='programmatic_tool_calling')] if program else []) + [tool(env,program)]
        if program:
            code = 'const r = await tools.shell({commands:' + json.dumps(commands) + '}); text(r.output[0].stdout);'
            prompt = 'Call the programmatic tool once with this exact JavaScript:\n' + code
        else:
            prompt = 'Call the shell once with exactly this command:\n' + commands[0]
        prompt += '\nThen respond only with the text printed by the tool.'
        return dict(common,input=prompt,tools=tools,tool_choice={'type':tools[0]['type']},
                    max_tool_calls=2 if program else 1,**extra)
    def item(result, kind):
        values = [row for row in result['output'] if row['type']==kind]
        assert len(values)==1, kind
        return values[0]
    stream = dict(stream=True, stream_options={'include_obfuscation':False})
    direct_events = unpack(call('direct', 'POST','/responses',request(direct_env,False,[command],**stream),raw=True))
    assert direct_events[-1]['type']=='response.completed'
    direct = direct_events[-1]['response']
    def answer(result):
        return ''.join(p['text'] for row in result['output'] if row['type']=='message'
                       for p in row['content'] if p['type']=='output_text').strip()
    assert item(direct,'shell_call_output')['output'][0]['stdout']==receipt and answer(direct)==receipt
    assert 'domain_secrets' not in direct['tools'][0]['environment']['network_policy']
    route = '/responses/'+direct['id']
    assert call('direct-stored','GET',route)==direct
    cursor = len(direct_events)//2
    assert unpack(call('direct-suffix','GET',route+f'?stream=true&include_obfuscation=false&starting_after={cursor}',
                       raw=True))==direct_events[cursor+1:]
    call('foreign-response','GET',route,role='beta',status=404)
    container=call('new-container','POST','/containers',dict(name='release', network_policy=policy('program')))
    id_=container['id']
    assert 'domain_secrets' not in container['network_policy']
    call('foreign-container','GET','/containers/'+id_,role='beta',status=404)
    reference=dict(type='container_reference',container_id=id_)
    cmd = 'printf X >> count.txt; '+command+' > revision.txt; cat revision.txt'
    result=call('program','POST','/responses',request(reference,True,[cmd]))
    assert result['status']=='completed' and answer(result)==receipt
    program, child, output = (item(result,k) for k in ('program','shell_call','shell_call_output'))
    assert output['output'][0]['stdout']==receipt and item(result,'program_output')['result']==receipt
    desc=request(reference,True,[cmd])
    desc.update(input=[program,child],tool_choice='none')
    resumed=call('program-continuation','POST','/responses',desc)
    assert item(resumed,'shell_call_output')==output and item(resumed,'program_output')==item(result,'program_output')
    assert [r['credential'] for r in network]==['direct','program']
    files='/containers/'+id_+'/files'
    contents={r['path']:r['id'] for r in call('files','GET',files)['data']}
    assert call('counter','GET',files+'/'+contents['/mnt/data/count.txt']+'/content',raw=True)==b'X'
    assert call('saved-revision','GET',files+'/'+contents['/mnt/data/revision.txt']+'/content',raw=True)==receipt.encode()
    server.stall=True
    pending=call('background','POST','/responses',request(reference,False,
                          ['printf pending > transient.txt; '+command],background=True))
    assert entered.wait(60), 'background command did not enter resource fetch'
    try:
        cancelled=call('cancel','POST','/responses/'+pending['id']+'/cancel')
        assert cancelled['status']=='cancelled'
    finally:
        release.set()
    assert call('cancelled','GET','/responses/'+pending['id'])['status']=='cancelled'
    assert {r['path'] for r in call('files-after-cancel','GET',files)['data']}==set(contents)
    assert [r['credential'] for r in network]==['direct','program','program'] and all(r['valid'] for r in network)
    assert all(v.encode() not in f.read_bytes() for f in (dest/'objects').glob('*.json') for v in credentials.values())
    return dict(revision=receipt, direct=direct['id'], program=result['id'], resumed=resumed['id'],
                cancelled=pending['id'], sequence=len(direct_events), cursor=cursor,
                network=network, requests=recorded)


if __name__=='__main__':
    out=Path(sys.argv[sys.argv.index('--out')+1]).resolve()
    with release_endpoint(out.parent/'fixture') as fixture:
        command=driver.package.command
        def configured(*args, **kwargs):
            return command(*args, **kwargs)+['--shell-network-policy-file',str(fixture[0])]
        driver.package.command=configured
        driver.run=lambda *args: acceptance(fixture,*args)
        driver.main()
