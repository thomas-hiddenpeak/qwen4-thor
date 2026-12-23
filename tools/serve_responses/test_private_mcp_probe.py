"""Private MCP review, dispatch and isolation contracts, offline."""
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest import mock

from tools.serve_responses import private_mcp_probe as p


def sha(body):
    return hashlib.sha256(body).hexdigest()


def listing(name):
    return [dict(name=name, inputSchema=dict(type='object'))]


def result(value, read=False):
    return dict(type='result', reply=dict(status=200, code='', commit_unknown=False),
                sessions=0, session=None, result=value, error=None, outcome_unknown=False,
                call_permitted=read)


def denial(status=401):
    return dict(result(None), reply=dict(status=502, code='mcp_http_error',
                value=dict(upstream_status=status), commit_unknown=False))


URI = 'project://private/read'
LIST = result(dict(tools=listing('one')))
A = result(dict(contents=[dict(uri=URI, text='private receipt A')]), True)
B = result(dict(contents=[dict(uri=URI, text='private receipt B')]), True)


class PrivateMcp(unittest.TestCase):
    def setUp(self):
        build = Path(__file__).resolve().parents[2] / 'build'
        build.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=build)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ca = self.write('trust', b'fixture-ca')
        image = self.write('image', b'fixture-image')
        self.target = dict(kind='connector_id', id='connector_googledrive', generation='release',
                           scopes=['client:a', 'client:b'], url='https://private.invalid/mcp')
        self.policy = dict(version=1, targets=[self.target], fetch=dict(
            ca_file=str(self.ca), max_redirects=0, allow_http=False, timeout_ms=1000))
        self.primary = dict(version=1, connector_id=self.target['id'], generation='release',
                            scope='client:a', bearer='fixture-alpha', uri=URI,
                            engine_sha256=sha(image.read_bytes()), ca_sha256=sha(self.ca.read_bytes()),
                            catalog_sha256=p.catalog_digest(listing('one')),
                            record_sha256=sha(b'private receipt A'))
        self.peer = dict(self.primary, scope='client:b', bearer='fixture-beta',
                         record_sha256=sha(b'private receipt B'))
        self.save()
        self.argv = ['--policy', str(self.root/'policy'), '--review', str(self.root/'a'),
                     '--engine', str(image)]
        self.native = self.enterContext(mock.patch.object(p.package, 'mcp_policy_binding'))
        self.exchange = self.enterContext(mock.patch.object(p, 'exchange'))

    def write(self, name, raw):
        path = self.root/name
        path.write_bytes(raw)
        path.chmod(0o600)
        return path

    def save(self):
        raw = json.dumps(self.policy).encode()
        self.write('policy', raw)
        for key, value in (('a', self.primary), ('b', self.peer)):
            self.write(key, json.dumps(dict(value, policy_sha256=sha(raw))).encode())

    def run_case(self, status, replies=(), *, peer=False, offline=False):
        args = self.argv.copy()
        if peer:
            args.extend(['--peer-review', str(self.root/'b')])
        if not offline:
            args.append('--read')
        self.exchange.reset_mock()
        self.exchange.side_effect = replies
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = p.main(args)
        self.assertEqual(err.getvalue(), '')
        self.assertEqual(json.loads(out.getvalue()), dict(status=status, automatic_retry=False))
        self.assertEqual(rc, 0 if status in p.SUCCESS else 1)
        self.assertEqual(self.exchange.call_count, len(replies))
        return [call.args[4:] for call in self.exchange.call_args_list]

    def test_offline_pins_native_policy_without_network(self):
        self.run_case('mcp_binding_checked', peer=True, offline=True)
        self.native.assert_called_once()
        self.assertEqual(self.native.call_args.args[2], (self.root/'policy').read_bytes())

    def test_policy_target_and_scope_must_match(self):
        before = self.target.copy()
        for delta in (dict(transport='provider'), dict(url='http://local/mcp'),
                      dict(generation='other'), dict(id='other'), dict(scopes=['client:b'])):
            self.target.update(before)
            self.target.update(delta)
            self.save()
            self.run_case('preflight_failed')
        self.native.assert_not_called()

    def test_two_approvals_cannot_change_targets_or_share_identity(self):
        initial = self.peer.copy()
        for field in ('uri', 'connector_id', 'generation', 'ca_sha256', 'engine_sha256',
                      'scope', 'bearer', 'record_sha256'):
            self.peer = dict(initial)
            self.peer[field] = (self.primary[field] if field in ('scope', 'bearer', 'record_sha256')
                                else 'x:other' if field == 'uri' else '1' * 64)
            self.save()
            self.run_case('preflight_failed', peer=True)
        self.native.assert_not_called()

    def test_private_files_digest_pins_and_transport_limits(self):
        path = self.root/'a'
        raw = path.read_bytes()
        path.chmod(0o640)
        self.run_case('preflight_failed')
        self.write('a', b'{"scope":"duplicate",' + raw[1:])
        self.run_case('preflight_failed')
        self.write('a', raw)
        self.write('policy', (self.root/'policy').read_bytes() + b' ')
        self.run_case('preflight_failed')
        options = self.policy['fetch']
        for delta in (dict(max_redirects=1), dict(allow_http=True), dict(timeout_ms=10001),
                      dict(timeout_ms=False), dict(ca_file='relative')):
            self.policy['fetch'] = dict(options, **delta)
            self.save()
            self.run_case('preflight_failed')
        self.policy['fetch'] = options
        self.save()
        self.write('trust', b'changed')
        self.run_case('preflight_failed')
        self.write('trust', b'fixture-ca')
        self.write('image', b'changed')
        self.run_case('preflight_failed')
        self.native.assert_not_called()

    def test_native_refusal_is_redacted_and_never_connects(self):
        self.native.side_effect = ValueError('secret in an upstream exception')
        self.run_case('preflight_failed')

    def test_both_anonymous_exchanges_must_reject_before_any_credential(self):
        for invalid in (LIST, denial(302), denial(404), denial(500), denial('401'),
                        dict(denial(), reply=dict(status=502, code='mcp_protocol_error'))):
            for sequence in ([invalid], [denial(), invalid]):
                calls = self.run_case('anonymous_denial_unconfirmed', sequence)
                self.assertTrue(all(token == '' for token, _, _ in calls))

    def test_allowed_dispatches_are_read_only_and_switch_credentials(self):
        blocked = [denial(), denial(403)]
        calls = self.run_case('mcp_tenant_records_matched',
                              blocked + [LIST, A, LIST, B, LIST, A] + blocked, peer=True)
        self.assertEqual(calls, [(token, method, URI)
            for token in ('', 'fixture-alpha', 'fixture-beta', 'fixture-alpha', '')
            for method in ('tools/list', 'resources/read')])
        self.run_case('mcp_record_matched', blocked + [LIST, A] + blocked)

    def test_complete_catalog_is_required_before_read(self):
        self.assertEqual(p.catalog_digest(listing('one') + listing('two')),
                         p.catalog_digest(listing('two') + listing('one')))
        with self.assertRaises(ValueError):
            p.catalog_digest(listing('one') * 2)
        changed = copy.deepcopy(LIST)
        changed['result']['tools'][0]['inputSchema']['required'] = ['secret']
        for invalid in (changed, result(dict(tools=[])), result(dict(tools=listing('other')))):
            self.run_case('catalog_mismatch', [denial(), denial(), invalid])
        self.run_case('catalog_unavailable', [denial(), denial(), dict(LIST, error={'code': -1})])

    def test_uri_body_ambiguity_and_unapproved_content(self):
        item = A['result']['contents'][0]
        for entries in ([], [item] * 2, [dict(item, uri='project://other')],
                        [dict(item, blob='YQ==')]):
            self.run_case('resource_binding_mismatch',
                          [denial(), denial(), LIST, result(dict(contents=entries), True)])
        self.run_case('record_mismatch', [denial(), denial(), LIST, B])
        self.run_case('tenant_record_crossover', [denial(), denial(), LIST, A, LIST, A], peer=True)
        self.run_case('tenant_record_crossover',
                      [denial(), denial(), LIST, A, LIST, B, LIST, B], peer=True)

    def test_no_retry_on_denial_error_or_peer_secret(self):
        prefix = [denial(), denial(), LIST]
        self.run_case('authorized_read_failed', prefix + [denial(403)])
        self.run_case('preflight_failed', prefix + [TimeoutError('fixture-alpha')])
        body = result(dict(contents=[dict(uri=URI, text='fixture-beta')]), True)
        self.run_case('invalid_record', prefix + [body], peer=True)
        self.run_case('final_anonymous_denial_unconfirmed', prefix + [A, denial(), A])

    def test_frame_rejects_unexpected_permission_and_unknown_outcome(self):
        def framed(record):
            data = json.dumps(record).encode()
            return p.records.FRAME.pack(1, 1, len(data)) + data
        prompt = framed(dict(type='before_call'))
        for method, wire in (
                (p.CATALOG, prompt), (p.RESOURCE, prompt * 2), (p.RESOURCE, framed(A)),
                (p.RESOURCE, prompt + framed(dict(A, outcome_unknown=True))),
                (p.CATALOG, framed(dict(LIST, session={'id': 'unreviewed'}))),
                (p.CATALOG, p.records.FRAME.pack(1, 1, (5 << 20) + 1))):
            a, b = socket.socketpair()
            with a, b:
                b.sendall(wire)
                with self.assertRaises(ValueError):
                    p.transfer(a, {'method': method}, time.monotonic() + 1)


if __name__ == '__main__':
    unittest.main()
