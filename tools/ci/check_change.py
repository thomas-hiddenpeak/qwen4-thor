"""Select focused PR contracts from the complete diff of the proposed merge."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import documents, native_relink
from tools.ci.selected_unit import (
    CHAT_JS_TEST, COMPLETIONS_JS_TEST, EVAL_JS_TESTS, pinned_node_sdk, schema_python,
    schema_suite, schema_versions_match)
from tools.serve_protocol.build_probe import PROBE_VARIABLES, temporary_probe
from tools.serve_audit.check_inventory import reviewed_sources
from tools.serve_recovery.bundle import SOURCES as SERVICE_SOURCES

VIDEO = 'docs/evidence/serve-video-software-codecs-20261211/'
PREFLIGHT_AUDIO_WIRE = 'docs/evidence/serve-chat-audio-projection-fix-20261118/http-02-preflight.wire'
CHAT_JS_INPUTS = {
    PREFLIGHT_AUDIO_WIRE,
    'tools/examples/js/node_transport.mjs', 'tools/examples/js/project_profile.mjs',
    'tools/serve_protocol/sdk.mjs', 'tools/serve_protocol/package.json',
    'tools/serve_protocol/package-lock.json', 'tests/fixtures/chat_usage_accounting.json',
    'docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json',
    'docs/evidence/serve-chat-usage-contract-20261211/managed.json',
    'docs/evidence/serve-chat-usage-contract-20261211/managed.http.json.gz',
}
BRIDGE_TEST = 'tools/serve_protocol/test_bridge.py'
CLIENT_RECEIPTS_TEST = 'tools/serve_protocol/test_client_receipts.py'
CHAT_BRIDGE_INPUTS = {
    'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs',
    'tools/examples/tool_recovery.py', 'tools/examples/js/node_transport.mjs',
    'tools/serve_protocol/js_client.py', 'tools/serve_protocol/run_sdk.mjs',
    'tools/serve_protocol/sdk.mjs', 'tools/serve_protocol/package.json',
    'tools/serve_protocol/package-lock.json',
}
PROJECT_QUERY_INPUTS = {
    'tools/examples/project_query.py', 'tools/examples/project_records.py',
    'tools/examples/js/project_profile.mjs', 'tools/serve_protocol/fixture_transport.mjs',
    'docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json',
}
# Offline applications use the readers independently of the SDK bridge.
# Keep normal sibling tests and any device evidence obligations.
PROJECT_CHAT_INPUTS = {'tools/examples/chat_client.py', 'tools/examples/deadline_http.py'}
# Both suites import fixtures from test_chat_client, which loads the demo
# and DeadlineTests even when running only a journal or project query.
PROJECT_JOURNAL_INPUTS = PROJECT_CHAT_INPUTS | {
    'tools/examples/agent_tools_demo.py', 'tools/examples/test_deadline_http.py',
    'tools/examples/test_chat_client.py', 'tools/examples/tool_recovery.py',
}
# Both SDK drivers use the Python peer and replay Chat and Responses.
PROJECT_RECEIPT_INPUTS = PROJECT_CHAT_INPUTS | {
    'tools/examples/response_project_receipt.py', 'tools/examples/project_records.py',
    'tools/examples/js/response_project_store.py',
    'tools/serve_responses/stream_client.py',
    'tools/project_tasks/store.py', 'tools/project_tasks/errors.py',
    'docs/evidence/serve-chat-creation-receipt-20261217/observation.json.gz',
    'docs/evidence/serve-project-receipt-recovery-20261217/observation.json.gz',
    'docs/evidence/serve-storage-guard-release-20261216/issued.json',
}
PROJECT_JS_RECEIPT = 'tools/examples/js/test_response_project_receipt.mjs'
PROJECT_APP_INPUTS = {
    'tools/examples/test_tool_recovery.py': PROJECT_JOURNAL_INPUTS,
    'tools/examples/test_project_query.py': PROJECT_JOURNAL_INPUTS | {
        'tools/examples/project_records.py',
    },
    'tools/examples/test_response_project_receipt.py': PROJECT_RECEIPT_INPUTS,
    PROJECT_JS_RECEIPT: PROJECT_RECEIPT_INPUTS | {
        'tools/examples/test_response_project_receipt.py',
        'tools/serve_responses/stream_client.mjs', 'tools/serve_protocol/sdk.mjs',
    },
}
MCP_HISTORY_TEST = 'tools/serve_recovery/test_profile_mcp.py'
MCP_HISTORY_INPUTS = {
    'tools/serve_ops/contracts.py', 'tools/serve_recovery/profile_mcp_reuse.py',
    'tools/serve_recovery/profile_mcp_source.py',
    'docs/evidence/serve-realtime-mcp-binding-delivery-20261120/reconstruct.py',
    'docs/evidence/serve-realtime-mcp-binding-http-20261120/records.tar.gz',
    'docs/evidence/serve-realtime-mcp-qualified-profiles-20261120/records.tar.gz',
}
POLICY_TEST = ('python3', '-B', '-m', 'unittest', 'tools.ci.test_check_change')
MATRIX_COUNT_CHECK = (
    'python3', '-B', '-m', 'unittest',
    'tools.serve_audit.test_scope_methods.ScopedMethodsTest.'
    'test_application_matrix_counts_the_current_chat_and_http_contract',
)
MATRIX_COUNT_INPUTS = {
    'docs/APPLICATION_SERVICE.md', 'docs/serve-chat-request-v1.schema.json',
    'docs/serve-openapi-bundle-v1.json', 'tools/serve_audit/scope_routes.py',
}
INVENTORY = 'tools/serve_audit/inventory.json'
INVENTORY_CHECK = 'tools/serve_audit/check_inventory.py'
INVENTORY_CONTRACT = ('python3', '-IB', INVENTORY_CHECK, '--self-check')
SEMANTICS = 'docs/serve-input-semantics-v1.json'
CONTRACT_BUILDER = 'tools/serve_protocol/build_contract.py'
SEMANTIC_CHECK = ('python3', '-IB', CONTRACT_BUILDER, '--check-semantics')
REQUEST_CHECK = ('python3', '-IB', CONTRACT_BUILDER, '--check')
CHAT_SCHEMAS = {'docs/serve-chat-request-v1.schema.json', 'docs/serve-vision-request-v1.schema.json',
                'docs/serve-message-profile-v3.schema.json', 'docs/serve-openapi-bundle-v1.json'}
HISTORY_SUITE = 'tools/serve_protocol/test_history_association.py'
AUDIO_SUITE = 'tools/serve_protocol/test_chat_audio.py'
FILE_SUITE = 'tools/serve_protocol/test_file_inputs.py'
CANDIDATE_SUITE = 'tools/serve_protocol/test_candidate_inputs.py'
GENERATION_SUITE = 'tools/serve_protocol/test_generation_schema.py'
COMPLETION_SCHEMA = 'docs/serve-completion-request-v1.schema.json'
AUDIO_VALIDATOR = 'tools/serve_protocol/audio_validation.py'
STORED_HISTORY_SUITE = 'tools/serve_protocol/test_stored_history.py'
STORED_HISTORY_SOURCES = {
    CONTRACT_BUILDER, 'tools/serve_chat_storage/build_contract.py',
    'tools/serve_responses/build_contract.py', 'docs/serve-application-v1.schema.json',
    'docs/serve-openapi-bundle-v1.json', 'docs/serve-transport-v1.schema.json',
    'docs/serve-vision-request-v1.schema.json',
}
PARSER_CONTRACT = ('python3', '-IB', 'tools/ci/chat_parser_contract.py')
PARSER_PATHS = {'src/server/chat_response_parser.cpp', 'include/q4t/server/chat_response_parser.h',
                'tests/server_chat_response_parser_test.cpp', 'tools/ci/chat_parser_contract.py'}
ITEM_CONTRACT = ('python3', '-IB', 'tools/ci/responses_item_contract.py')
RECEIPT_SHAPES = 'tools/serve_responses/receipt_shapes.py'
RECEIPT_SHAPE_CHECK = ('python3', '-IB', RECEIPT_SHAPES, '--check')
RECEIPT_INPUTS = {
    RECEIPT_SHAPES, 'docs/serve-application-v1.schema.json',
    'tools/serve_responses/web_contract.py',
    'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs',
    'tools/serve_responses/write_client.py', 'tools/serve_responses/write_client.mjs',
}
ITEM_VECTORS = 'tests/fixtures/responses_items/sdk_vectors.json'
ITEM_FIXTURES = {
    ITEM_VECTORS,
    'tests/server_responses_item_shape_test.cpp',
    'tools/ci/responses_item_contract.py',
}
ITEM_SOURCES = {
    'src/server/contracts/openai_item_types_v1.json',
    'src/server/responses_item_shape.cpp', 'include/q4t/server/responses_item_shape.h',
    'cmake/responses_item_types.h.in', 'tools/serve_responses/generate_item_types.mjs',
    'tools/serve_responses/item_shape_vectors.mjs',
}
LOCAL_CPP = {'src/server/input_contract.cpp', 'include/q4t/server/input_contract.h',
             'include/q4t/server/request_json.h'}
POLICY = {'.github/workflows/host-checks.yml', '.github/workflows/change-checks.yml',
          'tools/ci/check_change.py', 'tools/ci/check_phase.py', 'tools/ci/test_check_change.py',
          'tools/ci/selected_unit.py', 'tools/ci/video_clients.py'}
CRITICAL = ('src/', 'include/', 'cmake/', 'dataflow-engine/', 'third_party/', 'deploy/',
            'tools/serve_recovery/', 'tools/serve_service/', 'tools/project_tasks/')
DEVICE_CONTROL = {'tools/evalscope/gpu_exclusive.py', 'tools/evalscope/nvml_process_query.py',
                  'tools/evalscope/isolated_service.py', 'tools/evalscope/monitored_stage.py',
                  'tools/serve_soak/native_stage.py'}
# These suites install root-owned cgroups or units in the real system manager.
HOST_INSTALL_TESTS = {
    'tools/serve_recovery/test_cold_issuer.py',
    'tools/serve_recovery/test_device_domain.py',
    'tools/serve_recovery/test_device_resource.py',
    'tools/serve_recovery/test_resource_compat.py',
    'tools/serve_recovery/test_resource_install.py',
    'tools/serve_recovery/test_resource_memory.py',
    'tools/serve_recovery/test_host_install.py',
    'tools/serve_recovery/test_host_systemd.py',
    'tools/serve_recovery/test_host_systemd_live.py',
    'tools/serve_recovery/test_host_trigger_admission.py',
}


def git(*args, root=ROOT):
    return subprocess.check_output(['git', *args], cwd=root)


def changed(base, head, root=ROOT):
    # Both sides of a rename are inputs for impact selection.
    data = git('diff', '--no-renames', '--name-only', '-z', base, head, '--', root=root)
    return [os.fsdecode(name) for name in data.split(b'\0') if name]


def unit_for(path):
    return ('python3', '-IB', 'tools/ci/selected_unit.py', path)


def add_unit(path, jobs, needs):
    if path in HOST_INSTALL_TESTS:
        needs[path] = 2
    else:
        jobs.add(unit_for(path))


def level_for(path):
    if path in LOCAL_CPP or path in PARSER_PATHS:
        return 1
    if (path == 'CMakeLists.txt' or path in DEVICE_CONTROL or path in SERVICE_SOURCES
            or path.startswith(CRITICAL) or path.endswith(('.cu', '.cuh'))):
        return 2
    return 1


def affects_inventory(paths, root):
    if INVENTORY in paths or INVENTORY_CHECK in paths:
        return True
    inventory = json.loads((root / INVENTORY).read_bytes())
    if inventory['sources_sha256'].keys() & paths:
        return True
    if any(str(p.relative_to(root)) in paths for p in reviewed_sources(root)):
        return True
    removed = {name for name in paths if not (root / name).is_file()}
    return bool(removed) and any(removed.intersection(row['evidence'])
                                for group in ('fields', 'completion_fields', 'routes', 'native_routes')
                                for row in inventory[group].values())


def affects_semantics(paths, root):
    if SEMANTICS in paths:
        return True
    manifest = root / SEMANTICS
    return manifest.is_file() and bool(json.loads(manifest.read_bytes())['sources_sha256'].keys() & paths)


HANDOFF_CHECK = ('python3', '-IB', 'tools/ci/serve_handoff.py', '--check')
SDK_INDEX = 'tools/serve_audit/sdk_recovery_matrix.py'
SDK_INDEX_CHECK = ('python3', '-IB', SDK_INDEX, '--check')
HANDOFF_INPUTS = {'tools/ci/client_handoff.py',
                  'docs/STATUS.md', 'docs/serve-master-goals-v2.json',
                  '.github/workflows/change-checks.yml', 'tools/ci/check_change.py',
                  'tools/ci/release_conditions.py', 'tools/ci/release_evidence.py',
                  'tools/serve_audit/refresh_release_handoff.py', 'tools/ci/serve_handoff.py'}
DOC_GUIDES = {'docs/SERVE_USAGE.md', 'docs/SERVE_API_GUIDE.md'}
CACHE_DEMO_GUIDES = {'README.md', 'README.zh-CN.md', 'docs/AGENT_CACHE_INTEGRATION.md'}
DOC_EXAMPLES = DOC_GUIDES | {'src/server/server_options.cpp', 'src/server/chat_contract.cpp',
                             'src/server/prompt_cache_policy.cpp'}


def issuance_affected(paths):
    return any(p.startswith('docs/evidence/') and p.endswith('/issued.json') for p in paths)


def handoff_affected(paths, root):
    # release_evidence imports level_for and safe_path from this module.
    from tools.ci.client_handoff import FILES, FOLLOWUP, GOALS, PROJECT_TITLE

    clients = set(FILES + FOLLOWUP.files + PROJECT_TITLE.files)
    if HANDOFF_INPUTS.intersection(paths) or clients.intersection(paths) or issuance_affected(paths):
        return True
    # Scope evidence-only edits to registered deliveries.
    candidates = {p for p in paths if p.startswith('docs/evidence/') and
                  p.endswith(('/README.md', '/readback.json', '/change-validation.json'))}
    if not candidates or not (root / GOALS).is_file():
        return False
    queue = json.loads((root / GOALS).read_bytes())['execution_queue']
    for key in ('chat_responses_client_handoff', 'chat_responses_client_handoff_previous',
                FOLLOWUP.key, PROJECT_TITLE.key):
        guide = queue.get(key, {}).get('reader_delivery')
        if guide:
            directory = 'docs/' + guide.removesuffix('README.md')
            if any(p.startswith(directory) for p in candidates):
                return True
    return False


def select(paths, root=ROOT):
    jobs, receipts, needs = set(), set(), {}
    if MATRIX_COUNT_INPUTS.intersection(paths):
        jobs.add(MATRIX_COUNT_CHECK)
    if (DOC_EXAMPLES | CACHE_DEMO_GUIDES).intersection(paths):
        jobs.add(unit_for('tools/ci/test_documents.py'))
    if 'tools/serve_responses/eval_client.mjs' in paths:
        jobs.update(unit_for(path) for path in EVAL_JS_TESTS)
    if handoff_affected(paths, root):
        jobs.add(HANDOFF_CHECK)
    if SDK_INDEX in paths or issuance_affected(paths):
        jobs.add(SDK_INDEX_CHECK)
    if 'tools/serve_recovery/cold_authority.py' in paths:
        add_unit('tools/serve_recovery/test_cold_issuer.py', jobs, needs)
    if 'tools/serve_recovery/acceptance_owner.py' in paths:
        jobs.update(unit_for('tools/serve_recovery/test_' + name + '.py')
                    for name in ('cold_host_acceptance', 'outer_acceptance'))
    if {'tools/serve_protocol/build_probe.py', 'tools/serve_protocol/contract_probe.cpp'}.intersection(paths):
        jobs.update(unit_for(path) for path in PROBE_VARIABLES)
    if affects_inventory(set(paths), root):
        jobs.add(INVENTORY_CONTRACT)
    if CONTRACT_BUILDER in paths or CHAT_SCHEMAS.intersection(paths):
        jobs.add(unit_for(HISTORY_SUITE))
    if {CONTRACT_BUILDER, COMPLETION_SCHEMA, 'docs/serve-chat-request-v1.schema.json',
        'docs/serve-vision-request-v1.schema.json', 'docs/serve-openapi-bundle-v1.json',
        'tools/serve_protocol/check_contract.py', 'tools/serve_protocol/cases.py',
        'tools/serve_protocol/completion_cases.py', 'src/server/completion_plan.cpp',
        'src/server/output_constraints.cpp', 'src/server/prediction.cpp',
        'src/server/input_contract.cpp', 'src/server/legacy_tools.cpp',
        'src/server/sampling.cpp'}.intersection(paths):
        jobs.add(unit_for(CANDIDATE_SUITE))
    if (CHAT_SCHEMAS | {CONTRACT_BUILDER, 'tools/serve_protocol/check_contract.py',
            'tools/serve_protocol/generation_schema.py', 'tools/serve_protocol/cases.py',
            'tools/serve_protocol/response_tools.py', 'tools/serve_responses/build_contract.py',
            'tools/serve_responses/stream_client.py',
            'src/server/tool_result_contracts.cpp', 'src/server/tool_result_schema.cpp',
            'docs/serve-application-v1.schema.json',
            'src/server/responses_input.cpp', 'src/server/responses_plan.cpp',
            'src/server/responses_tokens.cpp',
            'src/server/output_constraints.cpp', 'src/server/legacy_tools.cpp',
            'src/server/output_schema.cpp', 'src/server/schema_graph.cpp'}).intersection(paths):
        jobs.add(unit_for(GENERATION_SUITE))
    # Standalone Python and schema validation share the container reader.
    audio_inputs = {AUDIO_VALIDATOR, 'tools/examples/chat_client.py', 'tools/serve_protocol/check_contract.py'}
    if (audio_inputs | {CONTRACT_BUILDER}).intersection(paths):
        jobs.add(unit_for(AUDIO_SUITE))
    if {CONTRACT_BUILDER, 'tools/serve_protocol/check_contract.py', 'tools/examples/chat_client.py',
        'src/server/file_document.cpp', 'src/server/file_input.cpp', 'src/server/file_expansion.cpp',
        'src/server/file_video_container.h'}.intersection(paths):
        jobs.add(unit_for(FILE_SUITE))
    if (STORED_HISTORY_SOURCES | audio_inputs | {'tools/serve_chat_storage/python_client.py'}).intersection(paths):
        jobs.add(unit_for(STORED_HISTORY_SUITE))
    if (STORED_HISTORY_SOURCES | CHAT_SCHEMAS | {COMPLETION_SCHEMA}).intersection(paths):
        jobs.add(REQUEST_CHECK)
    elif affects_semantics(set(paths), root):
        # A reviewed implementation can change without touching its generated
        # fingerprints. This cheap check supplements the original risk level.
        jobs.add(SEMANTIC_CHECK)
    if {'tools/serve_protocol/check_contract.py', 'tools/serve_protocol/cases.py'}.intersection(paths):
        jobs.add(unit_for(HISTORY_SUITE))
    # A schema-only or Node-only change need not select the Python reader.
    # Check both embedded tables directly, without provisioning either SDK.
    if RECEIPT_INPUTS.intersection(paths):
        jobs.add(RECEIPT_SHAPE_CHECK)
    if ITEM_VECTORS in paths:
        jobs.add(unit_for('tools/serve_responses/test_receipt_shapes.py'))
    if (ITEM_FIXTURES | ITEM_SOURCES).intersection(paths):
        jobs.add(ITEM_CONTRACT)
    if PREFLIGHT_AUDIO_WIRE in paths:
        jobs.add(unit_for('tools/examples/test_chat_client.py'))
    if CHAT_JS_INPUTS.intersection(paths):
        jobs.add(unit_for(CHAT_JS_TEST))
    if CHAT_BRIDGE_INPUTS.intersection(paths):
        jobs.update((unit_for(BRIDGE_TEST), unit_for(CLIENT_RECEIPTS_TEST)))
    if PROJECT_QUERY_INPUTS.intersection(paths):
        jobs.add(unit_for(BRIDGE_TEST))
    for suite, inputs in PROJECT_APP_INPUTS.items():
        if inputs.intersection(paths):
            jobs.add(unit_for(suite))
    if 'docs/serve-transport-v1.schema.json' in paths:
        jobs.add(unit_for(CLIENT_RECEIPTS_TEST))
    for name in paths:
        p = Path(name)
        if name in ITEM_FIXTURES or name in (INVENTORY, INVENTORY_CHECK):
            continue
        if name.endswith('/change-validation.json') and name.startswith('docs/evidence/'):
            if (root / p).is_file():
                receipts.add(name)
            continue
        if name in POLICY:
            jobs.add(POLICY_TEST)
            continue
        if name in PARSER_PATHS:
            jobs.add(PARSER_CONTRACT)
            continue
        if p.suffix == '.md' or name == 'LICENSE':
            continue
        if name.startswith(VIDEO):
            video_checks = {
                'device.json': ('verify_device.py',), 'device.http.json.gz': ('verify_device.py',),
                'managed.json': ('verify_managed.py',), 'managed.http.json.gz': ('verify_managed.py',),
                'packages.json': ('verify_packages.py',), 'verify_packages.py': ('verify_packages.py',),
                'verify_device.py': ('verify_device.py', 'verify_managed.py'),
                'verify_managed.py': ('verify_managed.py',),
            }
            if p.name in {'python-sdk.json', 'verify_python.py'}:
                jobs.add(('python3', '-IB', 'tools/ci/video_clients.py'))
                continue
            if p.name in video_checks:
                jobs.update(('python3', '-IB', VIDEO + s) for s in video_checks[p.name])
                if p.name in ('device.http.json.gz', 'managed.http.json.gz', 'verify_device.py', 'verify_managed.py'):
                    if (root / VIDEO / 'python-sdk.json').is_file():
                        jobs.add(('python3', '-IB', 'tools/ci/video_clients.py'))
                continue
        if name == 'docs/serve-master-goals-v2.json':
            continue
        if name.startswith('tools/') and p.suffix in ('.py', '.mjs'):
            if p.name.startswith('test_') or p.name.endswith('.test.mjs'):
                if (root / p).is_file():
                    add_unit(name, jobs, needs)
                else:
                    needs[name] = level_for(name)
                continue
            siblings = [p.with_name('test_' + p.name)]
            if p.suffix == '.mjs':
                siblings.append(p.with_suffix('.test.mjs'))
            tests = [q for q in siblings if (root / q).is_file()]
            for test in tests:
                add_unit(str(test), jobs, needs)
            if tests and level_for(name) == 1:
                continue
        needs[name] = level_for(name)
    if MCP_HISTORY_INPUTS.intersection(paths) and unit_for(MCP_HISTORY_TEST) not in jobs:
        jobs.add(('python3', '-B', '-m', 'unittest',
                  'tools.serve_recovery.test_profile_mcp.BindingGuard'))
    return sorted(jobs), receipts, needs


def check_native_parent(row, head, root):
    # Only the two-executable incremental records describe the direct link.
    # Failed attempts (first-native.json) remain available for regression.
    if not isinstance(row, dict) or not {'previous_archive', 'ingress', 'retained'} <= row.keys():
        return
    names = git('ls-files', '-z', '--', ':(glob)docs/evidence/*/native.json', root=root)
    for name in names.split(b'\0'):
        if not name:
            continue
        path = Path(os.fsdecode(name))
        parent = json.loads(git('show', f'{head}:{path}', root=root))
        if (isinstance(parent, dict) and parent.get('candidate_engine')
                and parent['candidate_engine'] == row.get('prior')):
            if 'ingress' not in parent:
                # The first dual-target build inherited a single-target archive.
                native_relink.check_parent(parent, row)
                return
            objects = f'{head}:{path.with_name("intermediates.json")}'
            pins = {}
            if subprocess.run(['git', 'cat-file', '-e', objects], cwd=root,
                              stderr=subprocess.DEVNULL).returncode == 0:
                pins = json.loads(git('show', objects, root=root))
            native_relink.check(parent, row, pins)
            return
    raise ValueError('No matching parent for incremental native link')


def check_documents(paths, base, head, root=ROOT):
    for name in paths:
        path = root / name
        if not path.is_file():
            continue
        if name.endswith('.json') and name.startswith('docs/'):
            value = json.loads(path.read_bytes())
            if name.startswith('docs/evidence/') and path.name == 'native.json':
                check_native_parent(value, head, root)
            if name == 'docs/serve-master-goals-v2.json':
                ids = [row['id'] for row in value['tasks']]
                required = ['G00'] + [f'{prefix}{n:02}' for prefix, count in [('A',12),('N',7),('R',10),('Q',3)]
                                      for n in range(1, count + 1)]
                if sorted(ids) != sorted(required):
                    raise ValueError('The Serve task ledger lost or duplicated a required task')
        if name.endswith('.py') and name.startswith('docs/evidence/'):
            compile(path.read_bytes(), name, 'exec')
    documents.check(root, paths, base, head)
    if DOC_EXAMPLES.intersection(paths) and DOC_GUIDES.isdisjoint(paths):
        print('Review the affected Serve usage or Chat example for user-visible changes.')


def safe_path(name):
    if not isinstance(name, str) or not name or '\\' in name:
        raise ValueError('Expected a repository-relative path')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or p.as_posix() != name:
        raise ValueError(f'Invalid repository path: {name}')
    return name


def file_digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify_receipt(root, name):
    """Check source identities, original observations and their executable verifier."""
    safe_path(name)
    if not name.startswith('docs/evidence/') or not name.endswith('/change-validation.json'):
        raise ValueError('Use a reviewed change-validation.json in docs/evidence')
    receipt = root / name
    if receipt.is_symlink() or not receipt.resolve().is_relative_to(root):
        raise ValueError('Receipt must be a repository file')
    row = json.loads(receipt.read_bytes())
    level = row['level']
    if type(level) is not int or level not in (1, 2) or not row['inputs'] or len(row['artifacts']) < 2:
        raise ValueError('Expected inputs, a verifier and its original result')
    for path, digest in [*row['inputs'].items(), *row['artifacts'].items()]:
        target = root / safe_path(path)
        if not target.resolve().is_relative_to(root) or target.is_symlink():
            raise ValueError(f'Evidence path changed identity: {path}')
        if digest == 'deleted' and path in row['inputs'] and not os.path.lexists(target):
            continue
        if not re.fullmatch(r'[0-9a-f]{64}', digest) or file_digest(target) != digest:
            raise ValueError(f'Stale input or result: {path}')
    verifier = row['verify']
    if verifier not in row['artifacts'] or not verifier.endswith('.py'):
        raise ValueError('The result verifier must be bound to the receipt')
    if level == 2:
        device = row['device']
        observation = device['record']
        if observation not in row['artifacts'] or observation == verifier or len(row['artifacts']) < 3:
            raise ValueError('A device observation and a separate behavior result are required')
        observed = json.loads((root / observation).read_bytes())
        if device['kind'] == 'gpu-lease':
            nvml = observed.get('nvml_session') or {}
            if (observed.get('status') != 'COMPLETED' or type(observed.get('child_returncode')) is not int
                    or observed['child_returncode'] != 0 or observed.get('compute_backend') != 'nvml'
                    or nvml.get('status') != 'OK' or nvml.get('worker_reaped') is not True
                    or nvml.get('completed_queries', 0) <= 0):
                raise ValueError('Device lease did not complete successfully')
        elif device['kind'] == 'thor-host':
            if observed.get('arch') != 'aarch64' or 'Thor' not in observed.get('model', ''):
                raise ValueError('Missing native Thor host observation')
        else:
            raise ValueError('Unrecognized device observation')
    subprocess.run(['python3', '-IB', verifier], cwd=root, check=True)
    reviewed = set(row['inputs']) | {p for p in row['artifacts'] if p.startswith('docs/evidence/')}
    for suite in HOST_INSTALL_TESTS.intersection(reviewed):
        # A device identity or a source hash alone does not demonstrate that
        # an affected host test ran. Require its original successful output.
        log = row.get('host_unittest', {}).get(suite)
        if level != 2 or not log:
            reviewed.remove(suite)
            continue
        if log not in row['artifacts'] or log in (verifier, row['device']['record']):
            raise ValueError(f'Missing bound host unittest output for {suite}')
        output = (root / log).read_text()
        module = re.escape(suite[:-3].replace('/', '.'))
        if (not re.search(r'^test_\w+ \(' + module + r'\.\w+\.test_\w+\) .*? ok$', output, re.M)
                or not re.search(r'^Ran [1-9]\d* tests? in .*\n\s*OK\s*\Z', output, re.M)):
            raise ValueError(f'Expected executed host unittest cases for {suite}')
    return level, reviewed


def run_jobs(jobs):
    # Share setup only within this change. Each child gets just its own
    # bindings, and explicitly configured binaries keep their identity.
    sdk_jobs = {unit_for(path) for path in (CHAT_JS_TEST, BRIDGE_TEST, CLIENT_RECEIPTS_TEST,
                                           COMPLETIONS_JS_TEST, *EVAL_JS_TESTS)}
    probe_jobs = {unit_for(path): key for path, key in PROBE_VARIABLES.items()}
    with ExitStack() as resources:
        sdk = probe = schema = None
        for command in jobs:
            bindings = {}
            if command in sdk_jobs:
                if sdk is None:
                    sdk = resources.enter_context(pinned_node_sdk(ROOT / '.q4t-work/serve-protocol-20261103/sdk'))
                bindings['Q4T_NODE_SDK_DIR'] = str(sdk)
            key = probe_jobs.get(command)
            if key and key not in os.environ:
                if probe is None:
                    probe = resources.enter_context(temporary_probe())
                bindings[key] = str(probe)
            if (command == unit_for(command[-1]) and schema_suite(Path(command[-1]))
                    and not schema_versions_match()):
                if schema is None:
                    schema = resources.enter_context(schema_python())
                bindings['Q4T_SCHEMA_PYTHON'] = str(schema)
            subprocess.run(command, cwd=ROOT, check=True,
                           env={**os.environ, **bindings} if bindings else None)


def minimum_risk(paths, needs, receipt_levels):
    # Reuse verifies identities. Only changed receipts declare new work.
    return max([1, *needs.values(), *(receipt_levels[p] for p in paths if p in receipt_levels)])


def check_collaboration(pr, minimum_level, root=ROOT):
    """Bind the PR header to the actual tip in the depth-two merge checkout."""
    lines = (pr.get('body') or '').strip().splitlines()
    reference = lines and re.fullmatch(r'Refs: #([1-9][0-9]*)', lines[0].rstrip())
    if not reference or reference[1] == str(pr['number']):
        raise ValueError('Start the PR with Refs: #<primary Issue number>')
    level = len(lines) > 1 and re.fullmatch(r'Q4T-Level: L([123])', lines[1].rstrip())
    if not level or int(level[1]) < minimum_level:
        raise ValueError(f'Line two must declare Q4T-Level: L{minimum_level} or higher')
    if any(line.lstrip().startswith(('Refs:', 'Q4T-Level:')) for line in lines[2:]):
        raise ValueError('Declare the primary Issue and risk level only once')
    sha = pr['head']['sha']
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Expected a full GitHub head SHA')
    issue = '#' + reference[1]
    refs = git('show', '-s', '--format=%(trailers:key=Refs,valueonly)', sha, root=root)
    if refs.strip() != issue.encode():
        raise ValueError(f'End the PR tip commit with a Refs: {issue} trailer')
    print(f'Collaboration: {issue} L{level[1]} head {sha}. Verify Issue and review separately.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head', default='HEAD')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--evidence', action='append', default=[])
    parser.add_argument('--test', action='append', default=[], metavar='TEST=SOURCE')
    args = parser.parse_args()
    paths = changed(args.base, args.head)
    if not paths:
        raise SystemExit('No changed paths to qualify')
    jobs, receipts, needs = select(paths)
    jobs = set(jobs)
    receipts.update(args.evidence)
    explicit = list(args.test)
    event = os.environ.get('GITHUB_EVENT_PATH')
    pr = json.loads(Path(event).read_bytes()).get('pull_request') if event else None
    if pr:
        body = pr.get('body') or ''
        receipts.update(re.findall(r'^Q4T-Evidence: (docs/evidence/[^\s]+/change-validation\.json)\s*$', body, re.M))
        explicit += re.findall(r'^Q4T-Test: (\S+=\S+)\s*$', body, re.M)
    for item in explicit:
        test, sep, source = item.partition('=')
        path = Path(safe_path(test))
        if (not sep or source not in paths or not (ROOT / path).is_file()
                or (ROOT / path).is_symlink() or not (ROOT / path).resolve().is_relative_to(ROOT)
                or path.suffix not in ('.py', '.mjs')
                or not (path.name.startswith('test_') or path.name.endswith('.test.mjs'))):
            raise ValueError(f'Expected a tracked unit test and a changed source: {item}')
        git('ls-files', '--error-unmatch', '--', test)
        add_unit(test, jobs, needs)
        if test in HOST_INSTALL_TESTS:
            needs[source] = 2
        elif needs.get(source) == 1:
            del needs[source]
    jobs = sorted(jobs)
    print(json.dumps(dict(paths=paths, commands=jobs, evidence=sorted(receipts), requires=needs),
                     ensure_ascii=False, indent=2), flush=True)
    if args.plan:
        return
    if git('rev-parse', args.head).strip() != git('rev-parse', 'HEAD').strip():
        raise SystemExit('Check out the proposed head to execute its contracts')
    subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--'], cwd=ROOT, check=True)
    check_documents(paths, args.base, args.head)
    covered, receipt_levels = {}, {}
    for name in sorted(receipts):
        level, verified = verify_receipt(ROOT, name)
        receipt_levels[name] = level
        for path in verified:
            covered[path] = max(level, covered.get(path, 0))
    missing = [f'L{level} {p}' for p, level in needs.items() if covered.get(p, 0) < level]
    if missing:
        raise SystemExit('Add a focused test mapping or a matching validation receipt for: ' + ', '.join(missing))
    if pr or os.environ.get('GITHUB_EVENT_NAME') == 'pull_request':
        if not pr:
            raise ValueError('Expected pull_request event metadata')
        check_collaboration(pr, minimum_risk(paths, needs, receipt_levels))
    run_jobs(jobs)


if __name__ == '__main__':
    main()
