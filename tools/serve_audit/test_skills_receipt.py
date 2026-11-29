import base64
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from .render_sdk_matrix import CATALOG, VERSIONS
from .skills_receipt import verify
from .skills_sdk_evidence import archive_inputs, skills_campaign

DIRECTORY = CATALOG.parents[1] / 'serve-skills-20261124'


class SkillsReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.actors = json.loads((DIRECTORY / 'six-sdk-cpu-wire.json').read_bytes())
        cls.archives = {role: base64.b64decode(data, validate=True) for role, data in
                        json.loads((DIRECTORY / 'sdk-archives.json').read_bytes()).items()}

    def test_archives_identify_their_published_profiles(self):
        source = CATALOG.parents[1] / 'serve-environment-file-pages-20261129' / 'delivery.json'
        release = json.loads(source.read_bytes())['publication']
        self.assertEqual(archive_inputs(DIRECTORY, release), self.archives)
        with self.assertRaises(ValueError):
            archive_inputs(DIRECTORY, dict(release, primary=release['fallback']))

    def test_six_clients_preserve_uploaded_content_and_unique_requests(self):
        expected = {f'{language}-{version}' for language, version in VERSIONS}
        self.assertEqual({row['sdk'] for row in self.actors}, expected)
        traces = [wire['trace'] for row in self.actors for wire in verify(row['sdk'], row, self.archives)]
        self.assertEqual(len(traces), 96)
        self.assertEqual(len(set(traces)), len(traces))

    def test_issued_campaign_counts_only_device_wires(self):
        names = tuple(f'{lang}-{version}' for lang, version in VERSIONS)
        suite, packets, statuses, source = skills_campaign(DIRECTORY, names)
        self.assertEqual((suite, len(packets), source['requests']), ('skills', 97, 97))
        self.assertEqual(statuses, {'200': 79, '404': 18})
        cpu = {w['trace'] for actor in self.actors for w in actor['requests']}
        self.assertFalse(cpu.intersection(row['trace'] for _, row in packets))
        proof = json.loads((DIRECTORY / 'issued-schema.json').read_bytes())
        self.assertEqual(proof['wire_sha256'], source['wire_sha256'])
        self.assertEqual(proof['counts'], {'operation': 85, 'operation_zip': 12})
        self.assertEqual(sum(proof['operations'].values()), len(packets))

    def test_incomplete_lease_or_changed_default_cannot_qualify(self):
        proof = json.loads((DIRECTORY / 'issued-six-sdk.json').read_bytes())
        names = tuple(f'{lang}-{version}' for lang, version in VERSIONS)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for group, field, value in [('lease', 'inherited', False), ('lease', 'samples', 0),
                                        ('runtime', 'unchanged_default', False), ('runtime', 'starts', 0)]:
                with self.subTest(group=group, field=field):
                    broken = deepcopy(proof)
                    broken[group][field] = value
                    (folder / 'issued-six-sdk.json').write_text(json.dumps(broken))
                    with self.assertRaisesRegex(ValueError, 'completed issued-service run'):
                        skills_campaign(folder, names)

    def test_replay_rejects_wrong_cursor_package_owner_or_deletion(self):
        original = self.actors[0]
        mutations = [
            (3, 'sha256', '0' * 64), (6, 'query', 'order=asc&limit=1&after=wrong'),
            (6, 'query', original['requests'][6]['query'] + '&limit=1'),
            (7, 'path', original['requests'][7]['path'].replace('/2', '/1')),
            (8, 'reply', base64.b64encode(self.archives['primary']).decode()),
            (8, 'mime', 'application/zip'), (9, 'status', 200),
            (10, 'reply', original['requests'][0]['reply']),
            (11, 'sha256', original['requests'][3]['sha256']),
            (12, 'reply', dict(original['requests'][12]['reply'], id=original['version'])),
            (15, 'trace', original['requests'][9]['trace']),
        ]
        for index, field, value in mutations:
            with self.subTest(index=index, field=field):
                actor = deepcopy(original)
                actor['requests'][index][field] = value
                with self.assertRaises(ValueError):
                    verify(actor['sdk'], actor, self.archives)
