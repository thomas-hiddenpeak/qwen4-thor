"""Review the CPU fixture trace and exercise rejection paths. No HTTP calls."""
import base64
from collections import Counter
from copy import deepcopy
import gzip
from hashlib import sha256
import json
import unittest
from unittest.mock import Mock

from tools.serve_audit import file_receipt_handoff as handoff
from tools.serve_audit.creation_recovery_matrix import EVIDENCE


def edit_body(row, **changes):
    body = json.loads(base64.b64decode(row['body']))
    body.update(changes)
    row['body'] = base64.b64encode(json.dumps(body).encode()).decode()


def live(stage):
    caps = {k: dict(creation_receipt=v) for k, v in stage['receipts'].items()}
    caps['uploads'].update(endpoint='/v1/uploads', create=True, cancel=True, complete=True, parts=True)
    return caps


def synthetic_bindings(stages):
    """Only exercise the packaging adapter. These hashes identify no real package."""
    def digest(label):
        return sha256(('unit-test-only-' + label).encode()).hexdigest()

    packages, boots, wires = {}, [], []
    for role, stage in zip(('primary', 'fallback', 'primary'), stages, strict=True):
        packages[role] = dict(role=role, manifest_sha256=digest(role), binary=digest('engine'),
                              protocol=digest('protocol'), ingress_sha256=digest('ingress'))
        wire = json.dumps(live(stage)).encode()
        wires.append(wire)
        boots.append(dict(role=role, manifest=digest(role), engine=digest('engine'),
                          protocol=digest('protocol'), ingress=digest('ingress'),
                          status='PASS', starts=1, model_exit=0, ports_free=True,
                          registered_unchanged=True, capabilities=sha256(wire).hexdigest(),
                          http_calls=len(stage['requests']), business=dict(file_receipts=stage)))
    return packages, boots, wires


class FileReceiptHandoff(unittest.TestCase):
    def setUp(self):
        path = EVIDENCE/'serve-file-receipt-handoff-20261217/observations.json.gz'
        self.stages = json.loads(gzip.decompress(path.read_bytes()))['stages']
        path = EVIDENCE/'serve-file-cancel-handoff-20261223/observations.json.gz'
        self.current = json.loads(gzip.decompress(path.read_bytes()))['stages']

    def test_both_directions_and_completed_upload(self):
        state = handoff.review(self.stages)
        self.assertEqual([len(r['requests']) for r in self.stages], [3, 15, 15])
        self.assertEqual(Counter(r['status'] for s in self.stages for r in s['requests']),
                         {200: 20, 409: 13})
        for i in (0, 1):
            self.assertEqual(state[i]['created']['upload']['id'], state[i+1]['finished']['id'])
            self.assertEqual(state[i+1]['finished']['status'], 'completed')

    def test_missing_capabilities_or_bad_previous_trace_sends_nothing(self):
        first = self.stages[0]
        send = Mock()
        caps = {k: dict(creation_receipt=v) for k, v in first['receipts'].items()}
        for changed in ({}, dict(caps, uploads={}), dict(caps, files={}),
                        dict(caps, uploads=dict(creation_receipt=dict(first['receipts']['uploads'],
                                                                       operations=['create'])))):
            with self.assertRaises(ValueError):
                handoff.exercise(first['run_id'], [], changed, send)
        with self.assertRaises(ValueError):
            handoff.exercise(first['run_id'], [dict(first, requests=[])], caps, send)
        with self.assertRaises(ValueError):
            handoff.exercise(first['run_id'], self.stages, caps, send)
        send.assert_not_called()

    def reject(self, index, edit):
        for stage in (1, 2):
            changed = deepcopy(self.stages)
            edit(changed[stage]['requests'][index])
            with self.subTest(stage=stage, request=index), self.assertRaises(ValueError):
                handoff.review(changed)

    def test_swapped_identity_and_wrong_parent_fail_either_way(self):
        for i in (0, 3, 6):
            self.reject(i, lambda r: edit_body(r, id='other'))
        self.reject(6, lambda r: edit_body(r, upload_id='other'))
        self.reject(9, lambda r: edit_body(r, status='pending'))

    def test_replay_must_keep_selector_owner_body_and_key(self):
        self.reject(0, lambda r: r['request'].update(path='/v1/files'))
        self.reject(2, lambda r: r['request'].update(tenant='alpha'))
        self.reject(4, lambda r: r['request'].update(sha256='0'*64))
        self.reject(6, lambda r: r['request']['headers'].pop('Idempotency-Key'))

    def test_conflicts_and_unknown_receipts_cannot_retry(self):
        for i in (1, 2, 4, 5, 7, 8):
            self.reject(i, lambda r: r.update(retry=None))
            self.reject(i, lambda r: r.update(status=200))
            self.reject(i, lambda r: edit_body(r, error=dict(code='unexpected')))

    def test_original_and_merged_content_and_repeated_completion(self):
        for i in (10, 11):
            self.reject(i, lambda r: r.update(body=''))
        row = self.stages[2]['requests'][-1]
        edit_body(row, file=dict(json.loads(base64.b64decode(row['body']))['file'], id='file_'+'0'*32))
        with self.assertRaisesRegex(ValueError, 'Repeated completion'):
            handoff.review(self.stages)

    def test_incomplete_reordered_or_extra_requests(self):
        for bad in (self.stages[:2], self.stages[::-1],
                    [self.stages[0], self.stages[0], self.stages[2]]):
            with self.assertRaises(ValueError):
                handoff.review(bad)
        last = self.stages[-1]['requests']
        last.append(last[-1])
        with self.assertRaisesRegex(ValueError, 'extra requests'):
            handoff.review(self.stages)

    def test_old_receipts_cannot_qualify_or_mix_with_the_new_plan(self):
        with self.assertRaisesRegex(ValueError, 'format'):
            handoff.review_pair(*synthetic_bindings(self.stages))
        for stage in (0, 1, 2):
            for version in (None, 'q4t-file-handoff-v1'):
                changed = deepcopy(self.current)
                if version is None:
                    del changed[stage]['format']
                else:
                    changed[stage]['format'] = version
                with self.assertRaises(ValueError):
                    handoff.review_pair(*synthetic_bindings(changed))
        send = Mock()
        caps = live(self.current[0])
        for flag in ('cancel', 'create', 'parts', 'complete'):
            changed = deepcopy(caps)
            changed['uploads'][flag] = False
            with self.assertRaisesRegex(ValueError, 'operations'):
                handoff.exercise(self.current[0]['run_id'], [], changed, send, cancel=send)
        with self.assertRaisesRegex(ValueError, 'transport'):
            handoff.exercise(self.current[0]['run_id'], [], caps, send)
        with self.assertRaisesRegex(ValueError, 'format'):
            handoff.exercise(self.stages[0]['run_id'], self.stages[:1], caps, send, cancel=send)
        send.assert_not_called()

    def test_two_lost_cancellations_and_one_return_check(self):
        self.assertEqual([len(stage['requests']) for stage in self.current], [6, 21, 19])
        previous = []
        for i, stage in enumerate(self.current):
            rows = iter(stage['requests'])
            dropped = []

            def send(tenant, method, path, headers, body, *, discard=False):
                row = next(rows)
                self.assertIs(discard, path.endswith('/cancel'))
                self.assertEqual((tenant, method, path), tuple(row['request'][k] for k in ('tenant','method','path')))
                if discard:
                    self.assertEqual((tenant, method, headers, body), ('alpha', 'POST', {}, None))
                    dropped.append(path)
                    return row['status'], row['retry'], None
                return row['status'], row['retry'], base64.b64decode(row['body'])

            result = handoff.exercise(stage['run_id'], previous, live(stage), send,
                                      cancel=lambda *args: send(*args, discard=True))
            self.assertEqual(result, stage)
            self.assertEqual(len(dropped), int(i < 2))
            self.assertIsNone(next(rows, None))
            previous.append(result)
        states = handoff.review_pair(*synthetic_bindings(previous))
        for side in (0, 1):
            self.assertEqual(states[side+1]['cancelled'],
                             dict(states[side]['cancelling']['upload'], status='cancelled'))

    def test_reject_nonloss_duplicate_cancellation_or_reused_target(self):
        for i, start in ((0, 3), (1, 18)):
            rows = self.current[i]['requests']
            target = json.loads(base64.b64decode(rows[1 if not i else 13]['body']))['id']
            for change in ('read', 'status', 'lost', 'extra', 'missing', 'wrong', 'reused', 'part'):
                changed = deepcopy(self.current)
                batch = changed[i]['requests']
                cancel = batch[start+2]
                if change == 'read':
                    cancel['body'] = ''
                if change == 'status':
                    cancel['status'] = 503
                if change == 'lost':
                    del cancel['request']['discard_body']
                if change == 'extra':
                    batch.append(cancel)
                if change == 'missing':
                    batch.pop()
                if change == 'wrong':
                    cancel['request']['path'] = '/v1/uploads/' + target + '/cancel'
                if change == 'reused':
                    edit_body(batch[start], id=target)
                    edit_body(batch[start+1], upload_id=target)
                    cancel['request']['path'] = '/v1/uploads/' + target + '/cancel'
                if change == 'part':
                    edit_body(batch[start+1], upload_id=target)
                with self.subTest(stage=i, change=change), self.assertRaises(ValueError):
                    handoff.review(changed)

    def test_confirm_original_id_owner_and_part_closure_in_both_directions(self):
        for i in (1, 2):
            for edit in ('id', 'status', 'file', 'count', 'key', 'path', 'close', 'retry', 'tenant', 'peer', 'duplicate'):
                changed = deepcopy(self.current)
                lookup, closed, peer = changed[i]['requests'][15:18]
                if edit == 'id':
                    edit_body(lookup, id='upload_'+'0'*32)
                if edit == 'status':
                    edit_body(lookup, status='pending')
                if edit == 'file':
                    edit_body(lookup, file={})
                if edit == 'count':
                    edit_body(lookup, bytes=9.0)
                if edit == 'key':
                    lookup['request']['headers']['Idempotency-Key'] = 'other'
                if edit == 'path':
                    lookup['request']['path'] = '/v1/uploads'
                if edit == 'close':
                    edit_body(closed, error=dict(code='upload_not_found'))
                if edit == 'retry':
                    closed['retry'] = 'true'
                if edit == 'tenant':
                    peer['request']['tenant'] = 'alpha'
                if edit == 'peer':
                    peer['status'] = 200
                if edit == 'duplicate':
                    raw = base64.b64decode(lookup['body'])
                    lookup['body'] = base64.b64encode(b'{"status":"pending",' + raw[1:]).decode()
                with self.subTest(stage=i, edit=edit), self.assertRaises(ValueError):
                    handoff.review_pair(*synthetic_bindings(changed))
        edit_body(self.current[2]['requests'][-1], status='pending')
        with self.assertRaisesRegex(ValueError, 'reopened'):
            handoff.review(self.current)

    def test_peer_error_cannot_carry_owner_data_despite_expected_status_and_code(self):
        for i in (1, 2):
            for edit in ('result', 'param', 'message', 'type', 'extension'):
                changed = deepcopy(self.current)
                rows = changed[i]['requests']
                upload = json.loads(base64.b64decode(rows[15]['body']))
                peer = rows[17]
                error = json.loads(base64.b64decode(peer['body']))['error']
                if edit == 'result':
                    edit_body(peer, upload=upload)
                else:
                    if edit == 'param':
                        error['param'] = upload['id']
                    if edit == 'message':
                        error['message'] += ' ' + upload['id']
                    if edit == 'type':
                        error['type'] = 'server_error'
                    if edit == 'extension':
                        error['object'] = upload
                    edit_body(peer, error=error)
                with self.subTest(stage=i, edit=edit), self.assertRaisesRegex(ValueError, 'refusal'):
                    handoff.review_pair(*synthetic_bindings(changed))

    def test_pair_requires_two_qualified_manifests_and_three_clean_boots(self):
        packages, boots, wires = synthetic_bindings(self.current)
        self.assertEqual(handoff.review_pair(packages, boots, wires), handoff.review(self.current))
        for key, value in (('role', 'primary'), ('manifest', boots[0]['manifest']),
                           ('ingress', '0'*64), ('engine', '0'*64), ('protocol', '0'*64),
                           ('starts', 2), ('ports_free', False), ('model_exit', 1),
                           ('status', 'FAIL'), ('registered_unchanged', False), ('http_calls', 20)):
            changed = deepcopy(boots)
            changed[1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                handoff.review_pair(packages, changed, wires)
        packages['fallback']['manifest_sha256'] = packages['primary']['manifest_sha256']
        with self.assertRaisesRegex(ValueError, 'distinct manifests'):
            handoff.review_pair(packages, boots, wires)

    def test_pair_rechecks_actual_capabilities_on_every_start(self):
        packages, boots, wires = synthetic_bindings(self.current)
        wire = json.loads(wires[2])
        wire['uploads']['cancel'] = False
        wires[2] = json.dumps(wire).encode()
        boots[2]['capabilities'] = sha256(wires[2]).hexdigest()
        with self.assertRaisesRegex(ValueError, 'Missing Upload operations'):
            handoff.review_pair(packages, boots, wires)
        wires[2] = b'{}'
        with self.assertRaisesRegex(ValueError, 'Mismatched live capabilities'):
            handoff.review_pair(packages, boots, wires)
        boots[2]['capabilities'] = sha256(wires[2]).hexdigest()
        with self.assertRaisesRegex(ValueError, 'Missing files receipts'):
            handoff.review_pair(packages, boots, wires)
