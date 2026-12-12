"""Reconcile the original phase failure, local reproduction and six corrected contracts."""
import json
from pathlib import Path

here=Path(__file__).resolve().parent
repo=here.parents[2]
first=(here/'phase-first.txt').read_text()
before=(here/'before.txt').read_text()
after=(here/'after.txt').read_text()
case='conversation_state_resolves_all_declared_input_variants'
assert '[FAIL] '+case in first and '[FAIL] '+case in before
assert '4246 tests, 4245 passed, 1 failed, 0 skipped' in first
assert '1 tests, 0 passed, 1 failed, 0 skipped' in before
expected={case,'conversation_state_resolves_python_logs_only_for_the_item_owner',
          'conversation_state_include_projection_preserves_full_history','conversation_state_optional_reference_discriminator_and_scope',
          'conversation_state_rejects_bad_input_before_reference_io','conversation_state_client_and_membership_isolation'}
assert {row[7:] for row in after.splitlines() if row.startswith('[PASS] ')}==expected
assert '6 tests, 6 passed, 0 failed, 0 skipped' in after
fixtures=json.loads((repo/'tests/fixtures/responses_items/sdk_vectors.json').read_bytes())['vectors']
assert any(v.get('shape')=='input_item' and v.get('positive') and v['input'].get('type')=='code_interpreter_call' and v['input']['outputs'] is None and v['input']['id'] for v in fixtures if isinstance(v.get('input'),dict))
print('Full phase failure, focused reproduction, SDK input and six actual contract passes verified.')
