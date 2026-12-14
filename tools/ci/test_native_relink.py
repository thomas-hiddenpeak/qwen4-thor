import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.ci import check_change as gate
from tools.ci import native_relink as link


def record(stage, name='native.json'):
    path = f'docs/evidence/serve-{stage}-20261214/{name}'
    return json.loads(gate.git('show', 'HEAD:' + path))


class NativeRelinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parent = record('memory-observation')
        cls.good = record('sip-recovery')
        cls.failed = record('sip-recovery', 'first-native.json')

    def test_real_failed_and_repaired_builds_share_protocol_and_archive(self):
        for name in ['candidate_protocol', 'candidate_sources_sha256', 'lib']:
            self.assertEqual(self.failed[name], self.good[name])
        required = link.check(self.parent, self.good)
        self.assertEqual(len(required), 6)
        self.assertIn('CMakeFiles/q4t.dir/src/main.cpp.o', required)
        self.assertTrue(set(required) <= self.failed['retained'].keys())
        with self.assertRaisesRegex(ValueError, 'main.cpp.o'):
            link.check(self.parent, self.failed)

    def test_individual_missing_entry_or_ingress_objects(self):
        for path in link.link_inputs(self.parent):
            row = copy.deepcopy(self.good)
            row['recompiled'].remove(path)
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'separately linked'):
                link.check(self.parent, row)

    def test_byte_identical_objects_can_be_reused_with_evidence(self):
        pins = record('memory-observation', 'intermediates.json')
        built = record('sip-recovery', 'intermediates.json')
        required = link.link_inputs(self.parent)
        stale = {path for path in required if pins[path] != self.failed['retained'][path]}
        self.assertEqual({Path(p).name for p in stale},
                         {'main.cpp.o', 'http_request.cpp.o', 'ingress_main.cpp.o'})
        with self.assertRaisesRegex(ValueError, 'main.cpp.o'):
            link.check(self.parent, self.failed, pins)
        row = copy.deepcopy(self.good)
        for name in required:
            row['recompiled'].remove(name)
            row['retained'][name] = built[name]
        self.assertEqual(link.check(self.parent, row, pins), [])
        gate.check_native_parent(row, 'HEAD', gate.ROOT)
        with self.assertRaisesRegex(ValueError, 'separately linked'):
            link.check(self.parent, row)
        for name in stale:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'separately linked'):
                link.check(self.parent, row, dict(pins, **{name: '0' * 64}))

    def test_cache_hits_require_matching_local_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            a, b, c = sorted(link.link_inputs(self.parent))[:3]
            pins = {k: hashlib.sha256(b'good').hexdigest() for k in (a, b, c)}
            for key, data in ((a, b'good'), (b, b'bad')):
                (directory / key).parent.mkdir(parents=True, exist_ok=True)
                (directory / key).write_bytes(data)
            self.assertEqual(link.reusable(self.parent, pins, directory), {a: pins[a]})
            self.assertFalse(link.reusable(self.parent, {}, directory))

    def test_matches_successive_incremental_records(self):
        stages = ['realtime-headroom', 'auxiliary-reservations', 'asset-transfer',
                  'worker-visibility', 'memory-observation', 'sip-recovery']
        for parent, child in zip(stages, stages[1:]):
            with self.subTest(stage=child):
                self.assertTrue(link.check(record(parent), record(child)))

    def test_cannot_substitute_or_drop_an_inherited_input(self):
        for field in ('prior', 'previous_archive', 'prior_protocol'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                link.check(self.parent, dict(self.good, **{field: '0' * 64}))
        for change in ['drop', 'substitute', 'add']:
            row = copy.deepcopy(self.good)
            kept = row['retained']
            path = next(iter(kept))
            if change == 'drop':
                del kept[path]
            else:
                kept[path if change == 'substitute' else 'extra.a'] = '0' * 64
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'Retained'):
                link.check(self.parent, row)

    def test_retained_object_can_move_to_rebuilt_only_once(self):
        row = copy.deepcopy(self.good)
        obj = next(p for p in row['retained'] if p.endswith('.o'))
        row['recompiled'].append(obj)
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            link.check(self.parent, row)
        del row['retained'][obj]
        link.check(self.parent, row)
        row['recompiled'].append(obj)
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            link.check(self.parent, row)

    def test_changed_files_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            row = dict(self.good)
            for name, field in link.OUTPUTS.items():
                path = root / Path(row['candidate_path']).parent / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.encode())
                row[field] = hashlib.sha256(path.read_bytes()).hexdigest()
            link.check_files(root, row)
            for name in link.OUTPUTS:
                path = root / Path(row['candidate_path']).parent / name
                path.write_bytes(b'old')
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Changed build'):
                    link.check_files(root, row)
                path.write_bytes(name.encode())
            with self.assertRaisesRegex(ValueError, 'local candidate'):
                link.check_files(root, dict(row, candidate_path='build/../q4t'))

    def test_gate_checks_only_incremental_pairs(self):
        gate.check_native_parent({}, 'HEAD', gate.ROOT)
        first = record('realtime-headroom')
        gate.check_native_parent(first, 'HEAD', gate.ROOT)
        with self.assertRaisesRegex(ValueError, 'previous_archive'):
            gate.check_native_parent(dict(first, previous_archive='0' * 64), 'HEAD', gate.ROOT)
        gate.check_native_parent(self.good, 'HEAD', gate.ROOT)
        with self.assertRaisesRegex(ValueError, 'main.cpp.o'):
            gate.check_native_parent(self.failed, 'HEAD', gate.ROOT)
        with self.assertRaisesRegex(ValueError, 'matching parent'):
            gate.check_native_parent(dict(self.good, prior='0' * 64), 'HEAD', gate.ROOT)


if __name__ == '__main__':
    unittest.main()
