import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

from tools.serve_audit import citation_evidence as audit


EVIDENCE = Path(__file__).resolve().parents[2] / 'docs/evidence'
SOURCE = EVIDENCE / audit.CAMPAIGN
PARENT = EVIDENCE / 'serve-sdk-client-errors-20261205/matrix.csv'


class CitationMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = PARENT.read_text()
        cls.clients = list(json.loads((SOURCE / 'sdk-citations.json').read_bytes())['clients'])

    def test_verified_rows_preserve_previous_error_and_recovery_context(self):
        table, counts = audit.annotate(SOURCE, self.baseline, self.clients)
        self.assertEqual(counts, json.loads((SOURCE / 'citation-matrix.json').read_bytes()))
        self.assertEqual(table, (SOURCE / 'matrix.csv').read_text())
        rows = list(csv.DictReader(io.StringIO(table)))
        old = list(csv.DictReader(io.StringIO(self.baseline)))
        self.assertEqual(len(rows), len(old))
        for row, prior in zip(rows, old, strict=True):
            changed = row['cited_response_stream_read']
            self.assertEqual(bool(changed), (row['method'], row['path']) == ('GET', audit.RETRIEVE))
            for key, value in prior.items():
                if key in ('device_error_context', 'replayed_sdk_error'):
                    self.assertEqual(row[key].split()[:len(value.split())], value.split())
                else:
                    self.assertEqual(row[key], value)
        self.assertEqual(counts['cited_response_tls_pairs'], 6)
        self.assertEqual(counts['citation_device_errors'], 2)
        self.assertEqual(counts['citation_replayed_errors'], 12)

    def test_a_mismatched_reader_must_not_be_added_to_coverage(self):
        with tempfile.TemporaryDirectory() as temp:
            case = Path(temp)
            for name in ('sdk-citation-wires.json.gz', 'replica-lag-business.json'):
                (case / name).symlink_to(SOURCE / name)
            for error in ('old-dialect', 'duplicate-trace', 'different-client', 'wrong-body',
                          'loopback-as-native', 'wrong-source'):
                with self.subTest(error=error):
                    data = json.loads((SOURCE / 'sdk-citations.json').read_bytes())
                    old = data['clients']['python-2.8.1']
                    new = data['clients']['python-3.55.1']
                    if error == 'old-dialect':
                        old['retention'] = 'in_memory'
                    elif error == 'duplicate-trace':
                        old['tls_request']['trace'] = new['tls_request']['trace']
                    elif error == 'different-client':
                        old['tls_request']['package'] = new['tls_request']['package']
                    elif error == 'wrong-body':
                        old['loopback_response_sha256'][3] = new['tls_request']['sha256']
                    elif error == 'loopback-as-native':
                        data['loopback']['native_requests'] = 1
                    else:
                        old['source'] = 'https://www.mediawiki.org/'
                    (case / 'sdk-citations.json').write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        audit.annotate(case, self.baseline, self.clients)


if __name__ == '__main__':
    unittest.main()
