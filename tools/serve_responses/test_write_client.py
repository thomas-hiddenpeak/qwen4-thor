"""Local contract for direct OpenAI and AsyncOpenAI writes."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tools.serve_responses.write_client import single_write_client


def options(method='post', path='/containers'):
    return SimpleNamespace(method=method, url=path, max_retries=5, follow_redirects=True)


def client(**extra):
    copy = SimpleNamespace(request=Mock(return_value='answer'), **extra)
    return SimpleNamespace(with_options=Mock(return_value=copy), max_retries=3), copy.request


class SingleWrite(unittest.TestCase):
    def test_overrides_do_not_reenable_redirects_or_retries(self):
        for method in ('POST', 'delete', 'PUT', 'patch'):
            with self.subTest(method=method):
                source, send = client()
                call = single_write_client(source)
                req = options(method)
                self.assertEqual(call.request(str, req, stream=True), 'answer')
                send.assert_called_once_with(str, req, stream=True)
                self.assertEqual(req.max_retries, 0)
                self.assertIs(req.follow_redirects, False)
                source.with_options.assert_called_once_with(max_retries=0)
                self.assertEqual(source.max_retries, 3)

    def test_concurrent_calls_reserve_only_one_attempt(self):
        source, send = client()
        call = single_write_client(source)

        def submit(_):
            try:
                return call.request(str, options())
            except ValueError as exc:
                self.assertIn('already used', str(exc))
                return None

        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(list(workers.map(submit, range(12))).count('answer'), 1)
        send.assert_called_once()

    def test_a_lost_reply_consumes_the_view(self):
        source, send = client()
        send.side_effect = TimeoutError('lost')
        call = single_write_client(source)
        with self.assertRaises(TimeoutError):
            call.request(str, options())
        with self.assertRaisesRegex(ValueError, 'already used'):
            call.request(str, options())
        send.assert_called_once()

    def test_query_from_base_sdk_or_transport_is_rejected(self):
        for kwargs in [dict(base_url='https://q4t.invalid/v1#frag'),
                       dict(base_url='https://q4t.invalid/v1?extra=1'),
                       dict(default_query={'extra':'1'}),
                       dict(_client=SimpleNamespace(params={'extra':'1'}))]:
            source, send = client(**kwargs)
            with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                single_write_client(source)
            send.assert_not_called()

    def test_no_read_retarget_or_unsupported_transport(self):
        for req in [options('GET'), options(path='https://other.invalid/'),
                    options(path='//other.invalid'), options(path='/x?arg=1'),
                    options(path='/x#id'), options(path='/x\\y'),
                    SimpleNamespace(method='post', url='/x', max_retries=2),
                    SimpleNamespace(method='post', url='/x', follow_redirects=True)]:
            source, send = client()
            with self.assertRaises(ValueError):
                single_write_client(source).request(str, req)
            send.assert_not_called()

    def test_copy_would_drop_the_guard(self):
        source, send = client()
        view = single_write_client(source)
        for clone in (view.copy, view.with_options):
            with self.assertRaisesRegex(ValueError, 'Configure options'):
                clone(max_retries=2)
        with self.assertRaisesRegex(ValueError, 'Configure options'):
            single_write_client(view)
        send.assert_not_called()

    def test_refuse_a_shared_client(self):
        source, send = client()
        source.with_options.return_value = source
        source.request = send
        with self.assertRaisesRegex(ValueError, 'private SDK'):
            single_write_client(source)
        self.assertIs(source.request, send)
