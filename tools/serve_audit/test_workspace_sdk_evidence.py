from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from .render_sdk_matrix import CATALOG
from .workspace_sdk_evidence import device_rows, recovery, workspace_campaigns


DIRECTORY = CATALOG.parents[1] / 'serve-environment-file-pages-20261129'


def read(name):
    return json.loads((DIRECTORY / name).read_bytes())


class WorkspaceSdkEvidenceTest(unittest.TestCase):
    def test_actors_and_statuses_survive_indexing(self):
        campaigns = list(workspace_campaigns(DIRECTORY))
        packets = [entry for _, rows, _, _ in campaigns for entry in rows]
        self.assertEqual(len(campaigns), 7)
        self.assertEqual(len({row['trace'] for _, row in packets}), 32)
        self.assertEqual(Counter(sdk for sdk, _ in packets),
                         {'node-7.47.0': 5, 'python-3.42.1': 5, 'python-3.55.1': 22})
        self.assertEqual(Counter(row['status'] for _, row in packets), {200: 19, 201: 3, 400: 5, 404: 5})
        sources = {name: meta for name, _, _, meta in campaigns}
        self.assertEqual(sum(meta.get('direct_http_controls', 0) for meta in sources.values()), 4)
        self.assertFalse(any(row['path'] == '/v1/capabilities' for _, row in packets))
        pub = read('delivery.json')['publication']
        self.assertEqual(sources['workspace-primary-restore']['manifest'], pub['fallback'])
        self.assertEqual(sources['workspace-primary-prepare']['manifest'], pub['primary'])
        self.assertLess(sources['workspace-fallback-prepare']['generation'],
                        sources['workspace-fallback-restore']['generation'])
        self.assertNotIn('manifest', sources['workspace-tls-node-7.47.0'])

    def test_changed_cursor_owner_or_typed_page_is_rejected(self):
        original = read('requests.json')
        node = 'node-7.47.0'
        mutations = [
            ((node, 0, 'reply', 'next'), 'different-page'),
            ((node, 3, 'query'), original[node][1]['query']),
            ((node, 0, 'query'), [*original[node][0]['query'], ['limit', '1']]),
            ((node, 1, 'reply', 'data', 0, 'size_bytes'), 17),
            ((node, 1, 'reply', 'data', 0, 'environment_id'), 'other-environment'),
            ((node, 2, 'reply', 'data'), original[node][0]['reply']['data']),
            ((node, 2, 'reply', 'next'), 'unexpected-next'),
            ((node, 4, 'status'), 200),
            (('finish', 1, 'trace'), 'replacement'),
        ]
        for path, replacement in mutations:
            with self.subTest(path=path):
                wires = deepcopy(original)
                field = wires
                for key in path[:-1]:
                    field = field[key]
                field[path[-1]] = replacement
                with self.assertRaises(ValueError):
                    list(device_rows(DIRECTORY, wires))

    def test_recovery_keeps_the_workspace_and_the_distinct_control_trace(self):
        original = read('managed.json')['roles']['primary']
        published = read('delivery.json')['publication']
        after = original['after']
        for change in [
            {'generations': list(reversed(original['generations']))},
            {'fallback_manifest': published['primary']},
            {'after': dict(after, saved=dict(after['saved'], cursor='another-cursor'))},
            {'after': dict(after, traces=[original['before']['traces'][0], *after['traces'][1:]])},
            {'after': dict(after, actor_sha256=original['before']['actor_sha256'])},
            {'all_owned_processes_gone': False},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                recovery(DIRECTORY, 'primary', dict(original, **change), published)

    def test_official_schema_audit_refers_to_the_recorded_bodies(self):
        report = read('sdk-response-audit.json')
        self.assertEqual(report['official_sha256'], read('device.json')['official_snapshot'])
        self.assertEqual(report['counts'], {'operation': 32})
        for name, packets, _, source in workspace_campaigns(DIRECTORY):
            row = report['campaigns'][name]
            self.assertEqual(row['wire_sha256'], source['wire_sha256'])
            self.assertEqual(row['checked'], len(packets))
            self.assertEqual(sum(row['operations'].values()), len(packets))

    def test_receipts_are_readable_without_model_or_media_packages(self):
        command = (
            "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "from tools.serve_audit.workspace_sdk_evidence import workspace_campaigns; "
            "assert len(list(workspace_campaigns(Path(sys.argv[2])))) == 7"
        )
        subprocess.run([sys.executable, '-I', '-S', '-B', '-c', command,
                        str(Path(__file__).resolve().parents[2]), str(DIRECTORY)], check=True, timeout=30)
