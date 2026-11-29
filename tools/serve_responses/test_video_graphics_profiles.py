import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.serve_recovery import ledger, profile_live_reuse as reuse
from tools.serve_responses import video_graphics_profiles as graphics
from tools.serve_service import package


class VideoGraphicsHandoff(unittest.TestCase):
    def setUp(self):
        self.seed = package.read(graphics.SEED)

    def rows(self, ident, prior=None):
        original, inline = self.seed['baseline_resources']
        current = dict(copy.deepcopy(original), id=ident, previous_response_id=original['id'])
        current['output'][0]['content'][0]['text'] = json.dumps(self.seed['responses']['replay']['colors'])
        error = {'error': {'message': 'Not found'}}
        observed = [original, error, error, prior or inline, current, current]
        rows = []

        def capture(method, path, *, expected=200, client='alpha', body=None):
            result = observed[len(rows)]
            rows.append(dict(method=method, path=path, status=expected,
                             body=copy.deepcopy(body), client=client, response=copy.deepcopy(result)))
            return result

        graphics.workflow(capture, self.seed, prior)
        return rows

    def test_capacity_restores_exact_primary_response(self):
        primary = graphics.check(self.rows('resp_first'), self.seed)
        light = self.rows('resp_next', primary)
        self.assertEqual(graphics.check(light, self.seed, primary)['id'], 'resp_next')
        self.assertEqual(light[3]['path'], '/v1/responses/resp_first')
        with self.assertRaises(RuntimeError):
            graphics.check(light, self.seed)

    def test_reject_changed_owner_or_deleted_source(self):
        for k, field, v in [(1, 'client', 'alpha'), (2, 'status', 200), (3, 'method', 'POST')]:
            rows = self.rows('resp_first')
            rows[k][field] = v
            with self.subTest(k=k), self.assertRaises(RuntimeError):
                graphics.check(rows, self.seed)

    def test_reject_injected_answer_wrong_pixels_and_wrong_response(self):
        rows = self.rows('resp_first')
        del rows[4]['body']['previous_response_id']
        with self.assertRaises(RuntimeError):
            graphics.check(rows, self.seed)
        for index in (4, 5):
            rows = self.rows('resp_first')
            rows[index]['response']['output'][0]['content'][0]['text'] = '{"bottom_left":"blue"}'
            with self.subTest(index=index), self.assertRaises(RuntimeError):
                graphics.check(rows, self.seed)

    def test_receipt_requires_all_six_requests(self):
        rows = self.rows('resp_first')
        for invalid in (rows[:-1], rows + rows[:1]):
            with self.assertRaises(RuntimeError):
                graphics.check(invalid, self.seed)

    def test_stage_records_checkable_wire_and_checks_core(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(graphics.time, 'sleep'):
            phase = Path(tmp)/'primary'
            phase.mkdir()
            rows = self.rows('resp_first')
            stage = Mock(out=phase, plan={'name': 'primary'})
            stage.api.side_effect = [(r['status'], r['response']) for r in rows]
            graphics.business(stage)
            self.assertEqual(package.read(phase/graphics.RECEIPT), rows)
            self.assertEqual(stage.budget.call_count, graphics.CALLS)
            self.assertEqual(stage.same_model.call_count, 2)

    def test_migration_permits_exact_graphics_extension_and_rejects_loss(self):
        from tools.serve_recovery import profile_migration

        layers = dict(graphics_mode='copy', layer_order='lower-in-front',
                      alternate_group='lowest-enabled-id', timeline='movie',
                      background='black', frozen_conversion='q4t.cpu_video_png.v9')
        files = {'native_video': {'active_track_composition': layers,
                                  'codecs': ['h264', 'vp8', 'vp9']}}
        old = dict(file_inputs=files, unchanged=True)
        new = dict(old, file_inputs=reuse.graphics_file_inputs(files))
        self.assertTrue(profile_migration.explicit_extension(old, new))
        self.assertFalse(profile_migration.explicit_extension(new, old))
        self.assertFalse(profile_migration.explicit_extension(old, dict(new, unchanged=False)))
        for field in ('codecs', 'graphics_modes', 'frozen_conversion', 'graphics_conversion'):
            altered = copy.deepcopy(new)
            video = altered['file_inputs']['native_video']
            (video if field == 'codecs' else video['active_track_composition']).pop(field)
            with self.subTest(field=field):
                self.assertFalse(profile_migration.explicit_extension(old, altered))

    def test_exact_additive_video_migration(self):
        prior_layers = dict(layer_order='lower-in-front', graphics_mode='copy',
                            alternate_group='lowest-enabled-id', timeline='movie',
                            background='black', frozen_conversion='q4t.cpu_video_png.v9')
        prior = {'native_video': {'active_track_composition': prior_layers,
                                  'codecs': ['h264', 'vp8', 'vp9'], 'extra': True}}
        before = copy.deepcopy(prior)
        converted = reuse.graphics_file_inputs(prior)['native_video']
        self.assertEqual(prior, before)
        self.assertTrue(converted['extra'])
        self.assertEqual(converted['codecs'], ['h264', 'vp8', 'vp9', 'quicktime-raw-argb'])
        self.assertEqual(converted['active_track_composition']['frozen_conversion'],
                         'q4t.cpu_video_png.v9')
        self.assertEqual(converted['active_track_composition']['graphics_conversion'],
                         'q4t.cpu_video_png.v10')
        self.assertEqual(len(converted['active_track_composition']['graphics_modes']), 9)
        prior_layers['layer_order'] = 'higher-in-front'
        with self.assertRaises(ledger.LedgerError):
            reuse.graphics_file_inputs(prior)


if __name__ == '__main__':
    unittest.main()
