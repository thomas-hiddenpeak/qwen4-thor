"""Bind the async allocator's real scope, device lease and rollback role."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


PROOF = (Path(__file__).resolve().parents[2] /
         'docs/evidence/serve-private-async-pool-20261202/capacity.json')
POOL = dict(profile='q4t-linked-cuda-async-pool-v1', scope='linked_cudaMallocAsync',
            device_default_changed=False, graph_capture='reject_when_capped',
            whole_server_ram_limit=False)


def capacity(role):
    raw = PROOF.read_bytes()
    observation = json.loads(raw)['roles'][role]
    return dict(profile=role, identity=dict(binary_sha256=observation['engine'],
                                            protocol_sha256=observation['protocol']),
                environment=dict(lease_result_sha256=observation['lease_sha256']),
                business=dict(live=dict(observation=observation,
                    acceptance_sha256=hashlib.sha256(raw).hexdigest(),
                    evidence_sha256={live.ASYNC_POOL_RECEIPT: ledger.digest(observation)})))


class AsyncPoolQualification(unittest.TestCase):
    def test_both_roles_preserve_default_and_opt_in_workloads(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                observed = live.async_pool_witness(capacity(role))['business']
                self.assertEqual(observed['prior_role_record'], live.MEDIAWIKI_REVIEWED[role])
                self.assertEqual(observed['actual_default_pool']['effective_limit_bytes'], 0)
                self.assertEqual(observed['opt_in_limit_bytes'], 1 << 30)
                self.assertGreater(observed['opt_in_chat_allocations'], 0)
                self.assertEqual(observed['opt_in_answers'], [
                    dict(stream=False, answer='42'), dict(stream=True, answer='42')])

    def test_qualification_binds_the_deployed_role_and_completed_lease(self):
        for field, key in (('identity', 'binary_sha256'), ('identity', 'protocol_sha256'),
                           ('environment', 'lease_result_sha256')):
            with self.subTest(field=field, key=key):
                row = capacity('light')
                row[field][key] = '0' * 64
                with self.assertRaises(ValueError):
                    live.async_pool_witness(row)
        row = capacity('primary')
        row['profile'] = 'light'
        with self.assertRaises(ValueError):
            live.async_pool_witness(row)

    def test_rehashing_changed_counters_cannot_qualify(self):
        row = capacity('primary')
        receipt = row['business']['live']
        receipt['observation']['business']['opt_in_chat_allocations'] = 0
        receipt['evidence_sha256'][live.ASYNC_POOL_RECEIPT] = ledger.digest(receipt['observation'])
        with self.assertRaises(ValueError):
            live.async_pool_witness(row)

    def test_rollback_removes_only_the_allocator_declaration(self):
        old = dict(runtime={'mtp_enabled': False}, protocol_source_sha256='a'*64)
        current = dict(old, cuda_async_pool=POOL)
        frozen = copy.deepcopy(current)
        self.assertEqual(live.async_pool_prior_capabilities(current), old)
        self.assertEqual(current, frozen)

    def test_invalid_limits_and_scope_are_rejected(self):
        for value in (None, {}, dict(POOL, whole_server_ram_limit=True),
                      dict(POOL, device_default_changed=0), dict(POOL, scope='device'),
                      dict(POOL, graph_capture='supported'), dict(POOL, extra=False)):
            with self.subTest(pool=value), self.assertRaises(ValueError):
                live.async_pool_prior_capabilities(dict(cuda_async_pool=value))

    def test_capability_needs_the_same_role_and_complete_prior_history(self):
        current = dict(cuda_async_pool=POOL)
        pin = live.ASYNC_POOL_WITNESSES['primary']
        for receipts in ({}, {live.ASYNC_POOL_RECEIPT: pin},
                         {live.ASYNC_POOL_RECEIPT: pin,
                          live.MEDIAWIKI_RECEIPT: live.MEDIAWIKI_WITNESSES['light']}):
            with self.subTest(receipts=receipts), self.assertRaises(ValueError):
                live.format_for(current, receipts)
        with self.assertRaises(ValueError):
            live.format_for({}, {live.ASYNC_POOL_RECEIPT: pin})


if __name__ == '__main__':
    unittest.main()
