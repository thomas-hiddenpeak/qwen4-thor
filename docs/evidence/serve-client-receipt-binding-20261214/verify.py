"""Check the original failed paths and the exact focused redo, without starting a service."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
journal = (HERE/'before.log.txt').read_text()
bridge = (HERE/'bridge-before.log.txt').read_text()
focused = (HERE/'focused.log.txt').read_text()
assert journal.count("AssertionError: 'RECORDS_INVALID' != 'TOOLS_PENDING'") == 3
assert 'FAILED (failures=3)' in journal
assert 'js_client.JsSdkError: tool outside request selection' in bridge
assert 'FAILED (errors=1)' in bridge
for case in ['test_recovery_requires_review_even_when_wire_and_receipt_agree',
             'test_reviewed_tools_preserve_pending_and_unknown_boundaries',
             'test_consistent_wire_and_receipt_cannot_authorize_undeclared_tools',
             'test_exact_schema_crosses_python_node_and_sdk_without_rounding',
             'test_undeclared_tool_result_rejected_without_retry',
             'test_bridge_and_journal_coverage_follows_direct_imports',
             'test_chat_suites_share_one_scoped_sdk_setup']:
    row, = [line for line in focused.splitlines() if line.startswith(case+' ')]
    assert row.endswith(' ... ok')
assert 'Ran 7 tests' in focused and focused.rstrip().endswith('OK')
print('PASS 4 previous fixture failures and 7 focused regression cases')
