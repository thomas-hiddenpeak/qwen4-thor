"""Validate the requested audio translation representation on the original SDK JSON."""
import json
import unittest
from copy import deepcopy

from .json_response_contract import JsonResponseContract
from .sdk_business_evidence import Catalog, EVIDENCE
from .translation_sdk_evidence import actor_rows, translation_campaign


class TranslationFormats(unittest.TestCase):
    def setUp(self):
        self.route = '/audio/translations'
        plain = {'type': 'object', 'required': ['text'], 'properties': {'text': {'type': 'string'}}}
        rich = {'type': 'object', 'required': ['text', 'language', 'duration'],
                'properties': {**plain['properties'], 'language': {'type': 'string'}, 'duration': {'type': 'number'}}}
        schemas = dict(CreateTranslationResponseJson=plain, CreateTranslationResponseVerboseJson=rich)
        self.union = {'oneOf': [{'$ref': '#/components/schemas/' + name} for name in reversed(schemas)]}
        replies = {'200': {'content': {'application/json': {'schema': self.union}}},
                   '400': {'content': {'application/json': {'schema': {'required': ['error']}}}}}
        self.doc = {'components': {'schemas': schemas}, 'paths': {self.route: {'post': {'responses': replies}}}}
        self.catalog = Catalog([('POST', self.route), ('POST', '/audio/transcriptions')])
        self.audit = JsonResponseContract(self.doc, self.catalog)
        self.wire = {'method': 'POST', 'path': '/v1' + self.route, 'query': '', 'status': 200}
        source = EVIDENCE / 'serve-audio-translation-20261124/business.json'
        rows = json.loads(source.read_bytes())['sdk']['formats']
        self.plain = json.loads(rows['json']['wire'])
        self.rich = json.loads(rows['verbose_json']['wire'])

    def test_real_wire_and_default_or_verbose_form(self):
        self.assertEqual(self.audit.check(self.wire, self.plain)[2], 'operation')
        for fields in ({}, {'response_format': 'json'}):
            self.assertEqual(self.audit.check(self.wire, self.plain, translation_form=fields)[2], 'request_json')
        result = self.audit.check(self.wire, self.rich, translation_form={'response_format': 'verbose_json'})
        self.assertEqual(result[2], 'request_verbose_json')
        with self.assertRaisesRegex(ValueError, 'oneOf'):
            self.audit.check(self.wire, self.rich)

    def test_reject_wrong_format_missing_verbose_fields_and_wrong_route(self):
        form = {'response_format': 'verbose_json'}
        for body in (self.plain, dict(self.rich, duration='2.88'), dict(self.rich, language=4)):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.audit.check(self.wire, body, translation_form=form)
        for fmt in ('srt', 'text', 'vtt', 'other', None, []):
            with self.subTest(fmt=fmt), self.assertRaisesRegex(ValueError, 'response format'):
                self.audit.check(self.wire, self.rich, translation_form={'response_format': fmt})
        with self.assertRaisesRegex(ValueError, 'translation form'):
            self.audit.check(dict(self.wire, path='/v1/audio/transcriptions'), self.rich, translation_form=form)
        self.assertEqual(self.audit.check(dict(self.wire, status=400), {'error': 'format'},
                                          translation_form={'response_format': 'unknown'})[2], 'operation')

    def test_unrecognized_union_cannot_discard_new_constraints(self):
        response = self.doc['paths'][self.route]['post']['responses']['200']['content']['application/json']
        for change in ({'required': ['another_field']}, {'oneOf': self.union['oneOf'][:1]}):
            with self.subTest(change=change):
                response['schema'] = self.union | change
                audit = JsonResponseContract(self.doc, self.catalog)
                with self.assertRaisesRegex(ValueError, 'Unrecognized translation response union'):
                    audit.check(self.wire, self.rich, translation_form={'response_format': 'verbose_json'})


class IssuedTranslations(unittest.TestCase):
    def test_real_forms_belong_to_each_sdk_and_clip(self):
        name, packets, statuses, source = translation_campaign(EVIDENCE, Catalog.published())
        self.assertEqual((name, len(packets), statuses, source['revision']),
                         ('translation-issued', 13, {'200': 7, '404': 6}, 634))
        self.assertEqual(len({r['trace'] for _, r in packets}), 13)
        self.assertEqual(sum(row['path'].endswith('/translations') for _, row in packets), 12)

    def test_changed_sdk_audio_body_and_subtitle_rejected(self):
        directory = EVIDENCE / 'serve-audio-translation-20261124'
        proof = json.loads((directory / 'issued-six-sdk-20261130.json').read_bytes())
        old = json.loads((directory / 'business.json').read_bytes())['sdk']['formats']
        sdk = 'node-6.34.0'
        original = json.loads((directory / 'issued-six-sdk-wire-20261130.json').read_bytes())[sdk]
        for field in ('sdk', 'file', 'prompt', 'parsed', 'code', 'trace', 'format'):
            actor = deepcopy(original)
            error, good = actor['rows']
            if field == 'sdk':
                actor['sdk'] = 'node-7.47.0'
            elif field == 'file':
                good['form']['file']['sha256'] = '0' * 64
            elif field == 'prompt':
                good['form']['prompt'] = 'Please check the current project version number.'
            elif field == 'parsed':
                good['parsed'] = good['parsed'].replace('00:00:02.800', '00:00:02.900')
            elif field == 'code':
                error['error']['code'] = 'invalid_request'
            elif field == 'trace':
                good['trace'] = ''
            else:
                good['form']['response_format'] = 'text'
            with self.subTest(field=field), self.assertRaises(ValueError):
                actor_rows(actor, sdk, proof['audio'], old, Catalog.published())
