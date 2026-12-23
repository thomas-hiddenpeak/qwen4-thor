"""The native Chat file shape and generated public contract; no model work."""
import copy
import json
import unittest

from jsonschema import Draft202012Validator
from tools.serve_protocol.build_contract import ROOT, vision_schema
from tools.serve_protocol.check_contract import Validator


class ChatFileContract(unittest.TestCase):
    def test_file_sources_and_header_precedence_before_extraction(self):
        check = Validator(vision_schema())

        def valid(**source):
            part = dict(type='file', file=source)
            return check.is_valid(dict(messages=[dict(role='user', content=[part])]))

        self.assertTrue(valid(file_data='JVBERi0=', filename='document.mov'))
        self.assertTrue(valid(file_data='data:Application/PDF;Charset=UTF-8;BASE64,eA=='))
        self.assertTrue(valid(file_data='eA==', filename='document.PDF'))
        self.assertFalse(valid(file_data='data:application/pdf;base64,'))
        self.assertFalse(valid(file_data='data:application/pdf;base64,eB=='))
        self.assertFalse(valid(file_data='data:application/pdf;charset=ascii;base64,JVBERi0='))
        self.assertFalse(valid(file_data='UEsDBA==', filename='document.pdf'))
        self.assertFalse(valid(file_data='eA=='))

    def test_shared_source_count_and_inline_byte_budget(self):
        schema = vision_schema()
        options = schema['properties']['messages']['x-q4t-file-sources']
        self.assertEqual(options, dict(source='input', limit=32, max_bytes=50000000))
        file = dict(type='file', file=dict(file_id='file_1'))
        other = dict(type='image_url', image_url=dict(url='https://example.invalid/i.png'))
        messages = [dict(role='user', content=[file]*24), dict(role='user', content=[other]*8)]
        Validator(schema).validate(dict(messages=messages))
        messages[0]['content'].append(file)
        error = next(Validator(schema).iter_errors(dict(messages=messages)))
        self.assertEqual(list(error.absolute_path), ['messages', 1, 'content', 7])
        same = dict(messages=[dict(role='user', content=[file]*33)])
        self.assertFalse(Draft202012Validator(schema).is_valid(same))
        inline = dict(type='file', file=dict(file_data='JVBERi0='))
        split = dict(messages=[dict(role='user', content=[inline])]*2)
        options['max_bytes'] = 10
        Validator(schema).validate(split)
        options['max_bytes'] -= 1
        error = next(Validator(schema).iter_errors(split))
        self.assertEqual(list(error.absolute_path), ['messages', 1, 'content', 0, 'file', 'file_data'])

    def test_inline_images_share_pdf_budget_across_messages(self):
        pdf = dict(type='file', file=dict(file_data='JVBERi0='))
        remote = dict(type='image_url', image_url=dict(url='https://example.invalid/i.png'))
        ref = dict(type='file', file=dict(file_id='file_1'))
        for size, data in [(1, 'YQ=='), (2, 'YWI='), (3, 'YWJj')]:
            for url in (data, 'data:image/jpeg;base64,' + data):
                for value, suffix in [(url, []), (dict(url=url), ['url'])]:
                    image = dict(type='image_url', image_url=value)
                    for first, last, field in [(image, pdf, ['file', 'file_data']),
                                               (pdf, image, ['image_url', *suffix])]:
                        with self.subTest(size=size, value=value, field=field):
                            schema = vision_schema()
                            options = schema['properties']['messages']['x-q4t-file-sources']
                            body = dict(messages=[dict(role='user', content=[first, remote, ref]),
                                                  dict(role='user', content=[last])])
                            options['max_bytes'] = 5 + size
                            Validator(schema).validate(body)
                            options['max_bytes'] -= 1
                            error, = Validator(schema).iter_errors(body)
                            self.assertEqual(list(error.absolute_path),
                                             ['messages', 1, 'content', 0, *field])

    def test_repeated_images_charge_each_occurrence_and_keep_source_order(self):
        schema = vision_schema()
        options = schema['properties']['messages']['x-q4t-file-sources']
        options['max_bytes'] = 2
        image = dict(type='image_url', image_url='data:image/png;base64,YQ==')
        row = dict(role='user', content=[image, image])
        Validator(schema).validate(dict(messages=[row]))
        row['content'].append(image)
        error, = Validator(schema).iter_errors(dict(messages=[row]))
        self.assertEqual(list(error.absolute_path), ['messages', 0, 'content', 2, 'image_url'])

    def test_pdf_source_exclusivity_and_role(self):
        validator = Draft202012Validator(vision_schema())
        request = {'messages': [{'role': 'user', 'content': [
            {'type': 'file', 'file': {'file_id': 'file_original'}}]}]}
        self.assertTrue(validator.is_valid(request))
        variants = [dict(file_id='file_original', file_data='eA=='), {},
                    dict(file_url='https://example.com/file.pdf'),
                    dict(file_id=None), dict(file_data='eA==', filename=None)]
        for file in variants:
            changed = copy.deepcopy(request)
            changed['messages'][0]['content'][0]['file'] = file
            self.assertFalse(validator.is_valid(changed), file)
        for role in ('assistant', 'developer', 'system', 'tool'):
            changed = copy.deepcopy(request)
            changed['messages'][0]['role'] = role
            self.assertFalse(validator.is_valid(changed), role)

    def test_detail_and_published_schema_match_current_generator(self):
        schema = vision_schema()
        self.assertEqual(json.loads((ROOT/'docs/serve-vision-request-v1.schema.json').read_text()), schema)
        validator = Draft202012Validator(schema)
        for detail in ('auto', 'low', 'high', 'original'):
            request = {'messages': [{'role': 'user', 'content': [
                {'type': 'image_url', 'image_url': {
                    'url': 'https://example.com/image.webp', 'detail': detail}}]}]}
            self.assertTrue(validator.is_valid(request))
        request['messages'][0]['content'][0]['image_url']['detail'] = 'invented'
        self.assertFalse(validator.is_valid(request))


if __name__ == '__main__':
    unittest.main()
