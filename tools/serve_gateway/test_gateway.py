"""CPU configuration, filesystem, certificate and real nginx syntax checks."""
import base64
import copy
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from tools.serve_gateway import gateway as g

VENDOR = g.ROOT/'.q4t-work/serve-gateway-20261103/vendor/receipt.json'


def optional_nginx_binary():
    override = os.environ.get('Q4T_TEST_NGINX')
    if override is not None:
        return Path(override).resolve(strict=True)
    if not VENDOR.exists():
        raise unittest.SkipTest('optional nginx integration requires Q4T_TEST_NGINX')
    receipt = json.loads(VENDOR.read_text())
    binary = Path(receipt['binary']).resolve(strict=True)
    g.require(g.sha(binary) == receipt['binary_sha256'], 'nginx fixture changed')
    return binary


def certificate(directory, name='q4t.internal.test'):
    cert, key = directory/'certificate.pem', directory/'key.pem'
    result = subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048',
        '-nodes','-days','2','-subj','/CN='+name,'-addext','subjectAltName=DNS:'+name,
        '-keyout',str(key),'-out',str(cert)], capture_output=True, timeout=15)
    g.require(result.returncode == 0, 'fixture certificate generation failed')
    key.chmod(0o600)
    return cert, key


def example(port=18443, upstream=18124):
    return dict(version=1,listen_host='127.0.0.1',listen_port=port,
        server_name='q4t.internal.test',upstream_port=upstream,
        clients=[dict(id='alpha',api_key=secrets.token_urlsafe(32)),
                 dict(id='beta',api_key=secrets.token_urlsafe(32))])


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent=g.ROOT/'build/serve-gateway-tests'
        parent.mkdir(parents=True, exist_ok=True)
        # Preserve private original nginx diagnostics even on failure.
        cls.root=Path(tempfile.mkdtemp(dir=parent))
        cls.cert,cls.key=certificate(cls.root)

    @classmethod
    def tearDownClass(cls):
        pass

    def setUp(self):
        self.folder=self.root/secrets.token_hex(6)
        self.folder.mkdir(mode=0o700)
        self.p=example()

    @property
    def nginx(self):
        return optional_nginx_binary()

    def prepare(self):
        policy=self.folder/'policy.json'
        policy.write_text(json.dumps(self.p));policy.chmod(0o600)
        return g.prepare(policy,self.nginx,self.cert,self.key,self.folder/'package')

    def test_protocol_contract_has_separate_bounded_capacity(self):
        self.assertEqual(g.validate_routes(), g.sha(g.API_CONTRACT))
        ordinary = self.folder/'ordinary.json'
        ordinary.write_bytes(b' ' * 131073)
        with self.assertRaisesRegex(ValueError, 'size limit'):
            g.read_file(ordinary)
        oversized = self.folder/'protocol.json'
        oversized.write_bytes(b' ' * (g.API_CONTRACT_BYTES + 1))
        with mock.patch.object(g, 'API_CONTRACT', oversized):
            with self.assertRaisesRegex(ValueError, 'size limit'):
                g.validate_routes()

    def test_responses_websocket_uses_exact_get_and_separate_post_lane(self):
        rules = re.findall(r'^\s*"~(.*?)" ([a-z_]+);$', g.route_map(), re.M)
        def lane(target):
            return next((value for pattern, value in rules
                         if re.fullmatch(pattern, target)), None)
        self.assertEqual(lane('GET:/v1/responses'), 'realtime')
        self.assertEqual(lane('POST:/v1/responses'), 'data')
        self.assertEqual(lane('GET:/v1/responses/resp_sample'), 'control')
        self.assertIsNone(lane('GET:/v1/responses?access_token=example'))
        self.assertIsNone(lane('PUT:/v1/responses'))
        self.assertIn('"realtime:1:websocket" websocket', g.websocket_maps())
        self.assertNotIn('"data:1:websocket"', g.websocket_maps())

    def test_policy_rejects_remote_wildcard_and_unbounded_limits(self):
        cases=[('listen_host','0.0.0.0'),('listen_host','8.8.8.8'),
            ('listen_host','localhost'),('listen_host','::1'),('listen_host',167772161),
            ('listen_port',True),('listen_port',443),('global_inflight',9),
            ('per_client_inflight',0),('body_bytes',96*1024**2+1),
            ('upstream_idle_seconds',0),('burst',0),('version',True),
            ('server_name','good;include bad'),('server_name','a..b'),
            ('server_name','-a.local'),('clients',[]),('extra',1)]
        for name,value in cases:
            with self.subTest(field=name,value=value):
                p=copy.deepcopy(self.p);p[name]=value
                with self.assertRaises(ValueError):g.policy(p)
        for host in ('10.1.2.3','172.16.1.2','192.168.2.3'):
            self.assertEqual(g.policy(dict(self.p,listen_host=host))['listen_host'],host)

    def test_keys_and_client_ids_are_strict_and_unique(self):
        for key in ('x'*31,'x'*129,'a'*32+'$','a'*32+'"','a'*32+'\n'):
            p=copy.deepcopy(self.p);p['clients'][0]['api_key']=key
            with self.assertRaises(ValueError):g.policy(p)
        for field in ('id','api_key'):
            p=copy.deepcopy(self.p);p['clients'][1][field]=p['clients'][0][field]
            with self.assertRaises(ValueError):g.policy(p)
        p=copy.deepcopy(self.p);p['clients'][0]['extra']=1
        with self.assertRaises(ValueError):g.policy(p)
        with self.assertRaises(ValueError):g.parse('{"version":1,"version":1}')

    def test_real_nginx_parse_and_private_package_verification(self):
        receipt=self.prepare()
        manifest=g.check(receipt['package'],receipt['manifest_sha256'])
        self.assertEqual(manifest['policy']['client_ids'],['alpha','beta'])
        raw=(Path(receipt['package'])/'manifest.json').read_text()
        for client in self.p['clients']:self.assertNotIn(client['api_key'],raw)
        self.assertFalse(manifest['automatic_start'])
        self.assertFalse(manifest['production_deployment_accepted'])
        self.assertFalse((Path(receipt['package'])/'runtime/nginx.pid').exists())

    def test_changed_input_and_nonprivate_directory_refuse_start(self):
        receipt=self.prepare();directory=Path(receipt['package'])
        directory.chmod(0o750)
        with self.assertRaisesRegex(ValueError,'permissions'):g.check(directory,receipt['manifest_sha256'])
        directory.chmod(0o700)
        with (directory/'nginx.conf').open('a') as stream:stream.write('\n')
        with self.assertRaisesRegex(ValueError,'identity'):g.check(directory,receipt['manifest_sha256'])

    def test_secret_permissions_symlinks_and_named_pipes_rejected(self):
        file=self.folder/'private';file.write_text('secret');file.chmod(0o644)
        with self.assertRaisesRegex(ValueError,'0600'):g.read_file(file,private=True)
        file.chmod(0o600)
        link=self.folder/'link';link.symlink_to(file)
        with self.assertRaises(OSError):g.read_file(link,private=True)
        fifo=self.folder/'fifo';os.mkfifo(fifo,0o600)
        with self.assertRaisesRegex(ValueError,'regular'):g.read_file(fifo,private=True)
        with self.assertRaisesRegex(ValueError,'size'):g.read_file(file,maximum=2)

    def test_certificate_hostname_key_pair_and_expiry_are_real_checks(self):
        g.certificate_check(self.cert,self.key,'q4t.internal.test')
        with self.assertRaisesRegex(ValueError,'hostname'):
            g.certificate_check(self.cert,self.key,'wrong.internal.test')
        other=self.folder/'other';other.mkdir()
        _,key=certificate(other)
        with self.assertRaises(Exception):g.certificate_check(self.cert,key,'q4t.internal.test')
        # Real openssl checkend against a bound longer than the real fixture TTL.
        r=subprocess.run(['/usr/bin/openssl','x509','-in',str(self.cert),'-noout',
                          '-checkend','259200'],capture_output=True,timeout=10)
        self.assertNotEqual(r.returncode,0)

    def test_no_overwrite_or_output_escape(self):
        receipt=self.prepare()
        with self.assertRaises(ValueError):
            g.prepare(self.folder/'policy.json',self.nginx,self.cert,self.key,receipt['package'])
        with self.assertRaisesRegex(ValueError,'outside'):
            g.prepare(self.folder/'policy.json',self.nginx,self.cert,self.key,'/tmp/q4t-gateway')
        with self.assertRaises(ValueError):g.quoted('/tmp/x;include')
        with self.assertRaises(ValueError):g.quoted('/tmp/x$var')

    def test_stored_write_and_agent_headers_are_scoped_in_both_configs(self):
        from tools.serve_recovery import gateway_config
        from tools.serve_recovery.test_gateway import config
        managed = gateway_config.render(config(self.folder), self.folder, 18184, 'b'*64)
        for text in (managed, g.render(self.p, self.folder)):
            self.assertEqual(text.count(g.cache_control_map()), 1)
            self.assertEqual(text.count('add_header Cache-Control $q4t_no_store always;'), 1)
            self.assertIn('if ($q4t_bad_write_header) { return 400; }', text)
            self.assertEqual(text.count(g.write_proxy_headers()), 1)
            self.assertNotIn('proxy_set_header Idempotency-Key $http_', text)
            for header, variable, total in (
                    ('X-Stainless-Retry-Count', 'x_stainless_retry_count', 110),
                    ('Idempotency-Key', 'idempotency_key', 15)):
                rules = re.findall(r'"~(.*?)" \$http_' + variable + ';', text)
                self.assertEqual(len(rules), total)
                # Exercise the actual generated expressions, including negative
                # method/route pairs and raw query suffixes.
                def matches(method, path):
                    return sum(bool(re.fullmatch(rule, method+':'+path)) for rule in rules)

                for filename in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
                    paths = json.loads((g.API_CONTRACT.parent/filename).read_bytes())['paths']
                    declared = 0
                    for template, operations in paths.items():
                        path = re.sub(r'\{(\w+)\}', lambda m: {
                            'session_id': 'agent_session_1', 'eval_id': 'eval_one',
                            'environment_id': 'environment_a', 'artifact_id': 'artifact_1',
                            'agent_id': 'agent_a', 'automation_id': 'automation_a',
                            'environment_template_id': 'environment_template_a',
                            'vault_id': 'vault_a', 'credential_id': 'cred_a',
                            'assistant_id': 'asst_a',
                            'thread_id': 'cthr_a' if template.startswith('/v1/chatkit/') else 'thread_a',
                            'message_id': 'msg_a', 'webhook_endpoint_id': 'whe_a',
                            'run_id': 'evalrun_one' if template.startswith('/v1/evals/') else 'run_one',
                            'completion_id': 'chatcmpl-a', 'skill_id': 'skill_a',
                            'container_id': 'cntr_a', 'version': '1',
                            'file_id': 'cfile_a' if template.startswith('/v1/containers/') else 'file_a',
                        }.get(m[1], 'obj_1'), template)
                        for method, op in operations.items():
                            if method not in ('get', 'post', 'delete', 'put', 'patch'):
                                continue
                            params = [v for v in op.get('parameters', [])
                                      if v.get('in') == 'header' and v['name'] == header]
                            self.assertLessEqual(len(params), 1)
                            declared += len(params)
                            for suffix in ('', '?q4t_replay_only=true'):
                                expected = (len(params) if not suffix or
                                            path != '/v1/agents/environments' else 0)
                                self.assertEqual(matches(method.upper(), path+suffix), expected,
                                                 (filename, method, path+suffix, header))
                            if header == 'X-Stainless-Retry-Count' and params:
                                self.assertFalse(params[0]['required'])
                                self.assertEqual(params[0]['schema'], dict(
                                    type='integer', minimum=0, maximum=4294967295))
                                self.assertEqual(op['responses']['409']['headers']
                                                 ['X-Should-Retry']['schema']['enum'], ['false'])
                    self.assertEqual(declared, total)
                for suffix in ('agents/sessions/agent_session_/events',
                               'chat/completions/../files', 'uploads//parts',
                               'uploads/a%2fb/parts', 'uploads/'+'a'*129+'/parts',
                               'evals/eval_/runs', 'files#anything'):
                    self.assertEqual(matches('POST', '/v1/'+suffix), 0)

    def test_control_and_data_have_separate_complete_bounds(self):
        text=g.render(self.p,self.folder)
        self.assertIn('limit_conn all_data 8;',text)
        self.assertIn('limit_conn all_control 8;',text)
        self.assertIn('proxy_next_upstream off;',text)
        self.assertIn('proxy_pass_request_headers off;',text)
        forwarded = [line.strip() for line in text.splitlines()
                     if line.strip().startswith('proxy_set_header Authorization')]
        self.assertEqual(forwarded, ['proxy_set_header Authorization $q4t_upstream_credential;'])
        self.assertIn('map "$request_method:$request_uri" $q4t_realtime_issuer {\n'
                      '    default "";\n    "POST:/v1/realtime/client_secrets" '
                      '"Q4T-Issuer $q4t_issuer_digest";\n    "POST:/v1/realtime/translations/client_secrets" "Q4T-Issuer $q4t_issuer_digest";\n    "POST:/v1/realtime/transcription_sessions" '
                      '"Q4T-Issuer $q4t_issuer_digest";\n    "POST:/v1/realtime/sessions" '
                      '"Q4T-Issuer $q4t_issuer_digest";\n  }', text)
        self.assertNotIn('$request_body',text)
        self.assertNotIn('location /metrics',text)
        self.assertIn('"~^POST:/v1/completions$" data;', text)
        self.assertIn('"~^POST:/v1/moderations$" data;', text)
        self.assertIn('"~^POST:/v1/embeddings$" data;', text)
        self.assertIn('"~^GET:/v1/models/[^?#]+$" control;', text)
        self.assertIn('"~^GET:/v1/chatkit/sessions/cksess_[A-Za-z0-9_-]{1,121}/status'
                      '(?:[?][^#]*)?$" control;', text)
        self.assertIn('"~^DELETE:/v1/models/[^?#]+$" control;', text)
        runs = '/v1/evals/eval_[A-Za-z0-9_-]{1,123}/runs'
        detail = runs + '/evalrun_[A-Za-z0-9_-]{1,120}'
        for path, lane in [(runs, 'data'), (detail, 'control'), (detail + '/cancel', 'control')]:
            self.assertIn(f'"~^POST:{path}(?:[?][^#]*)?$" {lane};', text)
        with self.assertRaises(ValueError):g.policy(dict(self.p,global_inflight=1))

    def test_backend_identity_requires_ready_pinned_loopback(self):
        from tools.serve_service import service,package,supervisor
        from tools.serve_ops import identity
        owner=dict(pid=999,start_ticks=123,boot_id='fixture')
        status=dict(controller_live=True,state='READY',worker=dict(backend=owner))
        control=dict(package='fixture',manifest_sha256='a'*64)
        manifest=dict(settings=dict(port=18124),files={'q4t':'b'*64})
        with mock.patch.object(service,'status',return_value=status), \
             mock.patch.object(package,'read',return_value=control), \
             mock.patch.object(package,'verify',return_value=manifest), \
             mock.patch.object(supervisor,'process_identity',return_value=owner), \
             mock.patch.object(identity,'process') as observe:
            observe.return_value=dict(listener_scope='wildcard',executable_sha256='b'*64,
                                      listener_inode=123)
            with self.assertRaisesRegex(ValueError,'loopback'):
                g.check_backend(self.folder,dict(policy=dict(upstream_port=18124)))
            observe.return_value['listener_scope']='loopback'
            self.assertEqual(g.check_backend(self.folder,dict(policy=dict(upstream_port=18124)))['backend'],owner)
            status['state']='STOPPED'
            with self.assertRaisesRegex(ValueError,'READY'):
                g.check_backend(self.folder,dict(policy=dict(upstream_port=18124)))


class WriteHeaderRoutes(unittest.TestCase):
    """Check the real request received by the CPU peer on both entrypoints."""

    def check_forwarding(self, *, ingress=None, nginx=None):
        from tools.serve_recovery import test_gateway_nginx as peer
        fixture = peer.NginxTests()
        fixture.setUpClass()
        self.addCleanup(fixture.tearDownClass)
        with mock.patch.object(peer, 'NGINX', nginx):
            stack = fixture.stack = peer.Stack(fixture.output, native_ingress=ingress)
        self.addCleanup(fixture.tearDown)
        fixture.ready()
        root = '/v1/agents/sessions'
        session = root+'/agent_session_1'
        events = session+'/events'
        count, key = 'X-Stainless-Retry-Count', 'Idempotency-Key'
        both = {count: ['2'], key: ['event-once']}
        retry = {count: ['2']}
        conv = '/v1/conversations/conv_a'
        chat = '/v1/chat/completions/chatcmpl-a'
        received = []

        class Capture(stack.servers[0].RequestHandlerClass):
            def application(self, method):
                received.append({k: self.headers.get_all(k) for k in (count, key)
                                 if k in self.headers})
                super().application(method)

        for server in stack.servers:
            server.RequestHandlerClass = Capture
        # Browser writes require a session ticket even in the CPU peer.
        issuer = hashlib.sha256(b'A'*40).hexdigest()
        ticket = 'cksec_q4t1.alpha.'+str(int(time.time())+120)+'.'+'a'*64
        signed = ('q4t.realtime.client_secret.v1/'+issuer+'/'+ticket).encode()
        ticket += '.'+base64.urlsafe_b64encode(hmac.digest(b'e'*64, signed, 'sha256')).decode().rstrip('=')
        for method, path, expected in (
                ('POST', root, retry),
                ('POST', session, retry),
                ('POST', events, both),
                ('POST', '/v1/agents/environments', both),
                ('POST', '/v1/agents/environments/environment_a/files', retry),
                ('DELETE', session, retry),
                ('DELETE', session+'/artifacts/artifact_a', retry),
                ('GET', session+'/artifacts/artifact_a', {}),
                ('GET', '/v1/agents/environments/environment_a/files', {}),
                ('POST', '/v1/agents/automations/automation_a/invocations', retry),
                ('DELETE', '/v1/agents/automations/automation_a', retry),
                ('POST', '/v1/vaults/vault_a/credentials/cred_a', retry),
                ('POST', '/v1/webhook_endpoints/whe_a/rotate_secret', retry),
                ('POST', '/v1/prompts/prompt_a/versions', retry),
                ('POST', '/v1/threads/thread_a/runs/run_a/submit_tool_outputs', retry),
                ('POST', '/v1/threads/thread_a/runs/run_a/cancel', {}),
                ('DELETE', '/v1/assistants/asst_a', retry),
                ('POST', '/v1/chatkit', retry),
                ('POST', '/v1/chatkit/attachments', retry),
                ('POST', '/v1/chatkit/sessions', retry),
                ('DELETE', '/v1/chatkit/threads/cthr_a', retry),
                ('POST', '/v1/chatkit/sessions/cksess_a/cancel', {}),
                ('POST', '/v1/live/sessions/live_a/fork', retry),
                ('POST', '/v1/realtime/client_secrets', retry),
                ('POST', '/v1/realtime/calls/rtc_a/refer', retry),
                ('DELETE', '/v1/realtime/traces/trace_a', retry),
                ('POST', '/v1/audio/voice_consents/cons_a', retry),
                ('DELETE', '/v1/audio/voices/voice_a', retry),
                ('DELETE', '/v1/evals/eval_one/runs/evalrun_a', retry),
                ('POST', '/v1/evals/eval_one/runs/evalrun_a', {}),
                ('DELETE', '/v1/responses/resp_a?beta=true', retry),
                ('POST', '/v1/responses/resp_a/cancel', {}),
                ('POST', '/v1/skills', retry),
                ('POST', '/v1/skills/skill_a', retry),
                ('POST', '/v1/skills/skill_a/versions', retry),
                ('DELETE', '/v1/skills/skill_a/versions/1', retry),
                ('DELETE', '/v1/skills/skill_a', retry),
                ('POST', '/v1/containers', retry),
                ('POST', '/v1/containers/cntr_a/files', retry),
                ('DELETE', '/v1/containers/cntr_a/files/cfile_a', retry),
                ('DELETE', '/v1/containers/cntr_a', retry),
                ('DELETE', '/v1/files/file_a', retry),
                ('GET', '/v1/files/file_a', {}),
                ('POST', '/v1/vector_stores', retry),
                ('POST', '/v1/vector_stores/vs_a/files/file_a', retry),
                ('DELETE', '/v1/vector_stores/vs_a/files/file_a', retry),
                ('POST', '/v1/vector_stores/vs_a/file_batches', retry),
                ('POST', '/v1/vector_stores/vs_a/file_batches/b_a/cancel', {}),
                ('POST', '/v1/vector_stores/vs_a/search', {}),
                ('POST', '/v1/batches', both),
                ('POST', '/v1/evals', both),
                ('POST', '/v1/evals/eval_one', both),
                ('POST', '/v1/evals/eval_one/runs', both),
                ('POST', '/v1/files?q4t_replay_only=true', both),
                ('POST', '/v1/uploads?q4t_replay_only=true', both),
                ('POST', '/v1/uploads/upload_a/parts?q4t_replay_only=true', both),
                ('DELETE', chat+'?q4t_history_id=source', retry),
                ('DELETE', conv, retry),
                ('DELETE', conv+'/items/item_a', retry),
                ('POST', '/v1/batches/batch_a/cancel', {}),
                ('POST', '/v1/uploads/upload_a/complete', {}),
                ('GET', session, {}),
                ('GET', session+'/items', {})):
            with self.subTest(method=method, path=path):
                received.clear()
                fields = {count: '2', key: 'event-once'}
                body = b'{}' if method == 'POST' else None
                browser = path in ('/v1/chatkit', '/v1/chatkit/attachments')
                if path.startswith(('/v1/agents/', '/v1/vaults/')):
                    fields['OpenAI-Beta'] = 'agents=v1'
                elif path.startswith(('/v1/threads/', '/v1/assistants/')):
                    fields['OpenAI-Beta'] = 'assistants=v2'
                elif not browser and path.startswith('/v1/chatkit/'):
                    fields['OpenAI-Beta'] = 'chatkit_beta=v1'
                if path.split('?')[0] in ('/v1/files', '/v1/chatkit/attachments') or '/parts?' in path:
                    fields['Content-Type'] = 'multipart/form-data; boundary=sample'
                    body = (b'--sample\r\nContent-Disposition: form-data; name="file"; '
                            b'filename="fixture.txt"\r\n\r\nfixture\r\n--sample--\r\n')
                # Keep this header test below the control lane's 10 r/s.
                if any(verb == method and lane == 'control' and
                       re.fullmatch(g.route_pattern(template), path.split('?')[0])
                       for verb, template, lane in g.APPLICATION_ROUTES):
                    time.sleep(0.11)
                status, _, _ = stack.request(body, key=ticket if browser else 'A'*40,
                                             path=path, method=method, extra=fields)
                self.assertEqual(status, 200)
                row = stack.application_requests[-1]
                self.assertEqual(row['path'], path)
                if path.startswith('/v1/agents/'):
                    self.assertEqual(row['openai_beta'], 'agents=v1')
                self.assertEqual(received, [expected])

    @unittest.skipUnless(os.environ.get('Q4T_INGRESS'), 'requires a built q4t-ingress')
    def test_native_write_headers(self):
        self.check_forwarding(ingress=Path(os.environ['Q4T_INGRESS']).resolve(strict=True))

    def test_nginx_write_headers(self):
        self.check_forwarding(nginx=optional_nginx_binary())


if __name__=='__main__':unittest.main()
