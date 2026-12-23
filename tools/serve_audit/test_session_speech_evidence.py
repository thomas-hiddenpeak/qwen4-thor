"""Guard the relationships between native SSE, official readers, WAV inputs and SDK matrix cells."""
import copy
import csv
import gzip
import io
import json
from pathlib import Path
import unittest

from . import session_speech_business as business
from . import session_speech_evidence as evidence
from . import beta_stream_evidence as beta
from . import agent_stream_quality
from .inference_contract_cases import verify
from .sdk_business_evidence import CLIENTS
from .sdk_business_matrix import published_matrix


class SessionSpeechEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.current = cls.base / 'serve-session-speech-streams-20261205'
        cls.proof = json.loads((cls.current / 'session-speech.json').read_bytes())
        cls.old = (cls.base / 'serve-assistant-streams-20261205/matrix.csv').read_text()
        cls.actors = json.loads(gzip.decompress((cls.current / 'wire.json.gz').read_bytes()))
        cls.document = json.loads(gzip.decompress((cls.current / 'issued-openapi.json.gz').read_bytes()))
        cls.beta = json.loads(gzip.decompress((cls.current / 'beta-wire.json.gz').read_bytes()))
        cls.beta_release = json.loads((cls.base / cls.proof['beta']['release_receipt']).read_bytes())['publication']
        cls.release = json.loads((cls.base / cls.proof['release_receipt']).read_bytes())['publication']
        cls.subscriptions, _ = evidence.subscriptions(cls.base, CLIENTS)

    def actor(self, sdk='python-2.8.1'):
        return copy.deepcopy(self.actors[sdk]['sdk_result']), evidence.decoded_packets(self.actors[sdk])

    def review(self, actor, packets):
        return business.verify(actor, packets, self.release, control=actor['sdk'] == 'python-3.55.1')

    def test_matrix_matches_original_transports_and_declared_operations(self):
        table, summary = published_matrix(self.base, self.current, verify)
        self.assertEqual(table.encode(), (self.current / 'matrix.csv').read_bytes())
        self.assertEqual((summary['method_version_rows'], summary['declared_sdk_sse_methods'],
                          summary['sdk_stream_pairs'], summary['typed_stream_pairs'], summary['generic_stream_pairs'],
                          summary['byte_stream_pairs'], summary['post_recovery_http_pairs'],
                          summary['post_recovery_stream_pairs'], summary['official_sdk_sse_methods'],
                          summary['verified_sdk_sse_methods'], summary['deferred_stream_pairs']),
                         (1386, 11, 78, 60, 12, 6, 29, 12, 15, 13, 12))
        self.assertEqual(self.proof['coverage']['separate_routes'], [{'method': 'POST', 'path': '/chatkit'}])
        changes = set()
        for old, new in zip(csv.DictReader(io.StringIO(self.old)), csv.DictReader(io.StringIO(table)), strict=True):
            status = new.pop('official_sse_status')
            generic = new.pop('generic_device_stream')
            byte_stream = new.pop('device_byte_stream')
            route = new['method'], new['path']
            self.assertEqual(status, 'awaiting_media_backend' if route in beta.MEDIA else
                             'verified' if (new['typed_device_stream'] or generic or byte_stream) else '')
            if new != old or generic or byte_stream:
                modes = new['typed_device_stream'], generic, byte_stream
                if route in (beta.CREATE, beta.READ):
                    expected_modes = (('beta_responses_events', '', '') if old['sdk_access'] == 'resource'
                                      else ('', 'beta_responses_events', ''))
                    self.assertEqual(modes, expected_modes)
                elif new['path'] == business.SPEECH:
                    self.assertEqual(modes, ('', '', 'speech_sse_audio'))
                elif old['sdk_access'] == 'generic':
                    self.assertEqual(modes, ('', 'agent_session_events', ''))
                else:
                    self.assertEqual(modes, ('agent_session_events', '', ''))
                self.assertEqual({**new, 'typed_device_stream': old['typed_device_stream']}, old)
                changes.add((new['method'], new['path'], new['sdk']))
        expected = {(method, path, sdk) for sdk in CLIENTS for method, path in
                    [('POST', business.SPEECH), ('POST', business.CREATE), ('GET', business.SUBSCRIBE), beta.CREATE, beta.READ]}
        self.assertEqual(changes, expected)

    def test_missing_audio_final_frame_and_mismatched_usage(self):
        actor, packets = self.actor()
        original = packets[2][1]
        header = b'event: speech.audio.done'
        prefix, terminal = original.rsplit(header, 1)
        with self.assertRaisesRegex(ValueError, 'Speech audio or terminal'):
            business.speech_result(actor, prefix)
        done = json.loads(terminal.split(b'data: ', 1)[1])
        done['usage']['total_tokens'] += 1
        bad = prefix + header + b'\r\ndata: ' + json.dumps(done).encode() + b'\r\n\r\n'
        with self.assertRaisesRegex(ValueError, 'Speech usage'):
            business.speech_result(actor, bad)

    def test_asr_must_receive_exact_waveform_with_no_text_hint(self):
        actor, packets = self.actor()
        rows = actor['requests']
        wav, _, _ = business.speech_result(actor, packets[2][1])
        mime = rows[3]['request_media']
        body = packets[3][0]
        self.assertEqual(body.count(wav), 1)
        with self.assertRaisesRegex(ValueError, 'ASR input'):
            business.check_upload(mime, body.replace(wav, wav[:-1] + bytes([wav[-1] ^ 1])), wav)
        boundary = mime.partition('boundary=')[2].strip('"').encode()
        last = b'--' + boundary + b'--'
        forged = b'--' + boundary + b'\r\nContent-Disposition: form-data; name="prompt"\r\n\r\nhint\r\n'
        with self.assertRaisesRegex(ValueError, 'ASR input'):
            business.check_upload(mime, body.replace(last, forged + last), wav)

    def test_agent_event_id_and_named_final_result_are_bound(self):
        actor, packets = self.actor('node-7.47.0')
        revision = self.release['publication_revision']
        original = packets[0][1]
        needle = b'id: ' + actor['events'][0]['event_id'].encode()
        with self.assertRaisesRegex(ValueError, 'event ID'):
            business.agent_result(actor, original.replace(needle, b'id: evt_other', 1), revision)
        actor['final']['text'] = '999'
        with self.assertRaisesRegex(ValueError, 'named Agent result'):
            business.agent_result(actor, original, revision)

    def test_generic_reader_cannot_claim_named_and_peer_must_be_a_different_principal(self):
        actor, packets = self.actor()
        actor['named'] = True
        with self.assertRaisesRegex(ValueError, 'SDK interface'):
            self.review(actor, packets)
        actor, packets = self.actor()
        actor['requests'][1]['role'] = 'owner'
        with self.assertRaisesRegex(ValueError, 'tenant'):
            self.review(actor, packets)

    def test_original_agent_turn_cannot_fill_a_second_method(self):
        old = copy.deepcopy(self.subscriptions)
        old['python-2.8.1']['turn'] = self.actors['python-2.8.1']['sdk_result']['events'][-2]['turn_id']
        with self.assertRaisesRegex(ValueError, 'turn or session was reused'):
            evidence.annotate(self.old, CLIENTS, self.actors, self.release, old, self.document)

    def test_new_declared_method_cannot_inherit_coverage(self):
        spec = copy.deepcopy(self.document)
        operation = spec['paths']['/v1/models']['get']
        operation['responses']['200']['content']['text/event-stream'] = {}
        with self.assertRaisesRegex(ValueError, 'published SDK SSE methods'):
            evidence.annotate(self.old, CLIENTS, self.actors, self.release, self.subscriptions, spec)


    def test_beta_records_include_native_selector_and_all_terminal_events(self):
        observed, prior = beta.combined(self.base, CLIENTS, self.beta, self.beta_release)
        self.assertEqual(prior, self.proof['beta']['archived'])
        self.assertEqual(observed, self.proof['beta']['observations'])
        self.assertEqual([r['source'] for r in observed].count('archived'), 5)
        self.assertEqual(len({r['trace'] for r in observed}), 12)
        self.assertTrue(all(r['events'] > 2 for r in observed))

    def test_standard_or_duplicate_selector_cannot_fill_beta_column(self):
        for query in ('', 'beta=true&beta=true', 'beta=false'):
            with self.subTest(query=query):
                altered = copy.deepcopy(self.beta)
                altered['python-2.8.1']['requests'][0]['query'] = query
                with self.assertRaisesRegex(ValueError, 'request, selector or role'):
                    beta.combined(self.base, CLIENTS, altered, self.beta_release)

    def test_incomplete_beta_stream_and_peer_role_are_rejected(self):
        altered = copy.deepcopy(self.beta)
        altered['node-6.34.0']['replay'].pop()
        with self.assertRaisesRegex(ValueError, 'SDK Beta events'):
            beta.combined(self.base, CLIENTS, altered, self.beta_release)
        altered = copy.deepcopy(self.beta)
        altered['node-6.34.0']['requests'][2]['role'] = 'owner'
        with self.assertRaisesRegex(ValueError, 'request, selector or role'):
            beta.combined(self.base, CLIENTS, altered, self.beta_release)

    def test_official_inventory_and_shipped_beta_parameter_are_independent(self):
        direct, _ = evidence.annotate(self.old, CLIENTS, self.actors, self.release,
                                      self.subscriptions, self.document)
        original = self.proof['official']['operations']
        seen = self.proof['beta']['observations']
        with self.assertRaisesRegex(ValueError, 'official SSE catalogue'):
            evidence.official_matrix(direct, self.document, [r for r in original if r['path'] != '/images/edits'],
                                     seen, CLIENTS)
        doc = copy.deepcopy(self.document)
        route = doc['paths']['/v1/responses']['post']
        route['parameters'] = [v for v in route['parameters'] if v.get('name') != 'beta']
        with self.assertRaisesRegex(ValueError, 'issued Beta query selector'):
            evidence.official_matrix(direct, doc, original, seen, CLIENTS)


    def test_free_text_failures_remain_visible_after_structured_followups(self):
        truth = self.proof['quality']['outcomes']
        self.assertEqual((truth['free_text_exact'], truth['free_text_total'], len(truth['original_failures'])),
                         (3, 6, 3))
        for sdk in CLIENTS:
            a, wire = self.actor(sdk)
            r = business.verify_protocol(a, wire, self.release, control=sdk == 'python-3.55.1')
            if sdk in truth['original_failures']:
                self.assertEqual(r['agent_answer'], truth['original_failures'][sdk])
                with self.assertRaisesRegex(ValueError, 'release answer differs'):
                    self.review(a, wire)
            else:
                self.assertTrue(self.review(a, wire)['exact_release_answer'])
        self.assertEqual({r['sdk'] for r in truth['structured_followups']}, set(truth['original_failures']))

    def test_followup_schema_cannot_encode_the_expected_answer(self):
        encoded = json.loads(gzip.decompress((self.current / 'agent-quality-wire.json.gz').read_bytes()))
        attempts = {sdk: dict(actor=d['sdk_result'], packets=list(evidence.decoded_packets(d)[0]))
                    for sdk, d in encoded.items()}
        before = self.proof['coverage']['live']
        self.assertEqual(agent_stream_quality.outcomes(before, self.release, attempts), self.proof['quality']['outcomes'])
        wrong = attempts['python-3.42.1']['packets']
        body = json.loads(wrong[0])
        body['agent']['text']['format']['schema']['properties']['publication_revision']['const'] = self.proof['revision']
        wrong[0] = json.dumps(body).encode()
        with self.assertRaisesRegex(ValueError, 'request, selector or schema'):
            agent_stream_quality.outcomes(before, self.release, attempts)


if __name__ == '__main__':
    unittest.main()
