"""Contracts for the Batch result index, including the recorded mixed HTTP outcomes."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest

from tools.serve_responses.batch_results import index_batch_results

SOURCE = Path(__file__).resolve().parents[2]/'docs/evidence/serve-batch-business-20261111'


def fixture():
    batch = json.loads((SOURCE/'chat-poll-6.wire').read_bytes())
    request = {k:batch[k] for k in ('input_file_id','endpoint','completion_window')}
    files = []
    for lane, suffix in [('error','_errors.jsonl'), ('output','_output.jsonl')]:
        data = (SOURCE/('chat-'+lane+'.wire')).read_bytes()
        meta = dict(id=batch[lane+'_file_id'],bytes=len(data),object='file',status='processed',
                    created_at=batch['completed_at'],expires_at=batch['completed_at']+2592000,
                    purpose='batch_output',filename=batch['id']+suffix)
        files.append(dict(file=meta,chunks=data))
    return batch,dict(batch_id=batch['id'],request=request,files=files,
                      input_bytes=(SOURCE/'chat-input.jsonl').read_bytes())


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
