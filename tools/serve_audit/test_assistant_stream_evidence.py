"""Guard attribution of live, named Assistants streams and their tool results."""
import copy
import csv
import gzip
import io
import json
from pathlib import Path
import unittest

from . import assistant_stream_business as business
from . import assistant_stream_evidence as evidence
from .inference_contract_cases import verify
from .sdk_business_evidence import CLIENTS
from .sdk_business_matrix import published_matrix


class AssistantStreamEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.current = cls.archive / 'serve-assistant-streams-20261205'
        previous = cls.archive / 'serve-issued-stream-matrix-20261205/matrix.csv'
        cls.baseline = previous.read_text()
        cls.proof = json.loads((cls.current / 'assistant-streams.json').read_bytes())
        receipt = cls.archive / cls.proof['release_receipt']
        cls.package = json.loads(receipt.read_bytes())['publication']
        cls.actors = json.loads(gzip.decompress((cls.current / 'wire.json.gz').read_bytes()))

    def actor(self, sdk='python-2.8.1'):
        capture = self.actors[sdk]
        packets = [(r['request'].encode(), r['response'].encode()) for r in capture['http']]
        return copy.deepcopy(capture['sdk_result']), packets

    def test_default_public_matrix_reconstructs_all_six_clients(self):
        table, summary = published_matrix(self.archive, self.current, verify)
        self.assertEqual(table.encode(), (self.current / 'matrix.csv').read_bytes())
        self.assertEqual((summary['method_version_rows'], summary['typed_stream_pairs'],
                          summary['assistant_device_streams'], summary['assistant_device_typed_events'],
                          summary['post_recovery_http_pairs'], summary['post_recovery_stream_pairs']),
                         (1386, 48, 18, 210, 29, 12))
        before = csv.DictReader(io.StringIO(self.baseline))
        after = csv.DictReader(io.StringIO(table))
        changed = set()
        for old, new in zip(before, after, strict=True):
            if old != new:
                self.assertEqual(old['typed_device_stream'], '')
                self.assertEqual(new, {**old, 'typed_device_stream': 'assistant_run_events'})
                changed.add((new['method'], new['path'], new['sdk']))
        self.assertEqual(changed, {('POST', path, sdk) for sdk in CLIENTS for path in business.ROUTES})
        self.assertEqual(sum(r['status'] == 404 for entry in self.actors.values()
                             for r in entry['sdk_result']['requests']), 6)
        self.assertEqual(self.proof['coverage']['sdk_requests'], 30)
        self.assertEqual(self.proof['total_sdk_requests'], 35)
        self.assertEqual(self.proof['previous_invalid_budget']['status'], 400)

    def test_original_request_must_stream_and_submit_original_call_id(self):
        for index, key in [(1, 'stream'), (3, 'tool_outputs')]:
            actor, packets = self.actor()
            post = json.loads(packets[index][0])
            if key == 'stream':
                post[key] = False
            else:
                post[key][0]['tool_call_id'] = 'call_from_a_different_run'
            packets[index] = json.dumps(post).encode(), packets[index][1]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'request fields|tool submission'):
                business.verify(actor, packets)

    def test_terminal_frame_and_order_are_required_on_wire(self):
        actor, packets = self.actor()
        request, wire = packets[3]
        frames = wire.split(b'\r\n\r\n')
        self.assertEqual(frames[-2:], [b'event: done\r\ndata: [DONE]', b''])
        for bad in (frames[:-2] + [b''], frames[:1] + [frames[-2]] + frames[1:]):
            with self.subTest(nframes=len(bad)), self.assertRaisesRegex(ValueError, 'terminal'):
                business.verify(actor, [*packets[:3], (request, b'\r\n\r\n'.join(bad)), packets[4]])

    def test_peer_error_and_official_client_version_must_match(self):
        actor, packets = self.actor()
        actor['error']['class'] = 'APIError'
        with self.assertRaisesRegex(ValueError, 'SDK error'):
            business.verify(actor, packets)
        actor, packets = self.actor()
        actor['requests'][1]['version'] = '0.0'
        with self.assertRaisesRegex(ValueError, 'SDK identity'):
            business.verify(actor, packets)
        actors = copy.deepcopy(self.actors)
        actors['python-2.8.1']['sdk_result']['error']['code'] = 'invalid_request'
        with self.assertRaisesRegex(ValueError, 'isolation error'):
            evidence.annotate(self.baseline, CLIENTS, self.proof, self.package, actors)

    def test_submitted_step_snapshot_preserves_each_sdks_behavior(self):
        for sdk in ('node-6.34.0', 'python-2.8.1'):
            actor, packets = self.actor(sdk)
            tool_step, = actor['streams'][0]['steps']
            steps = actor['streams'][1]['steps']
            if sdk.startswith('node'):
                steps.remove(tool_step)
            else:
                steps.append(tool_step)
            with self.subTest(sdk=sdk), self.assertRaisesRegex(ValueError, 'step snapshots'):
                business.verify(actor, packets)

    def test_body_digest_and_published_program_identity(self):
        actors = copy.deepcopy(self.actors)
        actors['node-6.34.0']['http'][3]['response'] += ' '
        with self.assertRaisesRegex(ValueError, 'body digest'):
            evidence.annotate(self.baseline, CLIENTS, self.proof, self.package, actors)
        for key, value in [('engine', '0' * 64), ('publication_revision', 691)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'publication'):
                evidence.annotate(self.baseline, CLIENTS, self.proof,
                                  {**self.package, key: value}, self.actors)

    def test_one_observation_cannot_cover_two_clients(self):
        actors = copy.deepcopy(self.actors)
        actors['node-6.34.0']['sdk_result']['requests'][1]['trace'] = (
            actors['python-2.8.1']['sdk_result']['requests'][1]['trace'])
        with self.assertRaisesRegex(ValueError, 'actors reused'):
            evidence.annotate(self.baseline, CLIENTS, self.proof, self.package, actors)


if __name__ == '__main__':
    unittest.main()
