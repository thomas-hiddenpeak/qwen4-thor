"""Replay the two reviewed SDK witnesses without CUDA or a service."""
import copy
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / 'docs/evidence/serve-prompt-voice-20261201/speech-weight-memory.json'


def business(role):
    row = json.loads(RECEIPT.read_text())['roles'][role]
    witness = dict(sdk=row['sdk'], new_voice=row['issued_id'], reopened_voice=row['reopened_id'],
                   source_object_receipt=row['source_object_receipt'], live=row['live'],
                   http=row['http'], core_reply=row['core_reply'],
                   result_sha256=row['raw_sha256']['result.json'], lease_sha256=row['lease']['exit_sha256'])
    return dict(prompt_voice=witness, live=dict(evidence_sha256={live.PROMPT_VOICE_RECEIPT: ledger.digest(witness)}))


class PromptVoiceQualification(unittest.TestCase):
    def test_issued_witnesses_belong_to_their_observed_capacity(self):
        for role, other in [('primary', 'light'), ('light', 'primary')]:
            value = business(role)
            self.assertEqual(live.prompt_voice_witness(value, role), value['prompt_voice'])
            with self.assertRaises(ValueError):
                live.prompt_voice_witness(value, other)
            del value['live']['evidence_sha256'][live.PROMPT_VOICE_RECEIPT]
            with self.assertRaises(ValueError):
                live.prompt_voice_witness(value, role)

    def test_modified_wire_audio_ownership_and_lease_fail_even_after_rehash(self):
        original = business('primary')
        for field in ('pcm', 'lease', 'foreign', 'asr', 'wire', 'voice'):
            with self.subTest(field=field):
                value = copy.deepcopy(original)
                witness = value['prompt_voice']
                if field == 'pcm':
                    witness['live']['pcm_sha256'] = '0'*64
                elif field == 'lease':
                    witness['lease_sha256'] = '0'*64
                elif field == 'foreign':
                    next(r for r in witness['http'] if r['label'] == 'peer-delete')['role'] = 'alpha'
                elif field == 'asr':
                    witness['live']['independent_transcription'] = ''
                elif field == 'wire':
                    witness['http'][0]['response_sha256'] = '0'*64
                else:
                    witness['reopened_voice'] = witness['new_voice']
                value['live']['evidence_sha256'][live.PROMPT_VOICE_RECEIPT] = ledger.digest(witness)
                with self.assertRaises(ValueError):
                    live.prompt_voice_witness(value, 'primary')

    def test_capability_requires_an_issued_predecessor_and_real_business(self):
        from tools.serve_service.package import NATIVE_TTS_DESIGN as design
        before = dict(types=['audio_sample'], prompt_voice_design=False, owner_scoped=True)
        after = dict(before, types=['audio_sample', 'prompt'], prompt_voice_design=True,
                     audio_sample_enabled=True, prompt_voice_consumption='live', prompt_voice_limit=100,
                     prompt_voice_model=design['model'], prompt_voice_revision=design['revision'],
                     prompt_voice_weight_sha256=design['weight_sha256'])
        self.assertEqual(live.prior_voice_registration(after), before)
        for registration, evidence in [(after, {}), (before, business('primary')['live']['evidence_sha256']),
                                       (after, business('primary')['live']['evidence_sha256'])]:
            with self.assertRaises(ValueError):
                live.format_for(dict(voice_registration=registration), evidence)
        for key in ['types', 'prompt_voice_consumption', 'prompt_voice_weight_sha256']:
            with self.assertRaises(ValueError):
                live.prior_voice_registration(dict(after, **{key: None}))
