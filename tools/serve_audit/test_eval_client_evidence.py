"""Bind the Evals matrix to the observed requests, cursor owners and issued programs."""
import copy
import csv
import gzip
import io
import json
import unittest

from . import eval_client_evidence as evidence
from .sdk_business_evidence import EVIDENCE, Catalog


class EvalClientEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = EVIDENCE / evidence.DIRECTORY
        cls.record = evidence.read(cls.directory / 'business.json')
        cls.wire = json.loads(gzip.decompress((cls.directory / 'wire.json.gz').read_bytes()))
        cls.catalog = Catalog.published()
        cls.sdk = 'python-3.55.1'

    def test_published_matrix_preserves_unobserved_cells(self):
        parent = (EVIDENCE / evidence.PARENT / 'matrix.csv').read_text()
        table, result = evidence.annotate(self.directory, parent)
        self.assertEqual(table, (self.directory / 'matrix.csv').read_text())
        self.assertEqual(result, evidence.read(self.directory / 'matrix.json'))
        self.assertEqual(result['strict_eval_method_pairs'], 72)
        self.assertEqual(result['eval_cursor_campaign_pairs'], 31)
        changes = {'typed_business_validation': 0, 'post_recovery_http': 0}
        for old, new in zip(csv.DictReader(io.StringIO(parent)), csv.DictReader(io.StringIO(table)), strict=True):
            for field in old:
                if old[field] == new[field]:
                    continue
                self.assertIn(field, changes)
                self.assertTrue(new[field].startswith(old[field]))
                changes[field] += 1
        self.assertEqual(list(changes.values()), [72, 31])

    def test_only_observed_recovery_results_are_credited(self):
        seen = set()
        outcomes = evidence.resumed(self.directory, self.wire['managed'], self.record, self.catalog, seen)
        self.assertEqual(len(seen), 49)
        self.assertEqual(sum(sum(counts.values()) for counts in outcomes.values()), 31)
        for sdk in evidence.CLIENTS:
            self.assertEqual(outcomes['GET', '/evals/{eval_id}/runs/{run_id}', sdk], {404: 1})
        self.assertEqual(outcomes['POST', '/chat/completions', self.sdk], {200: 1})
        self.assertEqual(sum(verb == 'POST' for verb, _, _ in outcomes), 1)

    def test_standalone_delivery_matches_the_clients_used_on_device(self):
        cpu = evidence.read(self.directory / 'cpu.json')
        standalone = evidence.read(self.directory / 'standalone.json')
        self.assertEqual(standalone['archive_sha256'], cpu['standalone_archive_sha256'])
        self.assertEqual(standalone['replayed_sdk_pages'], dict.fromkeys(evidence.CLIENTS, 2))
        sums = {}
        for line in (self.directory / 'client-files.sha256').read_text().splitlines():
            digest, name = line.split('  ')
            self.assertNotIn(name, sums)
            self.assertEqual(digest, self.record['source_files'][name])
            sums[name] = digest
        self.assertEqual(len(sums), standalone['files'])
        self.assertEqual(sums, cpu['standalone_file_sha256'])

    def test_reject_changed_owner_outcome_filters_and_historical_grade(self):
        for change in ('owner', 'filter', 'cursor', 'grade', 'nullable', 'trace', 'pid', 'recorded_pid'):
            with self.subTest(change=change):
                phases = copy.deepcopy(self.wire['managed'])
                record = copy.deepcopy(self.record)
                client = phases['fallback'][self.sdk]
                calls = client['calls']
                if change == 'owner':
                    calls[4]['status'] = 200
                elif change == 'filter':
                    calls[1]['query'] = calls[1]['query'].replace('status=completed', 'status=failed')
                elif change == 'cursor':
                    calls[0]['query'] += '&after=other'
                elif change == 'grade':
                    calls[2]['reply']['data'][0]['id'] = 'outputitem_other'
                elif change == 'nullable':
                    del calls[2]['reply']['data'][0]['sample']['error']
                elif change == 'trace':
                    calls[4]['id'] = phases['primary'][self.sdk]['calls'][0]['id']
                elif change == 'pid':
                    client['pid'] += 1
                else:
                    record['managed']['after'][self.sdk] += 1
                with self.assertRaises(ValueError):
                    evidence.resumed(self.directory, phases, record, self.catalog, set())

    def test_required_metadata_and_cursor_envelope_are_verified_on_tls(self):
        for kind in ('eval', 'eval.run', 'list'):
            with self.subTest(kind=kind):
                wire = copy.deepcopy(self.wire['tls'])
                rows = wire[self.sdk]['requests']
                body = next(row['reply'] for row in rows if row['reply'].get('object') == kind)
                if kind == 'list':
                    body['last_id'] = 'wrong_last_record'
                else:
                    del body['metadata']
                    if kind == 'eval':
                        del rows[1]['reply']['metadata']  # The initial GET must match the created definition.
                with self.assertRaises(ValueError):
                    evidence.lifecycle(self.directory, wire, self.record, self.catalog, set())
