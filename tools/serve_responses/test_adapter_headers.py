"""Headers exposed only by an SDK adapter's request copy must stay stable."""
from importlib.util import find_spec
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tools.serve_responses import stream_client, write_client


def adapter(headers, **options):
    def copy(*, max_retries):
        transport = Mock()
        return SimpleNamespace(request=transport, send_probe=transport,
                               base_url='https://fixture.invalid/v1',
                               default_query={}, _client=SimpleNamespace(),
                               _custom_headers=headers, max_retries=max_retries)
    return SimpleNamespace(with_options=copy, **options)


class AdapterHeaders(unittest.TestCase):
    def check_copy(self, reader, make_view):
        defaults = {'X-Scope': 'first'}
        original = adapter(defaults)
        view = make_view(original)
        defaults.update({'X-Scope': 'later', 'X-New': 'unrelated'})
        self.assertEqual(view._custom_headers, {'X-Scope': 'first'})
        self.assertEqual(make_view(original)._custom_headers, defaults)
        self.assertFalse(hasattr(original, '_custom_headers'))
        self.assertEqual(view.max_retries, 0)
        view.send_probe.assert_not_called()

        # Even an explicitly empty parent mapping overrides copy-time defaults.
        empty = make_view(adapter(defaults, _custom_headers={}))
        self.assertEqual(empty._custom_headers, {})
        for key in ('Idempotency-Key', b'X-Stainless-Retry-Count'):
            shared = {'X-Scope': 'first'}
            view = make_view(adapter(shared))
            shared[key] = 'late'
            with self.assertRaisesRegex(ValueError, 'operation headers'):
                reader._guard_operation_headers(view)
            view.send_probe.assert_not_called()
            self.assertNotIn(key, view._custom_headers)

    def test_batch_and_single_write(self):
        self.check_copy(write_client, write_client._single_request_client)

    def test_responses_recovery(self):
        self.check_copy(stream_client, stream_client._recovery_client)

    @unittest.skipUnless(find_spec('openai'), 'requires an installed OpenAI SDK')
    def test_eval_receipts(self):
        from tools.serve_responses import eval_client
        self.check_copy(eval_client, eval_client._receipt_client)

    def test_late_beta_is_never_used_as_a_response_selector(self):
        for reader, copy in ((write_client, write_client._single_request_client),
                             (stream_client, stream_client._recovery_client)):
            with self.subTest(reader=reader.__name__):
                shared = {}
                view = copy(adapter(shared))
                self.assertTrue(reader._explicit_response_headers(view))
                shared[b'OpenAI-Beta'] = 'assistants=v2'
                self.assertFalse(reader._explicit_response_headers(view))
                self.assertEqual(view._custom_headers, {})
                view.send_probe.assert_not_called()

    @unittest.skipUnless(find_spec('openai'), 'requires an installed OpenAI SDK')
    def test_two_sdk_reads_use_the_same_scope_even_when_the_adapter_changes(self):
        import importlib
        import openai
        from tools.serve_responses import eval_client
        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])

        for make_view, target in ((write_client._single_request_client, '/batches'),
                                  (eval_client._receipt_client, '/evals'),
                                  (stream_client._recovery_client, '/responses')):
            with self.subTest(path=target):
                defaults = {'X-Scope': 'initial'}
                observed = []

                def copy(**options):
                    view = client.with_options(**options)
                    view._custom_headers = defaults
                    return view

                def dispatch(request):
                    self.assertEqual(request.method, 'GET')
                    self.assertEqual(request.url.path, '/v1' + target)
                    observed.append(request.headers['x-scope'])
                    defaults['X-Scope'] = 'later'
                    return http.Response(200, json={'object': 'list', 'data': []})

                transport = openai.DefaultHttpxClient(transport=http.MockTransport(dispatch),
                                                      trust_env=False)
                with openai.OpenAI(api_key='fixture', base_url='https://fixture.invalid/v1',
                                   http_client=transport) as client:
                    view = make_view(SimpleNamespace(with_options=copy))
                    view.get(target, cast_to=object)
                    view.get(target, cast_to=object)
                self.assertEqual(observed, ['initial', 'initial'])
