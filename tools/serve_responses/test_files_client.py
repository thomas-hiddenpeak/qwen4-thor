"""Network-free checks of implicit selectors and redirects in both Files readers."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.serve_responses.files_client import iter_file_pages, iter_file_pages_async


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
        client = Mock(max_retries=2)
        reader = client.with_options.return_value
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
