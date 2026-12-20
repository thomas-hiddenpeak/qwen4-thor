"""Single-request vector search and pre-handoff checks."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from tools.serve_responses.vector_search import search_vector_store_once, search_vector_store_once_async
from tools.serve_responses.stream_client import prepare_vector_search


def hit(file='file_a', score=0.5, attributes=None):
    return dict(file_id=file, filename='notes', score=score, attributes=attributes,
                content=[dict(type='text',text='Evidence')])


def page(*rows, query=('project',), **extra):
    return json.dumps(dict(dict(object='vector_store.search_results.page', search_query=list(query),
                               data=list(rows), has_more=False, next_page=None), **extra))


def reply(raw):
    return SimpleNamespace(http_response=SimpleNamespace(
        status_code=200, headers={'content-type':'application/json'}, content=raw.encode()))


def client(post):
    scoped = SimpleNamespace(request=Mock(), post=post, get=Mock())
    return SimpleNamespace(with_options=Mock(return_value=scoped))


class VectorSearch(unittest.IsolatedAsyncioTestCase):
    def test_exact_store_without_page_iteration(self):
        raw = page(hit(),hit(score=0.4))
        post = Mock(return_value=reply(raw))
        request = dict(query='project')
        value = search_vector_store_once(client(post), 'vs_a', request)
        self.assertEqual(value, json.loads(raw))
        post.assert_called_once_with('/vector_stores/vs_a/search', body=request, cast_to=object,
                                     options={'headers':{'X-Stainless-Raw-Response':'true'}})

    async def test_invalid_request_never_reaches_transport(self):
        source = client(AsyncMock())
        for spec in [dict(query=''), dict(query=['a']*17), dict(query='中'*21846), dict(query=['x',None]),
                     dict(query='x', ranking_options=dict(ranker='invalid')), dict(query='x',max_num_results=51),
                     dict(query='x', rewrite_query=None), dict(query='x',filters=dict(key='n')),
                     dict(query='x', ranking_options=dict(score_threshold=True)), dict(query='x',after='x')]:
            with self.assertRaises(ValueError):
                await search_vector_store_once_async(source, 'vs_a', spec)
        for name in ('vs_', 'vs_a?beta=true', 'vs_a/search', 'vs_'+'a'*126, 'vs_x\n'):
            with self.assertRaises(ValueError):
                search_vector_store_once(source, name, dict(query='x'))
        source.with_options.assert_not_called()

    async def test_unknown_stops_without_a_second_request(self):
        post = AsyncMock(side_effect=[reply(page()), TimeoutError('lost'), reply(page(hit(),has_more=True))])
        source = client(post)
        async def call():
            return await search_vector_store_once_async(source, 'vs_a', dict(query='project'))
        self.assertEqual((await call())['data'], [])
        with self.assertRaises(TimeoutError):
            await call()
        with self.assertRaises(ValueError):
            await call()
        self.assertEqual(post.await_count, 3)
        source.with_options.return_value.get.assert_not_called()

    def test_filter_and_query_plan_are_frozen(self):
        f = dict(type='in', key='revision', value=[628])
        args = dict(query=['project'], filters=f)
        read = prepare_vector_search(args)
        f['value'][0] = 999
        args['query'][0] = 'other'
        read(page(hit(attributes={'revision':628})))
        for bad in (page(hit()), page(hit(attributes={'revision':999})), page(hit(attributes={'revision':True})),
                    page(query=['other']),page(next_page='x'),page(has_more=0)):
            with self.assertRaises(ValueError):
                read(bad)

    def test_score_and_attribute_precision(self):
        read = prepare_vector_search(dict(query='project', ranking_options=dict(score_threshold=0.4)))
        raw = page(hit(score=0.4,attributes={'score':0.4}))
        read(raw.replace('0.4','0.40000000000000002',1))
        for bad in (raw.replace('0.4','0.40000000000000002'), raw.replace('0.4','0.39999999999999999',1),
                    page(hit(score=0)), page(hit(score=True)), page(hit(score=0.4),hit(score=0.5)),
                    page(hit('file_b'),hit()), page(hit(attributes={'n':1}),hit(attributes={'n':True}))):
            with self.assertRaises(ValueError):
                read(bad)

    def test_rewrite_and_utf8_limits(self):
        read = prepare_vector_search(dict(query=['a','b'], rewrite_query=True))
        read(page(query=['b','a']))
        for invalid in (['a'], ['a',''], ['a','x'*65536]):
            with self.assertRaises(ValueError):
                read(page(query=invalid))
        prepare_vector_search(dict(query=['x'*65535,'a']))(page(query=['x'*65535,'a']))

    def test_exact_integer_attributes(self):
        for n in (9007199254740993, 1000000000000000100):
            read = prepare_vector_search(dict(query='project', filters=dict(key='revision', value=n)))
            row = read(page(hit(attributes={'revision':n})))['data'][0]
            self.assertIs(type(row['attributes']['revision']), int)
            self.assertEqual(row['attributes']['revision'], n)
            with self.assertRaises(ValueError):
                read(page(hit(attributes={'revision':int(float(n))})))

    def test_filter_number_bytes(self):
        for op, value, limit in [('eq', 1, 65471), ('lt', 1e-6, 65467), ('in', [10], 32703), ('nin', [10], 32703)]:
            filters = dict(type=op, key='x'*limit, value=value)
            prepare_vector_search(dict(query='project', filters=filters))
            filters['key'] += 'x'
            with self.assertRaises(ValueError):
                prepare_vector_search(dict(query='project', filters=filters))

    def test_rank_includes_query_chunk_digest_and_exact_metadata(self):
        read = prepare_vector_search(dict(query='project'))
        row = hit(attributes={'n':628.0})
        remaining = (16 << 20) - (7 + 6 + 5 + 64 + 1 + 64 + 5)
        row['content'][0]['text'] = 'x' * remaining
        raw = page(row)
        read(raw)
        with self.assertRaises(ValueError):
            read(raw.replace('628.0', '628.00'))
