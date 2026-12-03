"""Verify the clock and ASR qualification against each issued capacity."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


PROOF = (Path(__file__).resolve().parents[2] /
         'docs/evidence/serve-clock-resource-20261203/business.json')
PRIVACY_PROOF = PROOF.with_name('clock-privacy-resource.json')


def capacity(role, proof=PROOF):
    raw = proof.read_bytes()
    observed = json.loads(raw)['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observed['engine'],
                              protocol_sha256=observed['protocol']),
                environment=dict(lease_result_sha256=observed['lease_sha256']),
                business=dict(live=dict(observation=observed,
                    acceptance_sha256=hashlib.sha256(raw).hexdigest(),
                    evidence_sha256={live.CLOCK_RESOURCE_RECEIPT: ledger.digest(observed)})))


class ClockUnderResourcePressure(unittest.TestCase):
    def test_requalified_run_binds_the_signed_browser_controls_for_each_role(self):
        accepted = json.loads(PRIVACY_PROOF.read_bytes())
        signed = PRIVACY_PROOF.with_name('clock-privacy-business.json').read_bytes()
        self.assertEqual(accepted['signed_browser_default_sha256'], hashlib.sha256(signed).hexdigest())
        browser = json.loads(signed)
        self.assertEqual(browser['failed_cases'], [])
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                value = capacity(role, PRIVACY_PROOF)
                observed = live.clock_resource_witness(value)
                self.assertEqual((observed['engine'], observed['protocol']),
                                 (browser['engine'], browser['protocol']))
                self.assertNotEqual(observed['engine'], live.clock_resource_witness(capacity(role))['engine'])
                live.verify_ingress(value['business']['live'], observed['ingress'])

    def test_previous_and_new_receipts_cannot_be_mixed_or_exchanged(self):
        for previous, replacement in ((PROOF, PRIVACY_PROOF), (PRIVACY_PROOF, PROOF)):
            for role in ('primary', 'light'):
                original = capacity(role, previous)
                other = capacity(role, replacement)
                original['business']['live']['acceptance_sha256'] = other['business']['live']['acceptance_sha256']
                with self.subTest(proof=previous.name, role=role), self.assertRaises(ValueError):
                    live.clock_resource_witness(original)
                swapped = capacity(role, replacement)
                swapped['profile'] = 'light' if role == 'primary' else 'primary'
                with self.assertRaises(ValueError):
                    live.clock_resource_witness(swapped)

    def test_both_capacities_used_real_recovered_speech_and_signed_clock(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                observed = live.clock_resource_witness(capacity(role))
                self.assertEqual((observed['chat'], observed['asr_status'], observed['asr_code']),
                                 ('42', 503, 'asr_resource_exhausted'))
                self.assertEqual(observed['recovered_transcript'], '甚至出现交易几乎停滞的情况。')
                self.assertGreater(observed['asr_payload_bytes'], 0)
                self.assertTrue(observed['same_process'])
                self.assertTrue(observed['zero_oom'])
                direct = observed['clock']['direct']
                self.assertLessEqual(direct['earliest'], direct['minute_or_control'])
                self.assertLessEqual(direct['minute_or_control'], direct['latest'])
                self.assertEqual(observed['clock']['disabled']['minute_or_control'], 'NO_CLOCK')

    def test_resigning_a_fabricated_transcript_fails(self):
        value = capacity('light')
        saved = value['business']['live']
        saved['observation']['recovered_transcript'] = 'placeholder'
        saved['evidence_sha256'][live.CLOCK_RESOURCE_RECEIPT] = ledger.digest(saved['observation'])
        with self.assertRaises(ValueError):
            live.clock_resource_witness(value)

    def test_issued_ingress_and_lease_are_bound(self):
        value = capacity('primary')
        saved = value['business']['live']
        live.verify_ingress(saved, saved['observation']['ingress'])
        with self.assertRaises(ValueError):
            live.verify_ingress(saved, '0' * 64)
        value['environment']['lease_result_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            live.clock_resource_witness(value)

    def test_wrong_or_absent_predecessor_role_fails(self):
        receipts = {live.CLOCK_RESOURCE_RECEIPT: live.CLOCK_RESOURCE_WITNESSES['primary']}
        for evidence in (receipts, {**receipts, live.CHATKIT_DELEGATION_RECEIPT:
                                     live.CHATKIT_DELEGATION_WITNESSES['light']}):
            with self.subTest(evidence=evidence), self.assertRaises(ValueError):
                live.format_for({}, evidence)


if __name__ == '__main__':
    unittest.main()
