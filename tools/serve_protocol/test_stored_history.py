"""Chat history projected through stored pages in the public wire definitions."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator, ValidationError

from tools.serve_chat_storage.build_contract import definitions
from tools.serve_chat_storage.python_client import stored_messages_validator
from tools.serve_protocol.build_contract import ROOT, sync_stored_chat
from tools.serve_protocol.check_contract import Validator

DOCS = ROOT / 'docs'
PAGES = DOCS / 'evidence/serve-chat-mixed-history-20261212'
ENDPOINT = '/v1/chat/completions/{completion_id}/messages'


class StoredMessageProjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trace = PAGES / 'http.json.gz'
        proof = json.loads((PAGES / 'change-validation.json').read_bytes())
        digest = proof['artifacts'][str(trace.relative_to(ROOT))]
        if hashlib.sha256(trace.read_bytes()).hexdigest() != digest:
            raise ValueError('unexpected stored history fixture')
        wire = json.loads(gzip.decompress(trace.read_bytes()))
        cls.completions = [json.loads(row['body']) for row in wire[:2]]
        cls.first, cls.last = [json.loads(row['body']) for row in wire[3:5]]
        cls.document = json.loads((DOCS / 'serve-application-v1.schema.json').read_bytes())
        bundle = json.loads((DOCS / 'serve-openapi-bundle-v1.json').read_bytes())
        response = bundle['paths'][ENDPOINT]['get']['responses']['200']
        cls.validators = {
            'application': Draft202012Validator(dict(cls.document, **{
                '$ref': '#/$defs/stored_chat_messages'})),
            'OpenAPI': Draft202012Validator(dict(components=bundle['components'],
                allOf=[response['content']['application/json']['schema']]))}
        cls.companions = {name: Validator(v.schema) for name, v in cls.validators.items()}
        helper = stored_messages_validator()
        cls.companions['Python SDK helper'] = helper
        cls.validators['Python SDK helper'] = Draft202012Validator(helper.schema)

    def test_message_page_cursors_and_duplicate_ids(self):
        first, last = self.first['data']
        empty = dict(self.first, data=[], first_id=None, last_id=None, has_more=False)
        for name, check in self.companions.items():
            with self.subTest(route=name):
                check.validate(empty)
                check.validate(dict(self.first, data=[last, first],
                                    first_id=last['id'], last_id=first['id']))
                for page, expected in (
                    (dict(empty, has_more=True), ['has_more']),
                    (dict(empty, first_id=first['id']), ['first_id']),
                    (dict(empty, last_id=last['id']), ['last_id']),
                    (dict(self.first, first_id=None), ['first_id']),
                    (dict(self.first, last_id=first['id']), ['last_id']),
                    (dict(self.first, data=[first, last, dict(first, id=last['id'])]), ['data', 2, 'id']),
                ):
                    with self.assertRaises(ValidationError) as caught:
                        check.validate(page)
                    self.assertEqual(list(caught.exception.absolute_path), expected)
                # Malformed row identities belong to the ordinary schema.
                self.assertFalse(check.is_valid(dict(self.first, data=[dict(first, id=[])])))

    def test_completion_page_links_use_visible_order(self):
        bundle = json.loads((DOCS/'serve-openapi-bundle-v1.json').read_bytes())
        response = bundle['paths']['/v1/chat/completions']['get']['responses']['200']
        first, last = self.completions
        page = dict(object='list', data=self.completions, first_id=first['id'],
                    last_id=last['id'], has_more=True)
        for check in (Validator(dict(self.document, **{'$ref': '#/$defs/stored_chat_list'})),
                      Validator(dict(components=bundle['components'],
                                     allOf=[response['content']['application/json']['schema']]))):
            check.validate(page)
            check.validate(dict(page, data=[last, first], first_id=last['id'], last_id=first['id']))
            self.assertFalse(check.is_valid(dict(page, last_id=first['id'])))
            self.assertFalse(check.is_valid(dict(page, data=[first, first, last])))
            empty = dict(page, data=[], first_id=None, last_id=None)
            self.assertFalse(check.is_valid(empty))
            check.validate(dict(empty, has_more=False))

    def test_mixed_refusals_preserve_separate_explanation_and_text(self):
        page = deepcopy(self.first)
        row = page['data'][1]
        row['refusal'] = 'An explicit explanation'
        for name, check in self.companions.items():
            with self.subTest(route=name):
                check.validate(page)
                invalid = deepcopy(page)
                del invalid['data'][1]['refusal']
                self.assertFalse(self.validators[name].is_valid(invalid))
                invalid['data'][1]['refusal'] = None
                self.assertFalse(self.validators[name].is_valid(invalid))
                for key in ('content_parts', 'original_content_parts'):
                    altered = deepcopy(page)
                    altered['data'][1][key][0]['text'] = 'Updated. '
                    self.assertFalse(check.is_valid(altered))
                altered = deepcopy(page)
                altered['data'][1]['content'] += '!'
                self.assertFalse(check.is_valid(altered))

    def test_stored_text_distinguishes_empty_missing_and_scalar(self):
        row = dict(id='msg_1', role='user', content='', content_parts=[dict(type='text', text='')])
        page = dict(object='list', data=[row], first_id='msg_1', last_id='msg_1', has_more=False)
        for name, check in self.companions.items():
            with self.subTest(route=name):
                check.validate(page)
                self.assertFalse(check.is_valid(dict(page, data=[dict(row, content=None)])))
                self.assertFalse(check.is_valid(dict(page, data=[dict(row, content='extra')])))
                check.validate(dict(page, data=[dict(row, content='scalar', content_parts=None)]))
                parts = [dict(type='text', text=t) for t in ('x', '', '😀')]
                check.validate(dict(page, data=[dict(row, content='x😀', content_parts=parts)]))

    def test_stored_payload_matches_the_message_role(self):
        voice = dict(id='audio_saved')
        limit = '字' * 1365 + 'a'
        for name, check in self.companions.items():
            for role in ('user', 'system', 'developer', 'assistant'):
                with self.subTest(route=name, role=role):
                    page = deepcopy(self.first)
                    row = page['data'][0]
                    row.update(role=role, content='', audio=None, name=limit)
                    check.validate(page)
                    changed = [dict(name=limit + 'a'), dict(content=None, content_parts=[])]
                    if role == 'assistant':
                        row.update(content=None, audio=voice, refusal=None)
                        check.validate(page)
                    else:
                        changed.extend([dict(content=None), dict(refusal=None),
                                        dict(refusal='no'), dict(audio=voice)])
                    for patch in changed:
                        with self.subTest(field=list(patch)):
                            bad = deepcopy(page)
                            bad['data'][0].update(patch)
                            self.assertFalse(check.is_valid(bad))

    def test_stored_null_text_accepts_media_and_legacy_results(self):
        image = dict(type='image_url', image_url=dict(url='https://example.invalid/frame'))
        for name, check in self.companions.items():
            with self.subTest(route=name):
                page = deepcopy(self.first)
                page['data'][0].update(content=None, content_parts=[image])
                check.validate(page)
                page['data'][0].update(role='function', name='lookup', content_parts=None)
                check.validate(page)

    def test_stored_tool_fields_match_role_on_either_page_edge(self):
        def page(role, **fields):
            row = dict(id='m', role=role, content='ok', content_parts=None)
            row.update(fields)
            return dict(object='list', data=[row], first_id='m', last_id='m', has_more=True)

        call = dict(id='a', type='function', function=dict(name='read', arguments='{}'))
        other = dict(id='b', type='custom', custom=dict(name='query', input='record'))
        parts = [dict(type='text', text='ok')]
        for name, check in self.companions.items():
            with self.subTest(route=name):
                # Results may precede their calls in descending pagination.
                check.validate(page('tool', tool_call_id='a', content=''))
                check.validate(page('tool', content_parts=parts))
                check.validate(page('assistant', content=None, tool_calls=[call, other]))
                check.validate(page('assistant', tool_calls=None, function_call=None))
                check.validate(page('assistant', tool_calls=[call['function']] * 2))
                check.validate(page('function', name='a-' * 32, content=None))
            for field, invalid in [
                    (['tool_calls'], page('user', tool_calls=[call])),
                    (['tool_calls'], page('tool', tool_calls=None)),
                    (['function_call'], page('developer', function_call=None)),
                    (['function_call'], page('system', function_call=call['function'])),
                    (['tool_call_id'], page('assistant', tool_call_id='a')),
                    (['content'], page('tool', content=None)),
                    (['name'], page('function')),
                    (['name'], page('function', name=None)),
                    (['name'], page('function', name='a' * 65)),
                    (['name'], page('function', name='bad\n')),
                    (['content_parts'], page('function', name='read', content_parts=parts)),
                    (['audio'], page('function', name='read', audio=None)),
                    (['annotations'], page('function', name='read', annotations=None)),
                    (['tool_calls', 1, 'id'], page('assistant', tool_calls=[call, dict(other, id='a')]))]:
                with self.subTest(route=name, field=field, row=invalid['data'][0]):
                    with self.assertRaises(ValidationError) as error:
                        check.validate(invalid)
                    self.assertEqual(list(error.exception.absolute_path), ['data', 0, *field])

    def test_projected_video_preserves_image_urls_frame_order_and_last_marker(self):
        marker = dict(mode='explicit', ttl='30m')
        frame = dict(url='data:image/jpeg;base64,/9j/', detail='auto')
        video = dict(type='video_frames', video_frames=['iVBORw0KGgo=', frame],
                     prompt_cache_breakpoint=marker)
        first = dict(type='image_url', image_url=dict(url='data:image/png;base64,iVBORw0KGgo='))
        last = dict(type='image_url', image_url=frame, prompt_cache_breakpoint=marker)
        row = dict(id='msg_1', role='user', content=None, content_parts=[first, last],
                   original_content_parts=[video])
        page = dict(object='list', data=[row], first_id='msg_1', last_id='msg_1', has_more=False)
        for name, check in self.companions.items():
            with self.subTest(route=name):
                before = deepcopy(page)
                check.validate(page)
                self.assertEqual(page, before)
                for parts in (None, [], [first], [last, first], [first, last, last],
                              [dict(first, prompt_cache_breakpoint=marker), last],
                              [first, dict(type='image_url', image_url=frame)]):
                    self.assertFalse(check.is_valid(dict(page, data=[dict(row, content_parts=parts)])))

    def test_stored_visual_marker_requires_explicit_source_type(self):
        marker = dict(mode='explicit', ttl='30m')
        frame = dict(type='image_url', image_url=dict(url='YQ=='))
        marked = dict(frame, prompt_cache_breakpoint=marker)
        for kind, source, parts in [('image_url', 'YQ==', [marked]),
                                    ('video_frames', ['YQ==']*2, [frame, marked])]:
            part = {kind:source, 'prompt_cache_breakpoint':marker}
            row = dict(id='msg_1', role='user', content=None,
                       content_parts=parts, original_content_parts=[part])
            page = dict(object='list', data=[row], first_id='msg_1', last_id='msg_1', has_more=False)
            for name, check in self.validators.items():
                with self.subTest(route=name, kind=kind):
                    self.assertFalse(check.is_valid(page))
                    typed = dict(row, original_content_parts=[dict(part, type=kind)])
                    check.validate(dict(page, data=[typed]))

    def test_media_projection_checks_passthrough_and_malformed_sources(self):
        for kind, original, replacement in (
                ('file', dict(file_id='file_a'), dict(file_id='file_b')),
                ('input_audio', dict(format='mp3', data='//OYxAAhgG6oP08A'),
                 dict(format='mp3', data='//OYxAAhgG6oP08B'))):
            media = {'type': kind, kind: original}
            text = dict(type='text', text='t')
            row = dict(id='msg_1', role='user', content='t', content_parts=[text, media],
                       original_content_parts=[dict(text='t'), media])
            page = dict(object='list', data=[row], first_id='msg_1', last_id='msg_1', has_more=False)
            for name, check in self.companions.items():
                with self.subTest(route=name, kind=kind):
                    check.validate(page)
                    changed = dict(row, content_parts=[text, {'type': kind, kind: replacement}])
                    self.assertFalse(check.is_valid(dict(page, data=[changed])))
                    for malformed in (None, [], [None], [dict(video_frames=[None, {}])], [dict(text=[])]):
                        bad = dict(row, original_content_parts=malformed)
                        self.assertTrue(list(check.iter_errors(dict(page, data=[bad]))))

    def test_stored_files_count_typed_sources_once_before_video_projection(self):
        document = deepcopy(self.document)
        options = document['$defs']['stored_chat_messages']['properties']['data']['x-q4t-file-sources']
        self.assertEqual(options, dict(source='stored', limit=32, max_bytes=50000000))
        pdf = dict(type='file', file=dict(file_data='JVBERi0='))
        image = dict(type='image_url', image_url=dict(url='YQ=='))
        video = dict(type='video_frames', video_frames=['YQ==', 'YQ=='])
        first = dict(id='msg_1', role='user', content=None, content_parts=[image, image, pdf],
                     original_content_parts=[video, pdf])
        last = dict(id='msg_2', role='user', content=None, content_parts=[image])
        page = dict(object='list', data=[first, last], first_id='msg_1', last_id='msg_2', has_more=False)
        for field in ('content_parts', 'original_content_parts'):
            with self.subTest(source=field):
                last[field] = [image]
                options['max_bytes'] = 6
                check = Validator(dict(document, **{'$ref': '#/$defs/stored_chat_messages'}))
                check.validate(page)
                options['max_bytes'] = 5
                error, = check.iter_errors(page)
                self.assertEqual(list(error.absolute_path), ['data', 1, field, 0, 'image_url', 'url'])
        # A type inferred only during public projection was never a FileExpansion source.
        last['original_content_parts'] = [dict(image_url='YQ==')]
        check.validate(page)

    def test_stored_audio_checks_original_once_and_rejects_non_users(self):
        audio = dict(type='input_audio', input_audio=dict(format='mp3',data='//OYxAAhgG6oP08A'))
        row = dict(id='msg_1', role='user', content=None, content_parts=[audio]*4,
                   original_content_parts=[audio]*4)
        last = dict(id='msg_2', role='user', content=None, content_parts=[audio]*4)
        page = dict(object='list', data=[row,last], first_id=row['id'], last_id=last['id'], has_more=False)
        for name, check in self.companions.items():
            with self.subTest(route=name):
                check.validate(page)
                for bad in (dict(last, role='assistant'), dict(last, content_parts=[audio]*5),
                            dict(last, content_parts=[dict(audio, input_audio=dict(format='wav', data='AQ=='))])):
                    self.assertFalse(check.is_valid(dict(page,data=[row,bad])))
                self.assertFalse(check.is_valid(dict(page,data=[dict(row,role='system'),last])))

    def test_stored_images_validate_sources_even_when_both_views_agree(self):
        def page(url, original=False):
            part = dict(type='image_url', image_url=dict(url=url))
            row = dict(id='m', role='user', content=None, content_parts=[part])
            if original:
                row['original_content_parts'] = [dict(image_url=url)]
            return dict(object='list', data=[row], first_id='m', last_id='m', has_more=False)

        for name, check in self.companions.items():
            for original in (False, True):
                field = 'original_content_parts' if original else 'content_parts'
                with self.subTest(route=name, field=field):
                    for url in ('https://example.invalid/x?key=@', 'data:image/webp;base64,AA=='):
                        check.validate(page(url, original))
                    for url in ('https://a@b.invalid/x', 'https:///x', 'https://a.invalid/ x',
                                'a', 'data:image/jpeg;base64,', 'data:image/png;base64,AB==',
                                'data:text/html;base64,AA==', 'https://x/' + '字' * 2730):
                        with self.assertRaises(ValidationError) as error:
                            check.validate(page(url, original))
                        self.assertEqual(list(error.exception.absolute_path),
                                         ['data', 0, field, 0, 'image_url'])
            # A valid raw source must be retained separately from its public URI.
            for raw, mime in [('iVBORw0KGgo=', 'png'), ('/9j/', 'jpeg'),
                              ('R0lGODlh', 'gif'), ('UklGRg==', 'webp')]:
                self.assertFalse(check.is_valid(page(raw)))
                projected = page('data:image/' + mime + ';base64,' + raw)
                projected['data'][0]['original_content_parts'] = [dict(image_url=raw)]
                before = deepcopy(projected)
                check.validate(projected)
                self.assertEqual(projected, before)

    def test_stored_frames_reject_remote_images_and_invalid_encoded_sources(self):
        png = 'data:image/png;base64,iVBORw0KGgo='
        for name, check in self.companions.items():
            for last in ('https://example.invalid/image', 'data:image/webp;base64,AA==', 'AB=='):
                frames = [png, dict(url=last, detail='auto')]
                parts = [dict(type='image_url', image_url=dict(url=png)),
                         dict(type='image_url', image_url=frames[1])]
                row = dict(id='m', role='user', content=None, content_parts=parts,
                           original_content_parts=[dict(video_frames=frames)])
                page = dict(object='list', data=[row], first_id='m', last_id='m', has_more=False)
                with self.subTest(route=name, frame=last):
                    with self.assertRaises(ValidationError) as error:
                        check.validate(page)
                    self.assertEqual(list(error.exception.absolute_path),
                                     ['data', 0, 'original_content_parts', 0, 'video_frames', 1])

    def test_stored_video_keeps_one_source_and_checks_original_timeline(self):
        url = 'data:image/png;base64,iVBORw0KGgo='
        image = dict(type='image_url', image_url=dict(url=url))
        video = dict(video_frames=[url] * 10, video_timestamps=list(range(10)))
        first = dict(id='chatmsg_first', role='user', content=None, content_parts=[image] * 7)
        last = dict(id='chatmsg_last', role='user', content=None, content_parts=[image] * 10,
                    original_content_parts=[video])
        page = dict(object='list', data=[first, last], first_id=first['id'], last_id=last['id'], has_more=False)
        for name, check in self.companions.items():
            with self.subTest(route=name):
                check.validate(page)
                self.assertFalse(check.is_valid(dict(page, data=[dict(first, content_parts=[image] * 8), last])))
                self.assertFalse(check.is_valid(dict(page, data=[first, dict(last, role='assistant')])))
                for values in (list(range(11)), list(reversed(range(10))), [0] * 10):
                    bad = dict(last, original_content_parts=[dict(video, video_timestamps=values)])
                    self.assertFalse(check.is_valid(dict(page, data=[first, bad])))

    def test_stored_chat_creation_and_read_share_an_optional_history_header(self):
        name = 'X-Q4T-Chat-History'
        for document in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            paths = json.loads((DOCS / document).read_bytes())['paths']
            chat = paths['/v1/chat/completions']
            post = chat['post']['responses']
            self.assertIn('text/event-stream', post['200']['content'])
            header = post['200']['headers'][name]
            self.assertFalse(header.get('required', False))
            self.assertNotIn(name, post['default'].get('headers', {}))
            for path in (ENDPOINT, ENDPOINT.removesuffix('/messages')):
                get = paths[path]['get']['responses']['200']['headers']
                self.assertEqual(header['schema'], get[name]['schema'])
            self.assertNotIn(name, chat['get']['responses']['200'].get('headers', {}))
            self.assertNotIn(name, paths['/v1/completions']['post']['responses']['200']['headers'])

    def test_history_condition_only_selects_an_existing_record(self):
        for name in ('stored_chat_item_query', 'stored_chat_messages_query', 'stored_chat_query'):
            validate = Draft202012Validator(dict(self.document, **{'$ref': '#/$defs/' + name}))
            validate.validate({})
            valid = '0a' * 16
            self.assertEqual(validate.is_valid(dict(q4t_history_id=valid)), name != 'stored_chat_query')
            for value in (None, 1, '0', 'A' * 32, valid + '\n', valid + '0'):
                self.assertFalse(validate.is_valid(dict(q4t_history_id=value)))

    def test_file_and_paging_fields_reject_terminal_line_feeds(self):
        for name in ('stored_chat_query', 'stored_chat_messages_query'):
            validator = Draft202012Validator(dict(self.document, **{'$ref': '#/$defs/' + name}))
            validator.validate(dict(after='msg_1'))
            self.assertFalse(validator.is_valid(dict(after='msg_1\n')))
        file = dict(file_id='file_a', filename='资料.pdf')
        part = Draft202012Validator(dict(self.document, **{'$ref': '#/$defs/chat_input_filePart'}))
        part.validate(dict(type='file', file=file))
        for field in file:
            invalid = {**file, field: file[field] + '\n'}
            self.assertFalse(part.is_valid(dict(type='file', file=invalid)))

    def test_stored_citation_keeps_multiline_text_but_checks_the_entire_url(self):
        span = dict(start_index=0, end_index=1, title='a\nb', url='https://example.invalid/')
        row = dict(role='assistant', id='msg_a', content='a\nb', content_parts=None,
                   annotations=[dict(type='url_citation', url_citation=span)])
        page = dict(object='list', data=[row], first_id='msg_a', last_id='msg_a', has_more=False)
        for validator in [*self.validators.values(), *self.companions.values()]:
            validator.validate(page)
            invalid = deepcopy(page)
            invalid['data'][0]['annotations'][0]['url_citation']['url'] += '\n'
            self.assertFalse(validator.is_valid(invalid))

    def test_stored_definitions_follow_current_inputs(self):
        for name, shape in definitions().items():
            with self.subTest(definition=name):
                self.assertEqual(self.document['$defs'][name], shape)

    def test_shared_legacy_rule(self):
        source = dict(role='assistant', function_call=dict(name='read', arguments='{}'))
        for name in ('chat_input_message', 'stored_chat_message'):
            validator = Draft202012Validator(dict(self.document, **{'$ref': '#/$defs/' + name}))
            row = source if name == 'chat_input_message' else dict(
                source, id='message_7', content=None, content_parts=None)
            with self.subTest(shape=name):
                validator.validate(row)
                validator.validate(dict(row, tool_calls=None))
                validator.validate(dict(row, tool_calls=[]))
                self.assertFalse(validator.is_valid(dict(
                    row, tool_calls=self.last['data'][1]['tool_calls'])))

    def test_refresh_is_scoped_and_checks_are_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'application.json'
            stale = deepcopy(self.document)
            del stale['$defs']['stored_chat_message']
            path.write_text(json.dumps(stale))
            with self.assertRaisesRegex(ValueError, 'stored_chat_message'):
                sync_stored_chat(path, True)
            self.assertEqual(json.loads(path.read_bytes()), stale)
            sync_stored_chat(path, False)
            self.assertEqual(json.loads(path.read_bytes()), self.document)
            stale['title'] = 'unreviewed local application edit'
            path.write_text(json.dumps(stale))
            with self.assertRaisesRegex(ValueError, 'review application schema'):
                sync_stored_chat(path, False)
            self.assertEqual(json.loads(path.read_bytes()), stale)

    def test_real_pages_and_separated_calls(self):
        first, last = self.first, self.last
        self.assertTrue(first['has_more'])
        self.assertFalse(last['has_more'])
        self.assertEqual([p['type'] for p in first['data'][1]['original_content_parts']],
                         ['text', 'refusal', 'text', 'refusal'])
        calls = last['data'][1]['tool_calls']
        self.assertEqual(calls[0]['id'], last['data'][2]['tool_call_id'])
        # A page may end at a call, or begin at an earlier page's result.
        for name, validate in self.validators.items():
            with self.subTest(document=name):
                validate.validate(first)
                validate.validate(last)
                for row in last['data'][1:3]:
                    validate.validate(dict(last, data=[row], first_id=row['id'],
                                           last_id=row['id'], has_more=True))

    def test_companion_counts_original_refusals_on_stored_pages(self):
        for name, check in self.companions.items():
            with self.subTest(document=name):
                check.validate(self.first)
                check.validate(self.last)
                span = dict(start_index=0, end_index=2, url='https://example.invalid/', title='doc')
                row = dict(role='assistant', id='msg_1', content=None, content_parts=None,
                           refusal='longer explanation', annotations=[dict(
                               type='url_citation', url_citation=span)],
                           original_content_parts=[dict(type='refusal', refusal='拒😀')])
                page = dict(object='list', data=[row], first_id='msg_1', last_id='msg_1',
                            has_more=False)
                check.validate(page)
                span['end_index'] = 3
                self.assertTrue(self.validators[name].is_valid(page))
                self.assertFalse(check.is_valid(page))
                span['end_index'] = 2
                del row['original_content_parts']
                self.assertFalse(check.is_valid(page))
                row.update(content='ok', reasoning='1', reasoning_content='2')
                self.assertFalse(check.is_valid(page))
                row['reasoning'] = None
                check.validate(page)
                row['role'] = 'user'
                self.assertFalse(check.is_valid(page))

    def test_batch_id_rule_is_local_to_the_stored_assistant(self):
        page = deepcopy(self.last)
        calls = page['data'][1]['tool_calls']
        anonymous = dict(type='function', function=dict(name='read_more', arguments='{}'))
        calls.append(anonymous)
        for name, validate in self.validators.items():
            with self.subTest(document=name):
                self.assertFalse(validate.is_valid(page))
                anonymous['id'] = 'another_id'
                validate.validate(page)
                del anonymous['id']
                saved = calls.pop(0)
                validate.validate(page)
                calls.insert(0, saved)
