"""Regression checks for the wire declarations consumed by browser clients."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

DOCS = Path(__file__).resolve().parents[2] / 'docs'


class BrowserOutputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads((DOCS / 'serve-openapi-bundle-v1.json').read_bytes())
        cls.operation = cls.spec['paths']['/v1/chatkit']['post']
        cls.media = cls.operation['responses']['200']['content']
        cls.results = cls.operation['x-q4t-result-by-request-type']
        cls.events = cls.operation['x-q4t-event-by-request-type']

    def valid(self, declaration, value):
        return Draft202012Validator(dict(declaration, components=self.spec['components']),
                                    format_checker=Draft202012Validator.FORMAT_CHECKER).is_valid(value)

    def test_all_requests_select_their_response_media(self):
        types = self.spec['components']['schemas']['serve-application-v1.schema.json']['$defs']
        names = types['chatkit_client_request']['properties']['type']['enum']
        self.assertEqual(set(names), self.results.keys() | self.events.keys())
        self.assertFalse(self.results.keys() & self.events.keys())
        self.assertEqual((len(self.results), len(self.events)), (10, 6))
        self.assertTrue(all(ref == self.media['text/event-stream']['x-q4t-event-schema']
                            for ref in self.events.values()))

    def test_request_params_and_metadata_for_every_browser_operation(self):
        samples = json.loads((DOCS.parent / 'tests/fixtures/chatkit_browser_requests.json').read_bytes())
        self.assertEqual(samples.keys(), self.results.keys() | self.events.keys())
        declaration = self.operation['requestBody']['content']['application/json']['schema']
        for operation, row in samples.items():
            with self.subTest(operation=operation):
                request = dict(type=operation, params=row['valid'])
                self.assertTrue(self.valid(declaration, request))
                self.assertTrue(self.valid(declaration, dict(request, metadata={'nested': []}, extension=7)))
                self.assertFalse(self.valid(declaration, dict(request, params=row['invalid'])))
                for bad in (None, [], 'unexpected'):
                    self.assertFalse(self.valid(declaration, dict(request, metadata=bad)))

    def test_upload_completion_accepts_file_or_image_with_preview(self):
        document = dict(id='file_a', type='file', name='note.txt', mime_type='text/plain')
        image = dict(id='file_b', type='image', name='picture.png', mime_type='image/png',
                     preview_url='data:image/png;base64,iVBORw0KGgo=')
        for path, verb in [('/v1/chatkit/attachments', 'post'),
                           ('/v1/chatkit/attachments/{session_id}/{file_id}', 'put')]:
            response = self.spec['paths'][path][verb]['responses']['200']['content']
            schema = response['application/json']['schema']
            self.assertTrue(self.valid(schema, document))
            self.assertTrue(self.valid(schema, image))
            self.assertFalse(self.valid(schema, dict(document, type='image')))
            self.assertFalse(self.valid(schema, dict(image, preview_url='https://elsewhere.test/')))
            self.assertFalse(self.valid(schema, dict(image, upload_descriptor={})))

    def test_history_limits_and_internal_item_projection(self):
        request = self.operation['requestBody']['content']['application/json']['schema']
        for operation, params in [('items.list', {'thread_id': 'thread_a'}), ('threads.list', {})]:
            for limit, valid in [(0, True), (101, True), (2**53 - 1, True),
                                 (None, True), (-1, False), (1.5, False)]:
                with self.subTest(operation=operation, limit=limit):
                    body = dict(type=operation, params=dict(params, limit=limit))
                    self.assertEqual(self.valid(request, body), valid)
        for route in ('/v1/chatkit/threads', '/v1/chatkit/threads/{thread_id}/items'):
            params = self.spec['paths'][route]['get']['parameters']
            limit = next(param['schema'] for param in params if param['name'] == 'limit')
            self.assertTrue(self.valid(limit, 100))
            self.assertFalse(self.valid(limit, 101))

        identity = dict(id='row', thread_id='thread_a', created_at='2026-12-01T00:00:00Z')
        ordinary = dict(identity, type='assistant_message', content=[])
        for item, visible in [(ordinary, True),
                              (dict(identity, type='hidden_context_item', content={}), False),
                              (dict(identity, type='sdk_hidden_context', content='fixture'), False)]:
            with self.subTest(item=item['type']):
                page = dict(data=[item], has_more=True, after='row')
                thread = dict(id='thread_a', created_at=identity['created_at'], items=page)
                event = dict(type='thread.item.done', item=item)
                self.assertEqual(self.valid(self.results['items.list'], page), visible)
                self.assertEqual(self.valid(self.results['threads.get_by_id'], thread), visible)
                self.assertEqual(self.valid(self.events['threads.create'], event), visible)

    def test_reservation_and_png_download_have_distinct_contracts(self):
        reservation = self.results['attachments.create']
        upload = dict(url='https://example.test/put', method='PUT',
                      headers={'Authorization': 'Bearer write', 'Content-Type': 'image/png'})
        resource = dict(id='file_image', type='image', name='image.png', mime_type='image/png',
                        upload_descriptor=upload, preview_url='https://example.test/read')
        self.assertTrue(self.valid(reservation, resource))
        self.assertFalse(self.valid(reservation, {k:v for k,v in resource.items() if k!='preview_url'}))
        self.assertTrue(self.valid(reservation, dict(
            {k:v for k,v in resource.items() if k!='preview_url'}, type='file')))
        path = '/v1/chatkit/attachments/{session_id}/{file_id}/preview'
        op = self.spec['paths'][path]['get']
        self.assertEqual(set(op['responses']['200']['content']), {'image/png'})
        self.assertEqual({p['name'] for p in op['parameters']}, {'session_id', 'file_id'})
        self.assertEqual(op['security'], [{'PreviewTicket': []}])
        ticket = self.spec['components']['securitySchemes']['PreviewTicket']
        self.assertEqual((ticket['type'], ticket['in'], ticket['name']), ('apiKey', 'query', 'ticket'))

    def test_json_bodies_are_selected_by_operation(self):
        empty_page = dict(data=[], has_more=False)
        for name in ('threads.list', 'items.list'):
            with self.subTest(operation=name):
                schema = self.results[name]
                self.assertTrue(self.valid(schema, empty_page))
                self.assertTrue(self.valid(schema, dict(empty_page, after=None)))
                self.assertTrue(self.valid(schema, dict(empty_page, has_more=True, after='next')))
                self.assertFalse(self.valid(schema, dict(empty_page, after=42)))
                self.assertFalse(self.valid(schema, dict(empty_page, data=[42])))
                self.assertFalse(self.valid(schema, {'data': []}))
                self.assertFalse(self.valid(schema, {'has_more': False}))
        sync = self.results['threads.sync_custom_action']
        self.assertTrue(self.valid(sync, {'updated_item': None}))
        self.assertFalse(self.valid(sync, {'updated_item': 33}))
        self.assertTrue(self.valid(sync, {}))
        self.assertFalse(self.valid(self.results['threads.get_by_id'],
                                    {'id': 1, 'created_at':'not-a-date'}))
        for name in ('threads.delete', 'items.feedback', 'attachments.delete'):
            self.assertTrue(self.valid(self.results[name], {}))
            self.assertFalse(self.valid(self.results[name], empty_page))

    def test_actions_require_tagged_events(self):
        event = self.events['threads.custom_action']
        good = [dict(type='stream_options', stream_options=dict(allow_cancel=True)),
                dict(type='notice', level='info', message='Saved'),
                dict(type='thread.item.removed', item_id='item_widget')]
        for value in good:
            self.assertTrue(self.valid(event, value), value)
        bad = [{}, {'item':None}, {'text':'missing tag'}, dict(type='thread.item.removed'),
               dict(type='notice', level='unknown', message='Saved'),
               dict(type='stream_options', stream_options=dict(allow_cancel=None))]
        for value in bad:
            self.assertFalse(self.valid(event, value), value)

    def test_recorded_thread_updates_and_pages_validate_without_filling_fields(self):
        receipt = DOCS / 'evidence/serve-chatkit-thread-metadata-20261205/wire.json.gz'
        captures = json.loads(gzip.decompress(receipt.read_bytes()))
        self.assertEqual(set(captures), {'primary', 'light'})
        for role, rows in captures.items():
            self.assertEqual(len(rows), 8)
            for row in rows:
                name = row['operation']
                with self.subTest(role=role, operation=name):
                    body = base64.b64decode(row['base64'], validate=True)
                    self.assertEqual(hashlib.sha256(body).hexdigest(), row['sha256'])
                    if name in self.events:
                        events = [json.loads(line[6:]) for line in body.splitlines()
                                  if line.startswith(b'data: ')]
                        self.assertTrue(events)
                        for event in events:
                            self.assertTrue(self.valid(self.events[name], event), event['type'])
                    else:
                        self.assertTrue(self.valid(self.results[name], json.loads(body)))
