"""Read the original failed cases and the scoped run from a clean Thor shell."""
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.ci import check_change, selected_unit
from tools.serve_protocol.build_probe import PROBE_VARIABLES

before = (HERE/'before.log.txt').read_text()
assert before.count("No module named 'referencing'") == 2
assert 'ensurepip is not' in before
for key in PROBE_VARIABLES.values():
    if key != 'Q4T_LEGACY_TOOLS_PROBE':
        assert before.count(f"KeyError: '{key}'") == 1
observed = json.loads((HERE/'observed.json').read_bytes())
assert observed['builds'] == observed['installs'] == 1 and observed['cleanup']
assert observed['drivers'] == sorted(PROBE_VARIABLES) and len(PROBE_VARIABLES) == 8
assert observed['validators'] == sorted(selected_unit.SCHEMA_DRIVERS)
selected = (HERE/'selected.log.txt').read_text()
readers = (HERE/'readers.log.txt').read_text()
assert selected.count('Successfully installed ') == 1
assert readers.count('Successfully installed ') == 1
assert 'openai-' + selected_unit.READER_SDK in readers
assert 'Private interpreter cleaned up' in readers
for log, counts in [(selected, [24, 3, 3, 5, 3, 3, 4, 3, 4, 3]), (readers, [10, 10])]:
    assert list(map(int, re.findall(r'^Ran (\d+) tests', log, re.M))) == counts
    assert log.splitlines().count('OK') == len(counts)
    assert log.count(' ... ok') == (sum(counts)-24 if log is selected else sum(counts))
for name in ['test_request_shapes_reach_production_parser', 'test_requests_reach_production_parser',
             'test_frozen_requests_reach_native_plan', 'test_requests_reach_production_plan',
             'test_frozen_inputs_pass_production_semantics_before_gpu', 'test_frozen_requests_reach_native_contract',
             'test_frozen_requests_use_actual_production_planner', 'test_frozen_requests_pass_production_preparation']:
    assert len([line for line in selected.splitlines() if line.startswith(name+' ') and line.endswith(' ... ok')]) == 1
jobs, _, needs = check_change.select(['tools/serve_protocol/contract_probe.cpp'])
assert set(jobs) >= {check_change.unit_for(p) for p in PROBE_VARIABLES}
assert needs.get('tools/serve_protocol/contract_probe.cpp') == check_change.level_for('tools/serve_protocol/contract_probe.cpp')
print('PASS 8 drivers, 55 batch tests, 20 SDK reader tests, one probe and one schema setup')
