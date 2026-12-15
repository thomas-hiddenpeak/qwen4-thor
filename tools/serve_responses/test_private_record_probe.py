"""Offline checks for the private source probe. No network or model."""
import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.serve_responses import private_record_probe as probe


def digest(data):
    return sha256(data).hexdigest()


DENIAL = dict(status=502, code='shell_resource_failed', value=dict(suppress_automatic_retry=True))


class PrivateRecord(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[2] / 'build'
        parent.mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.ca = self.write('ca', b'fixture-ca')
        self.engine = self.write('engine', b'fixture-engine')
        self.policy = dict(version=1, endpoint='https://records.invalid/project',
                           scopes=['client:alice'], fetch=dict(ca_file=str(self.ca),
                           timeout_ms=500, max_redirects=0, allow_http=False))
        self.policy_path = self.write('policy', json.dumps(self.policy).encode())
        self.review = dict(version=1, scope='client:alice', bearer='fixture-secret',
                           record_sha256=digest(b'private-payload'),
                           engine_sha256=digest(self.engine.read_bytes()),
                           ca_sha256=digest(self.ca.read_bytes()),
                           policy_sha256=digest(self.policy_path.read_bytes()))
        self.review_path = self.write('review', json.dumps(self.review).encode())
        self.argv = ['--engine', str(self.engine), '--policy', str(self.policy_path),
                     '--review', str(self.review_path)]
        self.native = self.mock(probe.package, 'shell_network_policy_binding')
        self.reader = self.mock(probe, 'read_once')

    def mock(self, obj, name):
        mocked = patch.object(obj, name)
        self.addCleanup(mocked.stop)
        return mocked.start()

    def write(self, name, data):
        name = self.work / name
        name.write_bytes(data)
        name.chmod(0o600)
        return name

    def run_probe(self, expected, read=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = probe.main(self.argv + (['--read'] if read else []))
        success = ('binding_checked', 'record_matched', 'tenant_bindings_checked',
                   'tenant_records_matched')
        self.assertEqual(code, 0 if expected in success else 1)
        self.assertEqual(json.loads(out.getvalue()), dict(status=expected, automatic_retry=False))
        self.assertEqual(err.getvalue(), '')

    def test_default_is_offline_and_uses_native_policy(self):
        self.run_probe('binding_checked', read=False)
        self.native.assert_called_once()
        self.reader.assert_not_called()

    def pair(self):
        self.policy['scopes'].append('client:bob')
        self.write('policy', json.dumps(self.policy).encode())
        self.review['policy_sha256'] = digest(self.policy_path.read_bytes())
        self.write('review', json.dumps(self.review).encode())
        peer = dict(self.review, scope='client:bob', bearer='second-secret',
                    record_sha256=digest(b'second-payload'))
        path = self.write('peer', json.dumps(peer).encode())
        self.argv += ['--peer-review', str(path)]
        return peer

    def test_two_reviews_are_offline_and_share_one_native_binding(self):
        self.pair()
        self.run_probe('tenant_bindings_checked', read=False)
        self.native.assert_called_once()
        self.reader.assert_not_called()

    def test_peer_cannot_change_target_trust_or_reuse_an_identity(self):
        peer = self.pair()
        for field in ('policy_sha256', 'engine_sha256', 'ca_sha256', 'scope',
                      'bearer', 'record_sha256'):
            value = digest(b'changed') if peer[field] == self.review[field] else self.review[field]
            self.write('peer', json.dumps({**peer, field: value}).encode())
            self.run_probe('preflight_failed')
        for changes in (dict(scope='client:unknown'), dict(scope=None), dict(bearer='a\nb'),
                        dict(endpoint='https://other.invalid/')):
            self.write('peer', json.dumps(dict(peer, **changes)).encode())
            self.run_probe('preflight_failed')
        self.write('peer', json.dumps(peer).encode()).chmod(0o640)
        self.run_probe('preflight_failed')
        self.native.assert_not_called()
        self.reader.assert_not_called()

    def test_paired_reads_check_both_directions_and_final_anonymous_access(self):
        peer = self.pair()
        a = dict(status=200, value='private-payload')
        b = dict(status=200, value='second-payload')
        calls = ['', self.review['bearer'], peer['bearer'], self.review['bearer'], '']
        for replies, state in [
                ([DENIAL, a, b, a, DENIAL], 'tenant_records_matched'),
                ([a], 'anonymous_denial_unconfirmed'),
                ([DENIAL, b], 'tenant_record_crossover'),
                ([DENIAL, a, a], 'tenant_record_crossover'),
                ([DENIAL, a, b, b], 'tenant_record_crossover'),
                ([DENIAL, a, DENIAL], 'authorized_read_failed'),
                ([DENIAL, a, b, a, a], 'final_anonymous_denial_unconfirmed'),
                ([DENIAL, a, b, a, dict(status=502)], 'final_anonymous_denial_unconfirmed'),
                ([DENIAL, dict(status=200, value=peer['bearer'])], 'invalid_record'),
                ([DENIAL, a, dict(status=200, value=self.review['bearer'])], 'invalid_record'),
                ([DENIAL, a, dict(status=200, value='unexpected')], 'record_mismatch')]:
            self.reader.reset_mock()
            self.reader.side_effect = replies
            self.run_probe(state)
            seen = self.reader.call_args_list
            self.assertEqual([c.args[3] for c in seen], calls[:len(replies)])
            for call in seen:
                self.assertEqual(call.args[1:3], (b'fixture-ca', self.policy))

    def test_only_confirmed_anonymous_rejection_allows_one_authenticated_read(self):
        self.reader.side_effect = [DENIAL, dict(status=200, code='', value='private-payload')]
        self.run_probe('record_matched')
        self.assertEqual([a.args[3] for a in self.reader.call_args_list], ['', self.review['bearer']])
        for args in self.reader.call_args_list:
            self.assertEqual(args.args[1:3], (b'fixture-ca', self.policy))

    def test_public_generic_failure_and_nonboolean_do_not_send_bearer(self):
        for result in [dict(status=200, value='private-payload'), dict(status=502, code='shell_resource_failed'),
                       dict(DENIAL, value=dict(suppress_automatic_retry=1)), dict(DENIAL, status=503),
                       dict(DENIAL, code='shell_resource_invalid')]:
            self.reader.reset_mock()
            self.reader.return_value = result
            self.run_probe('anonymous_denial_unconfirmed')
            self.reader.assert_called_once()
            self.assertEqual(self.reader.call_args.args[3], '')

    def test_failed_read_and_secret_echo_are_not_success_or_diagnostics(self):
        for reply, expected in [(DENIAL, 'authorized_read_failed'),
                                (dict(status=200, value='wrong'), 'record_mismatch'),
                                (dict(status=200, value='fixture-secret'), 'invalid_record'),
                                (dict(status=200, value=''), 'invalid_record'),
                                (dict(status=200, value='x' * 65537), 'invalid_record'),
                                (TimeoutError('fixture-secret'), 'preflight_failed')]:
            self.reader.reset_mock()
            self.reader.side_effect = [DENIAL, reply]
            self.run_probe(expected)
            self.assertEqual(self.reader.call_count, 2)

    def test_source_changes_unapproved_scope_and_unknown_fields_fail_before_exec(self):
        for change in [dict(scope='client:bob'), dict(unsafe=True), dict(version=True), dict(bearer=''),
                       dict(bearer='a\nb'), dict(record_sha256='wrong'), dict(bearer='z'*4097)] + [
                           {key:'0'*64} for key in ('engine_sha256','policy_sha256','ca_sha256')]:
            self.write('review', json.dumps(dict(self.review, **change)).encode())
            self.run_probe('preflight_failed')
        self.native.assert_not_called()
        self.reader.assert_not_called()

    def test_policy_never_relaxes_transport_or_timeout(self):
        for delta in (dict(allow_http=True),dict(max_redirects=1),dict(timeout_ms=10001),
                      dict(timeout_ms=0), dict(ca_file='relative')):
            data = json.dumps(dict(self.policy, fetch=dict(self.policy['fetch'], **delta))).encode()
            self.write('policy', data)
            self.write('review', json.dumps(dict(self.review, policy_sha256=digest(data))).encode())
            self.run_probe('preflight_failed')
        self.native.assert_not_called()
        self.reader.assert_not_called()

    def test_private_files_require_original_regular_file_and_unique_keys(self):
        self.review_path.chmod(0o640)
        self.run_probe('preflight_failed')
        self.review_path.chmod(0o600)
        self.review_path.rename(self.work/'original')
        self.review_path.symlink_to('original')
        self.run_probe('preflight_failed')
        self.review_path.unlink()
        self.write('review', b'{"bearer":"duplicated",' + (self.work/'original').read_bytes()[1:])
        self.run_probe('preflight_failed')
        self.native.assert_not_called()
        self.reader.assert_not_called()

    def test_native_refusal_and_invalid_replies_dont_print_untrusted_text(self):
        self.native.side_effect = RuntimeError(self.review['bearer'])
        self.run_probe('preflight_failed')
        self.reader.assert_not_called()
        self.native.side_effect = None
        self.reader.side_effect = ValueError('https://records.invalid/project')
        self.run_probe('preflight_failed')
        self.reader.assert_called_once()

    def test_worker_short_reply_and_deadline(self):
        a,b = socket.socketpair()
        with a,b:
            b.sendall(b'abc')
            self.assertEqual(probe.receive(a, 3, time.monotonic()+1), b'abc')
            with self.assertRaises(BlockingIOError):
                probe.receive(a, 1, time.monotonic()-1)
            b.close()
            with self.assertRaises(ValueError):
                probe.receive(a, 1, time.monotonic()+1)


if __name__ == '__main__':
    unittest.main()
