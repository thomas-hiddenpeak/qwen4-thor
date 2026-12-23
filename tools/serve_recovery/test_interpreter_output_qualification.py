"""Verify the typed interpreter outputs recorded by each qualified engine."""
import copy
import csv
import gzip
import hashlib
import json
from pathlib import Path
import tarfile
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-responses-interpreter-visibility-20261209')


def read(file):
    return json.loads((EVIDENCE / file).read_bytes())


class InterpreterOutputQualification(unittest.TestCase):
    def test_original_wire_honors_each_request(self):
        main = read('business.json')
        extra = read('additional-capacities.json')
        for filename, receipt, roles, key in (
                ('responses.tar.gz', main['captures'], main['roles'], 'exchanges'),
                ('additional-responses.tar.gz', extra['archive'], extra['roles'], 'checks')):
            path = EVIDENCE / filename
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), receipt['sha256'])
            with tarfile.open(path, 'r:gz') as archive:
                self.assertEqual(len(archive.getnames()), receipt['members'])
                for role, program in roles.items():
                    for name, exchange in program[key].items():
                        with self.subTest(archive=filename, role=role, request=name):
                            raw = archive.extractfile(f'{role}/{name}.wire').read()
                            self.assertEqual(hashlib.sha256(raw).hexdigest(), exchange['wire_sha256'])
                            if exchange['stream']:
                                events = [json.loads(line[6:]) for line in raw.splitlines()
                                          if line.startswith(b'data: {')]
                                self.assertEqual(events[-1]['type'], 'response.completed')
                                response = events[-1]['response']
                                completed = [event['item'] for event in events
                                             if event['type'] == 'response.output_item.done' and
                                             event['item']['type'] == 'code_interpreter_call']
                            else:
                                response = json.loads(raw)
                                completed = []
                            self.assertEqual(response['status'], 'completed')
                            calls = [item for item in response['output']
                                     if item['type'] == 'code_interpreter_call']
                            self.assertEqual(len(calls), 1)
                            if exchange['stream']:
                                self.assertEqual(completed, calls)
                            selected = exchange['selected' if key == 'exchanges' else 'visible']
                            expected = ([{'type': 'logs', 'logs': program['revision'] + '\n'}]
                                        if selected else None)
                            self.assertEqual(calls[0]['outputs'], expected)
                            self.assertEqual(calls[0]['status'], 'completed')

    def test_release_profiles_bind_selection_and_prior_admission_outcome(self):
        records = read('profile-observations.json')
        main = read('business.json')
        extra = read('additional-capacities.json')
        for role, track, fmt in (
                ('primary', 'candidate', live.INTERPRETER_OUTPUT_PRIMARY_RECORD),
                ('fallback', 'retained', live.INTERPRETER_OUTPUT_RETAINED_RECORD)):
            receipt, digests, approved, *_ = live.INTERPRETER_OUTPUT_PREDECESSORS[fmt]
            self.assertEqual(records[track]['acceptance_sha256'], approved)
            for capacity, observed in records[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    first = main['roles'][role]
                    wires = (first['exchanges'] if capacity == first['capacity']
                             else extra['roles'][role]['checks'])
                    self.assertEqual(observed['customer']['wire_sha256'], ledger.digest(wires))
                    self.assertEqual(observed['engine'], first['engine'])
                    original_lease = ('COMMAND_FAILED' if (role, capacity) == ('primary', 'light')
                                      else 'COMPLETED')
                    self.assertEqual(observed['customer']['physical_lease_status'], original_lease)
                    record = dict(format=fmt, profile=capacity,
                                  identity=dict(binary_sha256=observed['engine'],
                                                protocol_sha256=observed['protocol']),
                                  environment=dict(lease_result_sha256=observed['lease_sha256']),
                                  business=dict(live=dict(observation=observed,
                                                          evidence_sha256={receipt: digests[capacity]},
                                                          acceptance_sha256=approved)))
                    self.assertEqual(live.interpreter_output_witness(record), observed)
                    for field, value in (('default_logs_hidden', False),
                                         ('retrieved_original_output', False),
                                         ('foreign_status', 200), ('wire_sha256', None)):
                        changed = copy.deepcopy(record)
                        changed['business']['live']['observation']['customer'][field] = value
                        with self.assertRaises(ValueError):
                            live.interpreter_output_witness(changed)


    def test_six_sdks_read_the_direct_interpreter_streams(self):
        from tools.serve_audit import interpreter_event_evidence as events

        root = EVIDENCE.parents[2]
        folder = EVIDENCE / 'events'
        receipt = read('events/receipt.json')
        packed = events.checked_bytes(folder / 'observations.json.gz', receipt['observations_sha256'])
        observed = json.loads(gzip.decompress(packed))
        matrix, summary = events.render(root, observed)
        self.assertEqual(events.checked_bytes(folder / 'matrix.csv', receipt['matrix_sha256']), matrix)
        self.assertEqual(summary, receipt['summary'])
        self.assertEqual((summary['previous_wire_types'], summary['wire_types']), (38, 43))
        self.assertEqual((summary['measured_event_types'], summary['declared_types']), (48, 59))
        self.assertEqual((summary['sdk_requests'], summary['sdk_frames']), (12, 216))
        rows = csv.DictReader(matrix.decode().splitlines())
        self.assertEqual(len({r['event'] for r in rows if r['wire_cases']}), summary['wire_types'])
        changed = copy.deepcopy(observed)
        frames = changed['python-2.8.1']['cases']['primary']['events']
        step = next(frame for frame in frames if frame['value']['type'] == events.LIFECYCLE[1])
        step['value']['delta'] = ''
        with self.assertRaisesRegex(ValueError, 'changed fields'):
            events.render(root, changed)

    def test_interpreter_events_must_match_the_completed_code_and_log_selection(self):
        from tools.serve_audit import interpreter_event_evidence as events

        cases = events.captures(EVIDENCE.parents[2])
        revision = read('business.json')['before_revision']
        source = cases['fallback'][2]
        with self.assertRaisesRegex(ValueError, 'visibility'):
            events.check_call(source, False, revision)
        for key, kind in (('delta', events.LIFECYCLE[1]), ('code', events.LIFECYCLE[2]),
                          ('item_id', events.LIFECYCLE[3])):
            with self.subTest(field=key):
                changed = copy.deepcopy(source)
                next(e for e in changed if e['type'] == kind)[key] = 'different'
                with self.assertRaises(ValueError):
                    events.check_call(changed, True, revision)

    def test_combined_matrix_preserves_the_evidence_for_each_sdk(self):
        from tools.serve_audit import interpreter_event_evidence as events

        root = EVIDENCE.parents[2]
        folder = EVIDENCE / 'events'
        receipt = read('events/combined.json')
        encoded = events.checked_bytes(folder / 'observations.json.gz',
                                       receipt['observations_sha256'])
        matrix, summary = events.render(root, json.loads(gzip.decompress(encoded)), with_mcp=True)
        self.assertEqual(matrix, events.checked_bytes(folder / 'combined.csv', receipt['matrix_sha256']))
        self.assertEqual(summary, receipt['summary'])
        self.assertEqual((summary['wire_types'], summary['measured_event_types'],
                          summary['declared_types']), (44, 49, 59))

        def rows(text):
            return {(r['event'], r['sdk']): r for r in csv.DictReader(text.splitlines())}

        interpreter = rows((folder / 'matrix.csv').read_text())
        mcp = rows((EVIDENCE.parent / 'serve-optional-mcp-isolation-20261209/matrix.csv').read_text())
        combined = rows(matrix.decode())
        self.assertEqual(interpreter.keys(), mcp.keys())
        self.assertEqual(combined.keys(), mcp.keys())
        self.assertEqual(len(combined), 59 * 6)
        for key, row in combined.items():
            for field in ('wire_cases', 'sdk_capture_cases', 'journal_cases',
                          'reader_outcomes', 'compatible_reader_cases'):
                with self.subTest(event=key[0], sdk=key[1], field=field):
                    expected = set(interpreter[key][field].split()) | set(mcp[key][field].split())
                    if field == 'reader_outcomes' and len(expected) > 1:
                        expected.discard('no_capture')
                    self.assertEqual(set(row[field].split()), expected)


if __name__ == '__main__':
    unittest.main()
