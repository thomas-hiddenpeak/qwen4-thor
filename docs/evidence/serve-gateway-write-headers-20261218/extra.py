from pathlib import Path
import sys,subprocess,os
sys.path.insert(0,'.')
from tools.ci.selected_unit import schema_python
w=Path(__file__).resolve().parent
os.environ['TMPDIR']=str(w)
tests=['tools.serve_protocol.test_http_errors.HttpErrors.test_inference_retry_headers_and_bodies',
       'tools.serve_chat_storage.test_contract.StoredChatContract.test_optional_write_key_is_limited_to_stored_operations']
tests+=['tools.serve_responses.test_contract.ApplicationContract.test_'+case for case in (
  'openapi_routes_queries_and_no_external_reference_bundle','upload_lookup_uses_query_outside_multipart',
  'task_receipts_require_true_and_keep_both_success_codes','delete_retry_contract_for_conversations_items_and_stored_chat')]
with schema_python() as python:
    driver="""import sys,unittest
sys.path.insert(0,'.')
from tools.ci.selected_unit import schema_versions_match
assert schema_versions_match()
unittest.main(module=None,verbosity=2)
"""
    subprocess.run([python,'-IB','-c',driver,*tests],check=True)
