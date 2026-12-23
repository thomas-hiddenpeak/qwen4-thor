"""Network-free checks of implicit selectors and redirects in both Files readers."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.serve_responses.files_client import _Pages, _file_reader, iter_file_pages, iter_file_pages_async


class FileTargets(unittest.IsolatedAsyncioTestCase):
    async def test_no_implicit_cursor_or_filter(self):
        for base, sdk, http in [('?purpose=evals', {}, {}), ('#x', {}, {}),
                                ('', {'after': 'file_a'}, {}), ('', {}, {'purpose': 'evals'})]:
            with self.subTest(base=base, sdk=sdk, http=http):
                client = Mock()
                reader = client.with_options.return_value
                reader.base_url = 'https://q4t.invalid/prefix/v1' + base
                reader.default_query = sdk
                reader._client.params = http
                with patch.dict('sys.modules', openai=SimpleNamespace(APIStatusError=RuntimeError)):
                    with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                        next(iter_file_pages(client))
                    with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                        await anext(iter_file_pages_async(client))
                reader.files.with_streaming_response.list.assert_not_called()

    def test_explicit_filter_and_cursor_with_redirects_disabled(self):
        reader = Mock()
        client = SimpleNamespace(max_retries=2, _custom_headers={}, with_options=Mock(return_value=reader))
        reader._client.headers = SimpleNamespace(raw=[])
        reader._client.follow_redirects = True
        transport = reader.request
        options = SimpleNamespace(follow_redirects=None)
        transport.side_effect = RuntimeError('redirect')

        def send(**query):
            self.assertEqual(query, dict(order='asc', after='file_1', purpose='evals', limit=2))
            return reader.request(object, options)

        reader.files.with_streaming_response.list.side_effect = send
        with patch.dict('sys.modules', openai=SimpleNamespace(APIStatusError=KeyError)):
            with self.assertRaisesRegex(RuntimeError, 'redirect'):
                next(iter_file_pages(client, limit=2, order='asc', after='file_1', purpose='evals'))
        client.with_options.assert_called_once_with(max_retries=0)
        transport.assert_called_once()
        self.assertIs(options.follow_redirects, False)
        self.assertIs(reader._client.follow_redirects, True)
        self.assertEqual(client.max_retries, 2)

    def test_shared_headers_checked_before_a_later_page_is_built(self):
        defaults = {'x-project': 'first'}
        transport = SimpleNamespace(headers=SimpleNamespace(raw=[]))
        request = Mock()
        reader = SimpleNamespace(_client=transport, _build_request=request, request=Mock(),
                                 files=SimpleNamespace(with_streaming_response='files'))
        client = SimpleNamespace(_custom_headers=defaults, with_options=Mock(return_value=reader))
        self.assertEqual(_file_reader(client), 'files')
        defaults['x-project'] = 'other'
        self.assertEqual(reader._custom_headers, {'x-project': 'first'})
        transport.headers.raw.append((b'x-owner', b'other'))
        with self.assertRaisesRegex(ValueError, 'Shared HTTP headers'):
            reader._build_request(None)
        request.assert_not_called()


class FileTimes(unittest.TestCase):
    @staticmethod
    def page(token):
        row = dict(id='file_b', object='file', purpose='user_data', created_at='TOKEN')
        return json.dumps(dict(object='list', data=[row], first_id=row['id'],
                               last_id=row['id'], has_more=True)).replace('"TOKEN"', token).encode()

    def test_exact_time_is_returned_as_an_integer(self):
        for raw, expected in (('0e-100', 0), ('20e-1', 2), ('1797508564.00', 1797508564),
                              ('9007199254740991.0', 2**53 - 1)):
            with self.subTest(raw=raw):
                pages = _Pages(2, 'asc', 'user_data', 'file_a')
                result, more = pages.accept(self.page(raw))
                stamp = result['data'][0]['created_at']
                self.assertIs(type(stamp), int)
                self.assertEqual(stamp, expected)
                self.assertTrue(more)
                self.assertEqual(pages.query['after'], 'file_b')

    def test_malformed_timestamp_cannot_advance(self):
        for raw in ('1e-400', '-1e-400', '1797508564.000000001', '9007199254740990.9',
                    '9007199254740992', '"2"', 'true', 'null', '1.5', '-1'):
            with self.subTest(raw=raw):
                pages = _Pages(2, 'asc', 'user_data', 'file_a')
                with self.assertRaises(ValueError):
                    pages.accept(self.page(raw))
                self.assertEqual(pages.query['after'], 'file_a')
