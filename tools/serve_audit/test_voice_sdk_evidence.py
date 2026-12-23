"""Keep the voice matrix bound to the three real clients and both measured generations."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from .render_sdk_matrix import CATALOG
from .voice_sdk_evidence import device_calls, recovered_calls, voice_campaigns


DIRECTORY = CATALOG.parents[1]/'serve-voice-deletion-contract-20261129'


def read(name):
    return json.loads((DIRECTORY/name).read_bytes())


class VoiceSdkEvidenceTest(unittest.TestCase):
    def test_offline_campaigns_use_only_the_standard_library(self):
        root = Path(__file__).resolve().parents[2]
        code = (
            "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "from tools.serve_audit.voice_sdk_evidence import voice_campaigns; "
            "assert len(list(voice_campaigns(Path(sys.argv[2])))) == 7"
        )
        subprocess.run([sys.executable, '-I', '-S', '-B', '-c', code,
                        str(root), str(DIRECTORY)], check=True, timeout=30)

    def test_sdk_attribution_and_non_sdk_controls(self):
        campaigns = list(voice_campaigns(DIRECTORY))
        self.assertEqual(len(campaigns), 7)
        wires = [(sdk, row) for _, packets, _, _ in campaigns for sdk, row in packets]
        self.assertEqual(len({row['trace'] for _, row in wires}), 47)
        self.assertEqual(Counter(sdk for sdk, _ in wires),
                         {'python-3.42.1':6, 'python-3.55.1':35, 'node-7.47.0':6})
        self.assertEqual(Counter(row['status'] for _, row in wires), {200:24, 404:23})
        self.assertEqual(sum(row['path'] == '/v1/chat/completions' for _, row in wires), 1)
        self.assertFalse(any(row['path'] == '/v1/capabilities' for _, row in wires))
        sources = {name:source for name, _, _, source in campaigns}
        published = read('delivery.json')['publication']
        self.assertEqual(sources['voice-primary-prepare']['manifest'], published['primary'])
        self.assertEqual(sources['voice-primary-restore']['manifest'], published['fallback'])
        self.assertLess(sources['voice-fallback-prepare']['generation'], sources['voice-fallback-restore']['generation'])
        self.assertEqual(sum(s.get('direct_http_controls',0) for s in sources.values()), 4)
        self.assertNotIn('manifest', sources['voice-tls-node-7.47.0'])

    def test_wrong_deletion_types_identity_and_client_are_rejected(self):
        original = read('requests.json')
        for index, changes in [
            (0, {'sdk':'python-2.8.1'}),
            (1, {'status':200}),
            (2, {'reply':{**original[2]['reply'],'object':'audio.voice.deleted'}}),
            (3, {'reply':{**original[3]['reply'],'deleted':1}}),
            (4, {'path':original[0]['path']}),
            (12, {'sdk':'node-7.47.0'}),
        ]:
            with self.subTest(index=index):
                rows = deepcopy(original)
                rows[index].update(changes)
                with self.assertRaises(ValueError):
                    list(device_calls(rows))

    def test_recovery_preserves_original_survivor_and_trace(self):
        original = read('managed.json')['roles']['primary']
        published = read('delivery.json')['publication']
        for field, change in [
            ('generations', [2,1]),
            ('fallback_manifest', published['primary']),
            ('after', {**original['after'], 'survivor':original['after']['consent']}),
            ('after', {**original['after'], 'actor_sha256':original['before']['actor_sha256']}),
            ('after', {**original['after'], 'traces':[original['before']['traces'][0],*original['after']['traces'][1:]]}),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                recovered_calls(DIRECTORY, 'primary', {**original, field:change}, published)
