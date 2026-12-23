"""Tie each released capacity to its measured workflow and submitted form."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-workflow-browser-20261208')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


class WorkflowFormQualification(unittest.TestCase):
    def test_packaged_capacity_uses_its_own_observation(self):
        receipts = read('forms-profile-observations.json')
        packages = read('forms-packages.json')
        for role, track, fmt in (
                ('primary', 'candidate', live.CHATKIT_WORKFLOW_BROWSER_PRIMARY_RECORD),
                ('fallback', 'retained', live.CHATKIT_WORKFLOW_BROWSER_RETAINED_RECORD)):
            receipt, witnesses, accepted, *_ = live.CHATKIT_WORKFLOW_BROWSER_PREDECESSORS[fmt]
            self.assertEqual(set(witnesses), {'primary', 'light'})
            self.assertEqual(receipts[track]['acceptance_sha256'], accepted)
            for capacity, obs in receipts[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    digest = ledger.digest(obs)
                    self.assertEqual(digest, witnesses[capacity])
                    self.assertEqual(obs['engine'], packages[role]['binary'])
                    self.assertEqual(obs['protocol'], packages[role]['protocol'])
                    self.assertTrue(obs['lease_cleanup'])
                    self.assertIs(obs['customer']['form_returned'], True)
                    value = dict(format=fmt, profile=capacity,
                                 identity=dict(binary_sha256=obs['engine'], protocol_sha256=obs['protocol']),
                                 environment=dict(lease_result_sha256=obs['lease_sha256']),
                                 business=dict(live=dict(observation=obs, acceptance_sha256=accepted,
                                                        evidence_sha256={receipt: digest})))
                    self.assertEqual(live.chatkit_workflow_browser_witness(value), obs)
                    for scope, key, changed in (('customer', 'form_returned', False),
                                                ('observation', 'lease_cleanup', False),
                                                ('environment', 'lease_result_sha256', '0' * 64)):
                        mutated = copy.deepcopy(value)
                        row = mutated['business']['live']['observation']
                        target = {'customer': row['customer'], 'observation': row,
                                  'environment': mutated['environment']}[scope]
                        target[key] = changed
                        with self.assertRaises(ValueError):
                            live.chatkit_workflow_browser_witness(mutated)

    def test_tool_value_and_raw_answer_match_across_every_entry(self):
        for kind in ('native', 'managed'):
            report = read('forms-' + kind + '.json')
            archive = json.loads(gzip.decompress((EVIDENCE / report['recorded_archive']).read_bytes()))
            for group_name, group in report['groups'].items():
                for capacity, member in group['members'].items():
                    with self.subTest(kind=kind, group=group_name, capacity=capacity):
                        receipt = member['workflow']['structured_output']
                        text = member['raw_publication_text']
                        revision = group['source_revision']
                        self.assertEqual(receipt['outcome'], 'output_text')
                        self.assertEqual(receipt['value'], {'publication_revision': revision})
                        self.assertEqual(json.loads(text, object_pairs_hook=list),
                                         [('publication_revision', revision)])
                        self.assertEqual(receipt['content_sha256'], hashlib.sha256(text.encode()).hexdigest())
                        capture = archive[group_name][capacity]
                        fill, = [c for c in member['calls'] if
                                 c.get('operation') == 'threads.add_client_tool_output' and
                                 c.get('file', '').startswith('wire/')]
                        events = [json.loads(line[6:]) for line in capture[fill['file']]['body'].splitlines()
                                  if line.startswith('data: ')]
                        call, = [e['item'] for e in events if e['type'] == 'thread.item.replaced'
                                 and e['item']['type'] == 'client_tool_call']
                        self.assertEqual(call['name'], 'read_project_publication')
                        self.assertEqual(call['status'], 'completed')
                        self.assertEqual(call['output'], {'publication_revision': revision, 'desired': 'STOPPED'})
                        message, = [e['item'] for e in events if e['type'] == 'thread.item.done'
                                    and e['item']['id'] == receipt['item']]
                        self.assertEqual(''.join(c['text'] for c in message['content']), text)

    def test_default_service_resumes_the_real_form(self):
        packages = read('forms-packages.json')
        result = read('forms-managed.json')
        self.assertNotEqual(packages['primary']['binary'], packages['fallback']['binary'])
        self.assertEqual((result['model_starts'], result['client_requests'],
                          result['form_answers'], result['project_answers']), (2, 72, 2, 2))
        self.assertEqual((result['arithmetic_answers'], result['typed_management_reads']), (6, 48))
        packed = (EVIDENCE / result['recorded_archive']).read_bytes()
        self.assertEqual(hashlib.sha256(packed).hexdigest(), result['wire_sha256'])
        pages = json.loads(gzip.decompress(packed))['packages']
        for role in ('primary', 'fallback'):
            with self.subTest(role=role):
                sealed = packages[role]
                observed = result['packages'][role]
                self.assertEqual(observed['manifest'], sealed['manifest_sha256'])
                self.assertEqual(observed['binary'], sealed['binary'])
                self.assertEqual(observed['generation'], 1)
                client = result['groups']['packages']['members'][role]
                self.assertEqual(client['publication_answer'], '510')
                self.assertEqual(client['workflow_arithmetic'], '42')
                self.assertEqual(client['form_answer'], client['submitted_value'])
                form_id = client['form_id']
                managed = []
                for call in client['calls']:
                    name = call.get('file', '')
                    if (name.startswith('form-wire/') and 'operation' not in call
                            and call['mime'] == 'application/json'):
                        body = pages[role][name]['body'].encode()
                        self.assertEqual(hashlib.sha256(body).hexdigest(), call['sha256'])
                        items = json.loads(body)['data']
                        form, = [x for x in items if x['id'] == form_id]
                        managed.append(form)
                pending, answered = managed
                self.assertEqual((pending['status'], answered['status']), ('in_progress', 'completed'))
                self.assertEqual(pending['arguments'], answered['arguments'])
                self.assertEqual(pending['call_id'], answered['call_id'])
                self.assertEqual(answered['call_id'], client['form_call'])
                self.assertIsNone(pending['output'])
                field, = json.loads(answered['output'])['inputs']
                self.assertEqual(field['answer'], {'values': [client['submitted_value']], 'skipped': False})
