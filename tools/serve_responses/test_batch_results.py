"""Contracts for the Batch result index, including the recorded mixed HTTP outcomes."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools.serve_responses import batch_results
from tools.serve_responses.batch_results import (
    index_batch_results, read_batch_generation, read_batch_results, read_batch_results_async,
)

SOURCE = Path(__file__).resolve().parents[2]/'docs/evidence/serve-batch-business-20261111'


def fixture(name='chat', poll=6):
    batch = json.loads((SOURCE/f'{name}-poll-{poll}.wire').read_bytes())
    request = {k:batch[k] for k in ('input_file_id','endpoint','completion_window')}
    created = batch[batch['status'] + '_at']
    files = []
    for lane, suffix in [('error','_errors.jsonl'), ('output','_output.jsonl')]:
        if batch[lane+'_file_id'] is None:
            continue
        data = (SOURCE/f'{name}-{lane}.wire').read_bytes()
        meta = dict(id=batch[lane+'_file_id'],bytes=len(data),object='file',status='processed',
                    created_at=created,expires_at=created+2592000,
                    purpose='batch_output',filename=batch['id']+suffix)
        files.append(dict(file=meta,chunks=data))
    return batch,dict(batch_id=batch['id'],request=request,files=files,
                      input_bytes=(SOURCE/f'{name}-input.jsonl').read_bytes())


def ranges(ref, options):
    entry, = (f for f in options['files'] if f['file']['id'] == ref['file_id'])
    start, offset = ref['input_offset'], ref['offset']
    return dict(input_line=options['input_bytes'][start:start + ref['input_bytes']],
                result_line=entry['chunks'][offset:offset + ref['bytes']])


class BatchDownloads(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        batch, options = fixture()
        files = list(reversed(options['files']))
        self.headers = {'x-scope': 'original'}
        def operation(**_):
            self.headers['x-scope'] = 'original'
            return SimpleNamespace(request=lambda: None, _custom_headers=self.headers)
        self.client = SimpleNamespace(with_options=operation)
        self.contents = {v['file']['id']: v['chunks'] for v in files}
        self.snapshot = dict(batch=batch, files=[v['file'] for v in files])
        source = bytearray(options['input_bytes'])
        self.params = dict(request=options['request'], batch_id=batch['id'], input_bytes=source,
                           input_sha256=sha256(source).hexdigest(), max_bytes=sum(map(len, self.contents.values())),
                           file_digests='from_origin')
        self.pins = {k: sha256(v).hexdigest() for k, v in self.contents.items()}

    def transfer(self, client, reader):
        self.headers['x-scope'] = 'other'
        self.assertEqual(client._custom_headers['x-scope'], 'original')
        reader.start(SimpleNamespace(status_code=200, headers={'content-type': 'application/octet-stream'}))
        reader.accept(self.contents[reader.id])
        return reader.finish()

    def test_whole_budget_and_complete_pins_before_any_download(self):
        with patch.object(batch_results, 'read_batch_snapshot', return_value=self.snapshot), \
                patch.object(batch_results, '_download_file') as download:
            for change in (dict(max_bytes=self.params['max_bytes'] - 1), dict(file_digests=None),
                           dict(input_sha256='0' * 64), dict(file_digests={}), dict(max_bytes=True),
                           dict(file_digests=dict(list(self.pins.items())[:1]))):
                with self.assertRaises(ValueError):
                    read_batch_results(self.client, **{**self.params, **change})
            self.snapshot['files'].clear()
            with self.assertRaises(ValueError):
                read_batch_results(self.client, **self.params)
            download.assert_not_called()

    async def test_receipt_from_first_read_can_pin_a_later_async_read(self):
        with patch.object(batch_results, 'read_batch_snapshot', return_value=self.snapshot), \
                patch.object(batch_results, '_download_file', side_effect=self.transfer):
            result = read_batch_results(self.client, **self.params)
        self.assertEqual(result['verification'], 'from_origin')
        self.assertEqual([r['status_code'] for r in result['rows']], [200, 502])
        self.params['file_digests'] = {v['file']['id']: v['sha256'] for v in result['files']}
        self.assertEqual(self.params['file_digests'], self.pins)

        async def lookup(*args, **kwargs):
            self.params['file_digests'].clear()
            self.params['input_bytes'].clear()
            return self.snapshot

        async def read(*args):
            return self.transfer(*args)
        with patch.object(batch_results, 'read_batch_snapshot_async', side_effect=lookup), \
                patch.object(batch_results, '_download_file_async', side_effect=read):
            again = await read_batch_results_async(self.client, **self.params)
        self.assertEqual(again, dict(result, verification='pinned'))

    def test_second_file_is_rechecked_even_when_same_length(self):
        error = self.snapshot['batch']['error_file_id']
        self.contents[error] = self.contents[error].replace(b'chat-1', b'chat-0')
        with patch.object(batch_results, 'read_batch_snapshot', return_value=self.snapshot), \
                patch.object(batch_results, '_download_file', side_effect=self.transfer):
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                read_batch_results(self.client, **self.params)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                read_batch_results(self.client, **dict(self.params, file_digests=self.pins))


class BatchGenerations(unittest.TestCase):
    def test_fractional_logprob_is_not_a_choice_index(self):
        batch, options = fixture()
        options['input_bytes'] = options['input_bytes'].replace(
            b'"temperature":0', b'"temperature":0,"logprobs":true', 1)
        output = options['files'][-1]
        output['chunks'] = output['chunks'].replace(
            b'"logprobs":null', b'"logprobs":{"content":[{"token":"42","logprob":-0.125,'
            b'"bytes":[52,50],"top_logprobs":[]}],"refusal":null}', 1)
        output['file']['bytes'] = len(output['chunks'])
        ref = index_batch_results(batch, **options, bind_inputs=True)[0]
        result = read_batch_generation(ref, **ranges(ref, options))
        self.assertEqual(result.logprobs['content'][0]['logprob'], -0.125)

    def test_cancelled_response_is_not_an_answer(self):
        batch, options = fixture('cancel', 2)
        ref, = index_batch_results(batch, **options, bind_inputs=True)
        self.assertEqual(ref['status_code'], 200)
        self.assertEqual(read_batch_generation(ref, **ranges(ref, options))['status'], 'cancelled')

    def test_chat_and_error_stay_separate(self):
        batch, options = fixture()
        old = index_batch_results(batch, **options)
        first, second = index_batch_results(batch, **options, bind_inputs=True)
        lines = ranges(first, options)
        self.assertNotIn('input_sha256', old[0])
        self.assertEqual(first['input_sha256'], sha256(lines['input_line']).hexdigest())
        self.assertEqual(read_batch_generation(first, **lines).message['content'], '42')
        for ref in (old[0], second):
            with self.assertRaises(ValueError):
                read_batch_generation(ref, **lines)
        for field in lines:
            changed = bytearray(lines[field])
            changed[-2] ^= 1
            with self.assertRaisesRegex(ValueError, 'digest'):
                read_batch_generation(first, **{**lines, field: changed})
        for field in ('custom_id', 'id', 'request_id', 'model', 'endpoint'):
            with self.assertRaises(ValueError):
                read_batch_generation(dict(first, **{field: 'changed'}), **lines)

    def test_response_tool_and_answer_independent_of_chunking(self):
        batch, options = fixture('responses', 27)
        data = options['input_bytes'].rstrip(b'\n')
        options['input_bytes'] = data
        split = dict(options, input_bytes=(data[i:i+1] for i in range(len(data))))
        a, b = index_batch_results(batch, **split, bind_inputs=True)
        self.assertEqual(b['input_offset'] + b['input_bytes'], len(data))
        for ref, kind in ((b, 'message'), (a, 'function_call'), (b, 'message')):
            result = read_batch_generation(ref, **ranges(ref, options))
            self.assertEqual(result['output'][0]['type'], kind)
        with self.assertRaises(ValueError):
            read_batch_generation(a, input_line=ranges(b, options)['input_line'],
                                  result_line=ranges(a, options)['result_line'])

    def test_reindexing_does_not_bypass_semantic_validation(self):
        for name, poll, before, after in [
            ('chat', 6, b'"index":0', b'"index":1'),
            ('chat', 6, b'"index":0', b'"index":1e-400'),
            ('chat', 6, b'"role":"assistant"', b'"role":"tool"'),
            ('responses', 27, b'"name":"read_project_record"', b'"name":"other"'),
            ('responses', 27, b'"arguments":"{', b'"arguments":"!'),
            ('responses', 27, b'docs/MODEL.md', b'docs/OTHER.md'),
            ('responses', 27, b'"body":{', b'"body":{"note":{"status_code":1e-500},'),
            ('responses', 27, b'"body":{', b'"body":{"note":{"completed_at":1e-500},'),
        ]:
            with self.subTest(name=name, mutation=after):
                batch, options = fixture(name, poll)
                output = options['files'][-1]
                self.assertIn(before, output['chunks'])
                output['chunks'] = output['chunks'].replace(before, after, 1)
                output['file']['bytes'] = len(output['chunks'])
                ref = index_batch_results(batch, **options, bind_inputs=True)[0]
                with self.assertRaises(ValueError):
                    read_batch_generation(ref, **ranges(ref, options))

    def test_raw_chat_success_requires_compatible_original_controls(self):
        for controls in (dict(tools=[dict(type="function", function=dict(name="read"))]),
                         dict(tool_choice="auto"), dict(parallel_tool_calls=False)):
            batch, options = fixture()
            rows = [json.loads(line) for line in options['input_bytes'].splitlines()]
            rows[0]['body'].update(parse_response=False, **controls)
            options['input_bytes'] = b''.join((json.dumps(row)+'\n').encode() for row in rows)
            ref = index_batch_results(batch, **options, bind_inputs=True)[0]
            if "tools" in controls:
                reply = read_batch_generation(ref, **ranges(ref, options))
                self.assertEqual(reply.message['content'], '42')
            else:
                with self.assertRaisesRegex(ValueError, 'require parsed messages'):
                    read_batch_generation(ref, **ranges(ref, options))

    def test_chat_incomplete_refused_and_undeclared(self):
        for finish, msg in [
            ('length', {'content': '4'}),
            ('stop', {'content': None, 'refusal': 'declined'}),
            ('tool_calls', {'content': None, 'tool_calls': [dict(
                type='function', id='call_1', function=dict(name='undeclared', arguments='{}'))]}),
        ]:
            batch, options = fixture()
            output = options['files'][-1]
            response = json.loads(output['chunks'])
            choice = response['response']['body']['choices'][0]
            choice['finish_reason'] = finish
            choice['message'].update(msg)
            output['chunks'] = (json.dumps(response) + '\n').encode()
            output['file']['bytes'] = len(output['chunks'])
            ref = index_batch_results(batch, **options, bind_inputs=True)[0]
            if finish == 'tool_calls':
                with self.assertRaisesRegex(ValueError, 'outside request selection'):
                    read_batch_generation(ref, **ranges(ref, options))
            else:
                result = read_batch_generation(ref, **ranges(ref, options))
                self.assertEqual(result.finish_reason, finish)
                self.assertEqual(result.message.get('refusal'), msg.get('refusal'))


class BatchResults(unittest.TestCase):
    def test_chat_echoes_row_alias_even_when_batch_model_is_canonical(self):
        batch, options = fixture()
        canonical = batch['model'].encode()
        options['input_bytes'] = options['input_bytes'].replace(canonical, b'org/test-alias', 1)
        with self.assertRaisesRegex(ValueError, 'wrong response model'):
            index_batch_results(batch, **options)
        entry = options['files'][1]
        entry['chunks'] = entry['chunks'].replace(canonical, b'org/test-alias', 1)
        entry['file']['bytes'] = len(entry['chunks'])
        self.assertEqual(len(index_batch_results(batch, **options)), 2)

    def test_output_ttl_depends_on_each_file_and_the_original_request(self):
        batch, options = fixture()
        options['request']['output_expires_after'] = dict(anchor='created_at', seconds=3600)
        for number, item in enumerate(options['files']):
            with self.assertRaisesRegex(ValueError, 'expiry'):
                index_batch_results(batch, **options)
            file = item['file']
            file['created_at'] -= number
            file['expires_at'] = file['created_at'] + 3600
        self.assertEqual(len(index_batch_results(batch, **options)), 2)

    def test_index_in_original_order_pins_every_byte(self):
        batch, options = fixture()
        original = deepcopy(options)
        rows = index_batch_results(batch, **options)
        self.assertEqual(options, original)
        self.assertEqual([(v['custom_id'],v['status_code']) for v in rows], [('chat-0',200),('chat-1',502)])
        self.assertEqual(rows[1]['error_code'],'structured_output_incomplete')
        for i, row in enumerate(rows):
            data = options['files'][1-i]
            self.assertEqual((row['index'],row['offset'],row['file_id']),(i,0,data['file']['id']))
            self.assertEqual((row['bytes'],row['sha256']),
                             (len(data['chunks']),sha256(data['chunks']).hexdigest()))

    def test_freeze_task_and_files_before_input(self):
        batch, options = fixture()
        source = options['input_bytes']
        expected = index_batch_results(batch, **options)

        def load():
            batch['status'] = 'failed'
            batch['request_counts']['failed'] = 0
            options['files'][1]['file'].clear()
            yield source

        options['input_bytes'] = load()
        self.assertEqual(index_batch_results(batch, **options), expected)

    def test_byte_chunks_can_reuse_storage(self):
        def split(data):
            buf = bytearray(1)
            for value in data:
                buf[0] = value
                yield buf

        batch, options = fixture()
        expected = index_batch_results(batch, **options)
        options['input_bytes'] = split(options['input_bytes'].rstrip(b'\r\n'))
        for f in options['files']:
            f['chunks'] = split(f['chunks'])
        self.assertEqual(index_batch_results(batch, **options), expected)

    def test_bad_last_chunk_never_completes(self):
        batch, options = fixture()
        target = options['files'][1]

        def broken(raw):
            yield raw
            raise OSError('download interrupted')

        target['chunks'] = broken(target['chunks'])
        with self.assertRaisesRegex(OSError, 'download interrupted'):
            index_batch_results(batch, **options)

    def test_no_partial_indexes(self):
        for key in ('request','id','filename','bytes','count','missing','duplicate','error','end','input'):
            batch, options = fixture()
            files = options['files']
            if key == 'request':
                options['request']['input_file_id'] = 'other'
            elif key == 'id':
                options['batch_id'] = 'batch_'+'0'*32
            elif key == 'filename':
                files[1]['file']['filename'] = files[0]['file']['filename']
            elif key == 'bytes':
                files[0]['file']['bytes'] += 1
            elif key == 'count':
                batch['request_counts']['total'] += 1
            elif key == 'missing':
                files.pop()
            elif key == 'duplicate':
                files[0] = files[1]
            elif key == 'error':
                files[0]['chunks'] = files[0]['chunks'].replace(b'502', b'200', 1)
            elif key == 'end':
                files[1]['chunks'] = files[1]['chunks'][:-1]+b' '
            else:
                options['input_bytes'] = options['input_bytes'].replace(b'chat-1', b'chat-0')
            with self.subTest(key=key), self.assertRaises(ValueError):
                index_batch_results(batch, **options)
