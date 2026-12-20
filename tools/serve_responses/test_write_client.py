"""Local contract for direct OpenAI and AsyncOpenAI writes."""
from concurrent.futures import ThreadPoolExecutor
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from tools.serve_responses.write_client import (
    read_cancellation_status, read_cancellation_status_async,
    recover_batch_write, recover_batch_write_async, single_write_client,
)


def options(method='post', path='/containers'):
    return SimpleNamespace(method=method, url=path, max_retries=5, follow_redirects=True)


def client(**extra):
    copy = SimpleNamespace(request=Mock(return_value='answer'), **extra)
    return SimpleNamespace(with_options=Mock(return_value=copy), max_retries=3), copy.request


def response(value):
    return SimpleNamespace(http_response=SimpleNamespace(
        status_code=200, headers={'content-type': 'application/json'}, content=json.dumps(value).encode()))


class CancellationRead(unittest.IsolatedAsyncioTestCase):
    def test_exact_target_and_status_spelling(self):
        for path, kind, fields, identifier, state in (
            ('batches/batch_x', 'batch', {}, 'batch_x', 'cancelling'),
            ('threads/thread_a/runs/run_a', 'thread.run', {'thread_id': 'thread_a'}, 'run_a', 'requires_action'),
            ('evals/eval_a/runs/evalrun_x', 'eval.run', {'eval_id': 'eval_a'}, 'evalrun_x', 'queued'),
            *(('vector_stores/vs_a/file_batches/vsfb_x', name, {'vector_store_id': 'vs_a'}, 'vsfb_x', 'in_progress')
              for name in ('vector_store.file_batch', 'vector_store.files_batch'))):
            target = '/v1/' + path + '/cancel'
            cancelled = 'canceled' if kind == 'eval.run' else 'cancelled'
            row = dict(id=identifier, object=kind, **fields)
            headers = {'OpenAI-Beta': 'assistants=v2'} if kind.startswith(('thread.', 'vector_store.')) else {}
            headers['X-Stainless-Raw-Response'] = 'true'
            for status, group in ((state, 'pending'), (cancelled, 'cancelled'), ('completed', 'other_terminal')):
                get = Mock(return_value=response(dict(row, status=status)))
                source, _ = client(get=get)
                self.assertEqual(read_cancellation_status(source, target),
                                 dict(id=identifier, object=kind, status=status, state=group))
                get.assert_called_once_with('/' + path, cast_to=object,
                                            options=dict(headers=headers, max_retries=0, follow_redirects=False))
                source.with_options.assert_called_once_with(max_retries=0)
            wrong = 'cancelled' if cancelled == 'canceled' else 'canceled'
            for resource in [None, [], dict(row, status=wrong), dict(row, status=True),
                             dict(row, status='completed', id='other'), dict(row, status=state, object='other'),
                             *(dict(row, status=state, **{k: 'other'}) for k in fields)]:
                get = Mock(return_value=response(resource))
                with self.assertRaises(ValueError):
                    read_cancellation_status(client(get=get)[0], target)
                get.assert_called_once()

    async def test_invalid_target_and_extra_query_prevent_read(self):
        get = AsyncMock()
        source, _ = client(get=get)
        for target in (None, '/v1/batches/batch_x', '/v1/batches/batch_x/cancel?beta=true',
                       '/v1/batches/batch_x/cancel\n', '/v1/threads/thread_a/runs/run_%2F/cancel',
                       '/v1/evals/eval_x/runs/run_x/cancel', '/v1/uploads/upload_x/cancel',
                       '/v1/batches/batch_' + 'a' * 123 + '/cancel', 'https://example.invalid/v1/batches/batch_x/cancel'):
            with self.assertRaises(ValueError):
                await read_cancellation_status_async(source, target)
        source.with_options.assert_not_called()
        with self.assertRaises(ValueError):
            await read_cancellation_status_async(client(get=get, default_query={'x': 1})[0],
                                                 '/v1/batches/batch_x/cancel')
        get.assert_not_called()

    async def test_does_not_poll_or_retry(self):
        failure = TimeoutError('unknown')
        get = AsyncMock(side_effect=[response(dict(id='batch_x', object='batch', status='finalizing')), failure])
        source, _ = client(get=get)
        target = '/v1/batches/batch_x/cancel'
        self.assertEqual((await read_cancellation_status_async(source, target))['state'], 'pending')
        get.assert_awaited_once()
        with self.assertRaises(TimeoutError) as exc:
            await read_cancellation_status_async(source, target)
        self.assertIs(exc.exception, failure)
        self.assertEqual(get.await_count, 2)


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

    def test_only_fixed_beta_write_targets_can_embed_queries(self):
        for method, path in [('POST', '/responses'), ('DELETE', '/responses/resp_x'),
                             ('POST', '/responses/compact'), ('POST', '/responses/input_tokens'),
                             ('POST', '/responses/resp_x/cancel')]:
            source, send = client()
            req = options(method, path+'?beta=true')
            single_write_client(source).request(str, req)
            self.assertFalse(req.follow_redirects)
            self.assertEqual(req.max_retries, 0)
            send.assert_called_once()
        for method, path, params in [
                ('DELETE', '/responses', {}), ('PATCH', '/responses', {}),
                ('POST', '/responses/resp_x', {}), ('POST', '/responses/a/cancel', {}),
                ('POST', '/responses/resp_a%2Fb/cancel', {}), ('POST', '/batches', {}),
                ('POST', '/responses?beta=true', {}), ('POST', '/responses', {'beta': 'false'}),
                ('POST', '/responses?beta=false&', {}), ('POST', '/responses#frag', {})]:
            source, send = client()
            req = options(method, path+'?beta=true')
            req.params = params
            with self.assertRaisesRegex(ValueError, 'relative SDK'):
                single_write_client(source).request(str, req)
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


class BatchLookup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.info = dict(header='Idempotency-Key', lookup_field='q4t_replay_only',
                         lookup_value=True, retention_seconds=86400, replay='current_resource',
                         match='same_client_key_target_and_body',
                         missing_receipt='stored_write_outcome_unknown')
        self.caps = dict(batches=dict(endpoint='/v1/batches', creation_receipt=self.info))
        self.request = dict(input_file_id='file_'+'a'*32, endpoint='/v1/responses', completion_window='24h')
        self.initial = dict(self.request, id='batch_'+'b'*32, object='batch', created_at=1, expires_at=86401,
                            status='validating', request_counts=dict(total=0, completed=0, failed=0),
                            errors=None, output_file_id=None, error_file_id=None, metadata=None)

    def lookup(self, reply, request=None):
        post = Mock(return_value=reply)
        source, _ = client(post=post)
        return recover_batch_write(source, request or self.request, key='job', capabilities=self.caps)

    def test_invalid_lookup_never_opens_a_write_view(self):
        source, _ = client()
        for field in self.info:
            caps = dict(batches=dict(self.caps['batches'], creation_receipt=dict(self.info, **{field:None})))
            with self.subTest(field=field), self.assertRaises(ValueError):
                recover_batch_write(source, self.request, key='job', capabilities=caps)
        for key in (None, '', 'a,b', 'a\n', ' ', 'x'*256, '例'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                recover_batch_write(source, self.request, key=key, capabilities=self.caps)
        for delta in (dict(q4t_replay_only=False), dict(extra_body={}), dict(input_file_id='../x'),
                      dict(endpoint='/batches'), dict(completion_window='1h'), dict(metadata={'x':1}),
                      dict(metadata={'a':'x'*513}), dict(metadata={str(i):'' for i in range(17)}),
                      dict(metadata={'\udfff':'x'}), dict(output_expires_after=None),
                      *(dict(output_expires_after=dict(anchor='created_at', seconds=n))
                        for n in (True, 3599, 3600.1, 2592001))):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                recover_batch_write(source, dict(self.request, **delta), key='job', capabilities=self.caps)
        source.with_options.assert_not_called()

    async def test_snapshot_and_caller_owned_options(self):
        metadata = {'📋'*64:'📝'*512}
        expiry = dict(anchor='created_at', seconds=2592000)
        request = dict(self.request, metadata=metadata, output_expires_after=expiry)
        response = dict(self.initial, metadata=metadata.copy())

        async def send(path, **opts):
            self.assertIsNot(opts['body']['metadata'], metadata)
            self.assertIsNot(opts['body']['output_expires_after'], expiry)
            return response

        post = AsyncMock(side_effect=send)
        source, _ = client(post=post)
        reply = await recover_batch_write_async(source, request, key='!'*255, capabilities=self.caps)
        self.assertIs(reply, response)
        post.assert_awaited_once_with('/batches', cast_to=object, body=dict(request, q4t_replay_only=True),
                                     options=dict(headers={'Idempotency-Key':'!'*255}, follow_redirects=False))
        self.assertNotIn('q4t_replay_only', request)

    def test_cancel_during_finalization_and_capacity_failure(self):
        running = dict(self.initial, model='q4t', in_progress_at=2, request_counts=dict(total=1, completed=1, failed=0))
        cancelling = dict(running, status='cancelling', finalizing_at=3, cancelling_at=4)
        self.assertIs(self.lookup(cancelling), cancelling)
        self.assertEqual(self.lookup(dict(cancelling, status='finalizing'))['cancelling_at'], 4)
        err = dict(code='batch_output_capacity_exceeded', line=1, message='full')
        failed = dict(cancelling, status='failed', failed_at=5, errors=dict(object='list', data=[err]))
        self.assertIs(self.lookup(failed), failed)
        for invalid in (dict(self.initial, model=False), dict(self.initial, cancelling_at=2),
                        dict(cancelling, status='completed', completed_at=5, output_file_id='file_'+'c'*32),
                        dict(failed, errors=dict(object='list', data=[dict(err, line=2)])),
                        dict(failed, errors=dict(object='list', data=[dict(err, code='conflict')]))):
            with self.assertRaisesRegex(ValueError, 'Inconsistent'):
                self.lookup(invalid)

    def test_transport_error_preserved_without_a_second_attempt(self):
        failure = TimeoutError('outcome unknown')
        post = Mock(side_effect=failure)
        source, _ = client(post=post)
        with self.assertRaises(TimeoutError) as exc:
            recover_batch_write(source, self.request, key='job', capabilities=self.caps)
        self.assertIs(exc.exception, failure)
        post.assert_called_once()
        source.with_options.assert_called_once()
