import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.ci import check_change as gate
from tools.ci import check_phase
from tools.ci import selected_unit
from tools.serve_protocol import build_probe


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.inventory = dict(sources_sha256={}, fields={}, completion_fields={}, routes={}, native_routes={})
        self.write(gate.INVENTORY, json.dumps(self.inventory))

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data)

    def test_docs_schedule_no_build(self):
        commands, _, needs = gate.select(['docs/STATUS.md', 'docs/serve-master-goals-v2.json'])
        self.assertEqual((commands, needs), ([gate.HANDOFF_CHECK], {}))
        self.assertEqual(gate.select(['docs/ARCHITECTURE.md']), ([], set(), {}))

    def test_application_counts_follow_the_guide_and_its_inputs(self):
        for source in ('docs/APPLICATION_SERVICE.md',
                       'docs/serve-chat-request-v1.schema.json',
                       'docs/serve-openapi-bundle-v1.json',
                       'tools/serve_audit/scope_routes.py'):
            with self.subTest(source=source):
                commands, _, _ = gate.select([source], self.root)
                self.assertIn(gate.MATRIX_COUNT_CHECK, commands)
        commands, _, _ = gate.select(['docs/APPLICATION_SERVICE.md',
                                      'docs/serve-openapi-bundle-v1.json'], self.root)
        self.assertEqual(commands.count(gate.MATRIX_COUNT_CHECK), 1)
        for other in ('docs/SDK_METHOD_COMPATIBILITY.md',
                      'docs/serve-vision-request-v1.schema.json'):
            self.assertNotIn(gate.MATRIX_COUNT_CHECK, gate.select([other], self.root)[0])

    def test_eval_readers_select_their_pinned_sdks(self):
        py = 'tools/serve_responses/test_eval_client.py'
        js = 'tools/serve_responses/eval_client.mjs'
        self.write(py, '')
        self.assertIn(py, selected_unit.RESPONSE_READER_TESTS)
        jobs, _, needs = gate.select([py.replace('test_', ''), js], self.root)
        self.assertCountEqual(jobs, [gate.unit_for(k) for k in (py, *gate.EVAL_JS_TESTS)])
        self.assertEqual(needs, {js: 1})
        with patch.dict(os.environ, Q4T_NODE_SDK_DIR=''), \
                patch.object(selected_unit, 'pinned_node_sdk') as sdk:
            sdk.return_value.__enter__.return_value = self.root
            for test in gate.EVAL_JS_TESTS:
                with selected_unit.node_environment(Path(test)) as env:
                    self.assertEqual(env['Q4T_NODE_SDK_DIR'], str(self.root))

    def test_handoff_check_follows_release_inputs(self):
        from tools.ci.client_handoff import FILES, FOLLOWUP_FILES, GOALS
        for name in gate.HANDOFF_INPUTS | {'docs/evidence/some-release/issued.json'}:
            self.assertIn(gate.HANDOFF_CHECK, gate.select([name], self.root)[0])
        for name in FILES + FOLLOWUP_FILES:
            self.assertIn(gate.HANDOFF_CHECK, gate.select([name], self.root)[0])
        self.write(GOALS, json.dumps(dict(execution_queue=dict(
            chat_responses_client_handoff=dict(reader_delivery='evidence/current/README.md'),
            tool_followup_client_handoff=dict(reader_delivery='evidence/followup/README.md'),
            project_title_client_handoff=dict(reader_delivery='evidence/title/README.md'),
            chat_responses_client_handoff_previous=dict(reader_delivery='evidence/previous/README.md')))))
        for source in ('tools/examples/response_project_title.py', 'tools/examples/js/response_project_title.mjs'):
            self.assertTrue(gate.handoff_affected([source], self.root))
        for entry in ('current', 'previous', 'followup', 'title', 'current-old', 'unrelated'):
            for filename in ('README.md', 'readback.json', 'change-validation.json'):
                activated = gate.handoff_affected([f'docs/evidence/{entry}/{filename}'], self.root)
                self.assertEqual(activated, entry in ('current', 'previous', 'followup', 'title'))
        self.assertNotIn(gate.HANDOFF_CHECK, gate.select(['docs/evidence/old/trace.json'])[0])

    def test_issuance_preserves_access_to_the_sdk_recovery_index(self):
        issued = 'docs/evidence/some-release/issued.json'
        for paths in ([issued], [gate.SDK_INDEX], [issued, gate.SDK_INDEX]):
            jobs, _, needs = gate.select(paths, self.root)
            self.assertEqual(jobs.count(gate.SDK_INDEX_CHECK), 1)
            if issued in paths:
                self.assertIn(gate.HANDOFF_CHECK, jobs)
                self.assertIn(issued, needs)
        for other in ('docs/STATUS.md', 'docs/serve-master-goals-v2.json',
                      'docs/evidence/previous/readback.json', 'docs/issued.json'):
            self.assertNotIn(gate.SDK_INDEX_CHECK, gate.select([other], self.root)[0])

    def test_link_review_selects_candidate_and_keeps_original_failure(self):
        folder = 'docs/evidence/case/'
        paths = [folder + 'native.json', folder + 'first-native.json', 'docs/native.json']
        for i, path in enumerate(paths):
            self.write(path, json.dumps({'input': i}))
        with patch.object(gate, 'check_native_parent') as review:
            gate.check_documents(paths, 'old', 'new', self.root)
        review.assert_called_once_with({'input': 0}, 'new', self.root)

    def test_actual_client_and_mixed_critical_diff(self):
        self.write('tools/examples/test_chat_client.py', '')
        paths = ['tools/examples/chat_client.py', 'src/runtime/scheduler.cpp']
        jobs, _, needs = gate.select(paths, self.root)
        self.assertCountEqual(jobs, [gate.HANDOFF_CHECK, gate.unit_for('tools/examples/test_chat_client.py'),
                                     gate.unit_for('tools/examples/test_project_query.py'),
                                     gate.unit_for('tools/examples/test_tool_recovery.py'),
                                     gate.unit_for('tools/examples/test_response_project_receipt.py'),
                                     gate.unit_for(gate.PROJECT_JS_RECEIPT),
                                     gate.unit_for(gate.AUDIO_SUITE), gate.unit_for(gate.STORED_HISTORY_SUITE),
                                     gate.unit_for(gate.FILE_SUITE),
                                     gate.unit_for(gate.BRIDGE_TEST), gate.unit_for(gate.CLIENT_RECEIPTS_TEST)])
        self.assertEqual(needs, {'src/runtime/scheduler.cpp': 2})
        self.assertEqual(gate.select(['src/server/chat_response_parser.cpp']),
                         (sorted([gate.PARSER_CONTRACT, gate.INVENTORY_CONTRACT,
                                  gate.SEMANTIC_CHECK]), set(), {}))
        self.assertEqual(gate.level_for('tests/server_http_response_test.cpp'), 1)

    def test_input_pins_are_checked_without_changing_risk_or_rebuilding(self):
        source = 'src/server/responses_jobs.cpp'
        self.write(gate.SEMANTICS, json.dumps({'sources_sha256': {source: 'old'}}))
        for path, level in ((source, 2), (gate.SEMANTICS, 1)):
            jobs, _, needs = gate.select([path], self.root)
            self.assertIn(gate.SEMANTIC_CHECK, jobs)
            self.assertNotIn(gate.REQUEST_CHECK, jobs)
            self.assertEqual(needs, {path: level})
        self.assertEqual(gate.select(['docs/STATUS.md'], self.root)[0], [gate.HANDOFF_CHECK])
        for path in (gate.CONTRACT_BUILDER, *gate.CHAT_SCHEMAS):
            jobs, _, needs = gate.select([path, source], self.root)
            self.assertIn(gate.REQUEST_CHECK, jobs)
            self.assertIn(gate.unit_for(gate.HISTORY_SUITE), jobs)
            self.assertNotIn(gate.SEMANTIC_CHECK, jobs)
            self.assertEqual(needs[source], 2)
        for source in ('tools/serve_protocol/check_contract.py', 'tools/serve_protocol/cases.py'):
            self.assertIn(gate.unit_for(gate.HISTORY_SUITE), gate.select([source], self.root)[0])

    def test_stored_chat_selects_both_sides_of_the_generated_dependency(self):
        for source in gate.STORED_HISTORY_SOURCES:
            with self.subTest(source=source):
                jobs, _, needs = gate.select([source], self.root)
                self.assertIn(gate.REQUEST_CHECK, jobs)
                self.assertIn(gate.unit_for(gate.STORED_HISTORY_SUITE), jobs)
                self.assertEqual(needs[source], 1)
        jobs, _, _ = gate.select(['docs/serve-chat-request-v1.schema.json'], self.root)
        self.assertNotIn(gate.unit_for(gate.STORED_HISTORY_SUITE), jobs)
        self.assertIn(gate.unit_for(gate.HISTORY_SUITE), jobs)
        for source in ('tools/serve_chat_storage/python_client.py', 'tools/serve_protocol/check_contract.py'):
            jobs, _, _ = gate.select([source], self.root)
            self.assertIn(gate.unit_for(gate.STORED_HISTORY_SUITE), jobs)
            self.assertNotIn(gate.REQUEST_CHECK, jobs)

    def test_audio_companion_selects_input_and_stored_checks(self):
        for source in (gate.AUDIO_VALIDATOR, gate.CONTRACT_BUILDER, 'tools/serve_protocol/check_contract.py'):
            with self.subTest(source=source):
                jobs, _, needs = gate.select([source], self.root)
                self.assertIn(gate.unit_for(gate.AUDIO_SUITE), jobs)
                self.assertIn(gate.unit_for(gate.STORED_HISTORY_SUITE), jobs)
                self.assertEqual(needs[source], 1)
                if source == gate.AUDIO_VALIDATOR:
                    self.assertEqual(len(jobs), 2)
                else:
                    self.assertIn(gate.unit_for(gate.FILE_SUITE), jobs)

    def test_candidate_inputs_include_generation_and_native_dependencies(self):
        for path in (gate.CONTRACT_BUILDER, gate.COMPLETION_SCHEMA, 'tools/serve_protocol/cases.py',
                     'tools/serve_protocol/check_contract.py', 'src/server/prediction.cpp',
                     'src/server/sampling.cpp', 'src/server/completion_plan.cpp',
                     'src/server/output_constraints.cpp'):
            with self.subTest(source=path):
                jobs, _, needs = gate.select([path], self.root)
                self.assertIn(gate.unit_for(gate.CANDIDATE_SUITE), jobs)
                self.assertEqual(needs[path], 2 if path.startswith('src/') else 1)
                if path == gate.COMPLETION_SCHEMA:
                    self.assertIn(gate.REQUEST_CHECK, jobs)
                    self.assertNotIn(gate.unit_for(gate.HISTORY_SUITE), jobs)

    def test_generation_schema_uses_focused_suite_without_changing_native_risk(self):
        for path in (gate.CONTRACT_BUILDER, 'tools/serve_protocol/generation_schema.py',
                     'tools/serve_protocol/check_contract.py', 'tools/serve_protocol/cases.py',
                     'tools/serve_protocol/response_tools.py', 'tools/serve_responses/build_contract.py',
                     'tools/serve_responses/stream_client.py',
                     'src/server/tool_result_contracts.cpp', 'src/server/tool_result_schema.cpp',
                     'docs/serve-application-v1.schema.json',
                     'src/server/responses_input.cpp', 'src/server/responses_plan.cpp',
                     'src/server/responses_tokens.cpp',
                     'src/server/schema_graph.cpp', 'src/server/output_constraints.cpp',
                     'src/server/output_schema.cpp', 'src/server/legacy_tools.cpp', *gate.CHAT_SCHEMAS):
            with self.subTest(source=path):
                jobs, _, needs = gate.select([path], self.root)
                self.assertIn(gate.unit_for(gate.GENERATION_SUITE), jobs)
                self.assertEqual(needs[path], 2 if path.startswith('src/') else 1)

    def test_mcp_history_inputs_run_focused_checks_and_keep_their_risk(self):
        command = ('python3', '-B', '-m', 'unittest',
                   'tools.serve_recovery.test_profile_mcp.BindingGuard')
        for source in ('tools/serve_ops/contracts.py',
                       'tools/serve_recovery/profile_mcp_reuse.py',
                       'tools/serve_recovery/profile_mcp_source.py',
                       'docs/evidence/serve-realtime-mcp-binding-delivery-20261120/reconstruct.py',
                       'docs/evidence/serve-realtime-mcp-binding-http-20261120/records.tar.gz',
                       'docs/evidence/serve-realtime-mcp-qualified-profiles-20261120/records.tar.gz'):
            with self.subTest(source=source):
                jobs, _, needs = gate.select([source], self.root)
                self.assertIn(command, jobs)
                self.assertEqual(needs, {source: gate.level_for(source)})
        self.write(gate.MCP_HISTORY_TEST, '')
        jobs, _, _ = gate.select([gate.MCP_HISTORY_TEST, 'tools/serve_ops/contracts.py'], self.root)
        self.assertIn(gate.unit_for(gate.MCP_HISTORY_TEST), jobs)
        self.assertNotIn(command, jobs)
        jobs, _, _ = gate.select(['docs/STATUS.md', 'tools/serve_ops/fixtures.py'], self.root)
        self.assertNotIn(command, jobs)

    def test_item_graph_and_fixture_run_the_same_native_differential(self):
        source = 'src/server/contracts/openai_item_types_v1.json'
        jobs, _, needs = gate.select([source], self.root)
        self.assertIn(gate.ITEM_CONTRACT, jobs)
        self.assertEqual(needs[source], gate.level_for(source))
        jobs, _, needs = gate.select(list(gate.ITEM_FIXTURES), self.root)
        self.assertCountEqual(jobs, [gate.ITEM_CONTRACT,
                                     gate.unit_for('tools/serve_responses/test_receipt_shapes.py')])
        self.assertFalse(needs)

    def test_conversation_shape_check_tracks_both_readers_and_their_inputs(self):
        paths = ['docs/serve-application-v1.schema.json', 'tools/serve_responses/receipt_shapes.py',
                 'tools/serve_responses/web_contract.py',
                 'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs',
                 'tools/serve_responses/write_client.py', 'tools/serve_responses/write_client.mjs']
        command = ('python3', '-IB', paths[1], '--check')
        for changed in [[p] for p in paths] + [paths]:
            with self.subTest(changed=changed):
                jobs, _, needs = gate.select(changed, self.root)
                self.assertEqual(jobs.count(command), 1)
                self.assertEqual(needs, dict.fromkeys(changed, 1))
        jobs, _, _ = gate.select(['docs/STATUS.md', 'tools/examples/chat_client.py'], self.root)
        self.assertNotIn(command, jobs)
        jobs, _, _ = gate.select(['tests/fixtures/responses_items/sdk_vectors.json'], self.root)
        self.assertCountEqual(jobs, [gate.ITEM_CONTRACT,
                                     gate.unit_for('tools/serve_responses/test_receipt_shapes.py')])

    def test_conversation_shape_check_rejects_stale_readers_without_rewriting(self):
        script = gate.RECEIPT_SHAPES
        schema = 'docs/serve-application-v1.schema.json'
        readers = [f'tools/serve_responses/{client}_client.{suffix}'
                   for client in ('stream', 'write') for suffix in ('py', 'mjs')]
        # The standalone readers embed the table, but its generator imports
        # the shared domain pattern from web_contract.
        originals = {name: (gate.ROOT/name).read_text() for name in gate.RECEIPT_INPUTS}
        for name, data in originals.items():
            self.write(name, data)

        def check():
            return subprocess.run(gate.RECEIPT_SHAPE_CHECK, cwd=self.root, capture_output=True,
                                  text=True, timeout=15)

        initial = check()
        self.assertEqual(initial.returncode, 0, initial.stderr)
        for name in [schema, *readers]:
            with self.subTest(changed=name):
                if name == schema:
                    source = json.loads(originals[name])
                    defs = source['$defs']
                    union = defs['conversation_item']['allOf'][0]['$ref'].split('/')[-1]
                    first = defs[union]['anyOf'][0]['$ref'].split('/')[-1]
                    defs[first]['properties']['future_field'] = {'type': 'string'}
                    changed = json.dumps(source)
                else:
                    prefix, marker, table = originals[name].partition('BEGIN generated conversation shapes')
                    self.assertTrue(marker)
                    changed = prefix + marker + table.replace("'function_call'", "'wrong_tag'", 1)
                self.assertNotEqual(changed, originals[name])
                self.write(name, changed)
                result = check()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Run python3 -IB ' + script, result.stderr)
                self.assertEqual((self.root/name).read_text(), changed)
                self.write(name, originals[name])

    def test_state_and_recovery_need_device_even_when_unit_exists(self):
        self.write('tools/serve_recovery/test_ledger.py', '')
        jobs, _, needs = gate.select(['tools/serve_recovery/ledger.py'], self.root)
        self.assertTrue(jobs)
        self.assertEqual(needs, {'tools/serve_recovery/ledger.py': 2})
        self.assertFalse(gate.select(['tools/serve_recovery/test_ledger.py'], self.root)[2])
        for name in ('tools/serve_service/nvml_policy.py', 'tools/serve_gateway/client_policy.py',
                     'tools/project_tasks/store.py', 'tools/evalscope/gpu_exclusive.py',
                     'tools/serve_soak/native_stage.py'):
            self.assertEqual(gate.level_for(name), 2)
        for name in ('tools/serve_startup_memory/config_check.py', 'tools/evalscope/performance_decision.py'):
            self.assertEqual(gate.level_for(name), 1)

    def test_unknown_file_cannot_get_documentation_only_pass(self):
        self.assertIn('implementation.new', gate.select(['docs/STATUS.md', 'implementation.new'])[2])
        self.assertIn('tools/serve_service/test_removed.py',
                      gate.select(['tools/serve_service/test_removed.py'], self.root)[2])

    def test_inventory_tracks_reviewed_new_and_removed_inputs(self):
        tracked = 'tools/serve_recovery/profile_migration.py'
        new = 'src/server/new_contract.cpp'
        removed = 'docs/evidence/old-receipt.json'
        self.inventory['sources_sha256'][tracked] = 'recorded'
        self.inventory['routes']['GET /test'] = {'evidence': [removed]}
        self.write(gate.INVENTORY, json.dumps(self.inventory))
        self.write(new, 'source')
        for path in (tracked, new, removed, gate.INVENTORY, gate.INVENTORY_CHECK):
            with self.subTest(path=path):
                jobs, _, needs = gate.select([path], self.root)
                self.assertIn(gate.INVENTORY_CONTRACT, jobs)
                if path in (tracked, new):
                    self.assertEqual(needs.get(path), 2)
        self.write(removed, 'restored')
        self.assertNotIn(gate.INVENTORY_CONTRACT, gate.select([removed], self.root)[0])

    def test_video_reader_runs_the_sdk_contract(self):
        jobs, _, needs = gate.select([gate.VIDEO + 'verify_python.py'])
        self.assertEqual(jobs, [('python3', '-IB', 'tools/ci/video_clients.py')])
        self.assertFalse(needs)

    def test_chat_replay_is_selected_when_its_sdk_or_wire_changes(self):
        for source in gate.CHAT_JS_INPUTS:
            with self.subTest(source=source):
                jobs, _, needs = gate.select([source], self.root)
                self.assertIn(gate.unit_for(gate.CHAT_JS_TEST), jobs)
                if source == gate.PREFLIGHT_AUDIO_WIRE:
                    self.assertIn(gate.unit_for('tools/examples/test_chat_client.py'), jobs)
                self.assertIn(source, needs)

    def test_bridge_and_journal_coverage_follows_direct_imports(self):
        bridge = gate.unit_for(gate.BRIDGE_TEST)
        receipts = gate.unit_for(gate.CLIENT_RECEIPTS_TEST)
        for path in gate.CHAT_BRIDGE_INPUTS:
            with self.subTest(path=path):
                jobs, _, _ = gate.select([path], self.root)
                self.assertTrue({bridge, receipts}.issubset(jobs))
        jobs, _, _ = gate.select([*gate.CHAT_BRIDGE_INPUTS, gate.BRIDGE_TEST,
                                  gate.CLIENT_RECEIPTS_TEST], self.root)
        self.assertEqual(jobs.count(bridge), 1)
        self.assertEqual(jobs.count(receipts), 1)
        for path in gate.PROJECT_QUERY_INPUTS:
            jobs, _, _ = gate.select([path], self.root)
            self.assertIn(bridge, jobs)
            self.assertNotIn(receipts, jobs)
        jobs, _, _ = gate.select(['docs/serve-transport-v1.schema.json'], self.root)
        self.assertCountEqual(jobs, [receipts, gate.unit_for(gate.STORED_HISTORY_SUITE),
                                     gate.REQUEST_CHECK])
        for path in ['docs/STATUS.md', 'tools/examples/vision_query.py', 'src/runtime/scheduler.cpp']:
            jobs, _, _ = gate.select([path], self.root)
            self.assertTrue({bridge, receipts}.isdisjoint(jobs))

    def test_project_application_contracts_follow_their_python_inputs(self):
        lookup = 'tools/examples/test_response_project_receipt.py'
        query = 'tools/examples/test_project_query.py'
        recovery = 'tools/examples/test_tool_recovery.py'
        suites = {lookup, query, recovery}
        commands = {gate.unit_for(path) for path in suites}
        cases = {
            'tools/examples/chat_client.py': suites,
            'tools/examples/deadline_http.py': suites,
            'tools/examples/test_chat_client.py': {query, recovery},
            'tools/examples/project_records.py': {query, lookup},
            'tools/examples/test_deadline_http.py': {query, recovery},
            'tools/examples/agent_tools_demo.py': {query, recovery},
            'tools/examples/project_query.py': {query},
            'tools/examples/response_project_receipt.py': {lookup},
            'tools/examples/js/response_project_store.py': {lookup},
            'tools/examples/tool_recovery.py': {query, recovery},
            'tools/serve_responses/stream_client.py': {lookup},
            'tools/project_tasks/store.py': {lookup},
            'tools/project_tasks/errors.py': {lookup},
            'docs/evidence/serve-chat-creation-receipt-20261217/observation.json.gz': {lookup},
            'docs/evidence/serve-project-receipt-recovery-20261217/observation.json.gz': {lookup},
            'docs/evidence/serve-storage-guard-release-20261216/issued.json': {lookup},
            'tools/serve_responses/stream_client.mjs': set(),
            'tools/examples/vision_query.py': set(),
            'docs/STATUS.md': set(),
            'src/runtime/scheduler.cpp': set(),
        }
        for path in suites:
            self.write(path, '')
            cases[path] = {path}
        for path, expected in cases.items():
            with self.subTest(source=path):
                jobs, _, needs = gate.select([path], self.root)
                self.assertCountEqual([job for job in jobs if job in commands],
                                      [gate.unit_for(test) for test in expected])
                if path.startswith(('tools/project_tasks/', 'src/')):
                    self.assertEqual(needs[path], 2)
        jobs, _, needs = gate.select(list(cases), self.root)
        self.assertCountEqual([job for job in jobs if job in commands], commands)
        self.assertEqual(needs['tools/project_tasks/store.py'], 2)
        self.assertEqual(needs['tools/project_tasks/errors.py'], 2)
        self.assertIn(gate.HANDOFF_CHECK, jobs)

    def test_node_project_lookup_follows_shared_inputs_without_an_sdk_install(self):
        test = 'tools/examples/js/test_response_project_receipt.mjs'
        helper = 'tools/examples/js/response_project_store.py'
        self.write(test, '')
        command = gate.unit_for(test)
        shared = (
            'tools/examples/chat_client.py', 'tools/examples/deadline_http.py',
            'tools/examples/project_records.py', 'tools/examples/response_project_receipt.py',
            'tools/examples/test_response_project_receipt.py',
            'tools/project_tasks/store.py', 'tools/project_tasks/errors.py',
            'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs',
            'tools/serve_protocol/sdk.mjs',
            'docs/evidence/serve-chat-creation-receipt-20261217/observation.json.gz',
            'docs/evidence/serve-project-receipt-recovery-20261217/observation.json.gz',
            'docs/evidence/serve-storage-guard-release-20261216/issued.json',
        )
        inputs = [test, helper, 'tools/examples/js/response_project_receipt.mjs', *shared]
        for path in inputs:
            with self.subTest(path=path):
                self.assertEqual(gate.select([path], self.root)[0].count(command), 1)
        jobs, _, needs = gate.select(inputs, self.root)
        self.assertEqual(jobs.count(command), 1)
        self.assertEqual(needs[helper], 1)
        self.assertEqual(needs['tools/project_tasks/store.py'], 2)
        for path in ('tools/examples/js/chat_client.mjs', 'tools/examples/test_chat_client.py',
                     'tools/examples/project_query.py', 'tools/examples/vision_query.py',
                     'docs/STATUS.md'):
            with self.subTest(path=path):
                self.assertNotIn(command, gate.select([path], self.root)[0])
        with patch.dict(os.environ, {}, clear=True), patch.object(selected_unit, 'pinned_node_sdk') as sdk:
            with selected_unit.node_environment(Path(test)) as env:
                self.assertIsNone(env)
            sdk.assert_not_called()
        with patch.object(gate, 'pinned_node_sdk') as sdk, patch.object(gate.subprocess, 'run'):
            gate.run_jobs([command])
            sdk.assert_not_called()

    def test_chat_suites_share_one_scoped_sdk_setup(self):
        with patch.object(gate, 'pinned_node_sdk') as sdk, patch.object(gate.subprocess, 'run') as run:
            sdk.return_value.__enter__.return_value = self.root
            gate.run_jobs([gate.POLICY_TEST])
            sdk.assert_not_called()
            gate.run_jobs([gate.unit_for(gate.BRIDGE_TEST), gate.POLICY_TEST,
                           gate.unit_for(gate.COMPLETIONS_JS_TEST),
                           gate.unit_for(gate.CLIENT_RECEIPTS_TEST), gate.unit_for(gate.CHAT_JS_TEST)])
            sdk.assert_called_once()
            sdk.return_value.__exit__.assert_called_once()
            self.assertEqual(len(run.call_args_list), 6)
            for call in run.call_args_list:
                self.assertTrue(call.kwargs['check'])
                if call.args[0] == gate.POLICY_TEST:
                    self.assertIsNone(call.kwargs['env'])
                else:
                    self.assertEqual(call.kwargs['env']['Q4T_NODE_SDK_DIR'], str(self.root))

    def test_request_probe_selection_retains_scope_and_proof(self):
        suites = gate.PROBE_VARIABLES
        self.assertEqual(len(suites), len(set(suites.values())))
        self.assertEqual(len(suites), 8)
        for path in suites:
            self.assertTrue((gate.ROOT / path).is_file())
        self.assertNotIn('tools/serve_schema_v2/test_media.py', suites)
        for source in ('tools/serve_protocol/build_probe.py', 'tools/serve_protocol/contract_probe.cpp'):
            jobs, _, needs = gate.select([source], self.root)
            self.assertEqual(set(jobs), set(map(gate.unit_for, suites)))
            self.assertEqual(needs, {source: gate.level_for(source)})
        suite = 'tools/serve_custom_tools/test_acceptance.py'
        self.write(suite, '')
        jobs, _, _ = gate.select(['tools/serve_custom_tools/acceptance.py'], self.root)
        self.assertEqual(jobs, [gate.unit_for(suite)])

    def test_request_drivers_share_one_build_and_scoped_schema_environment(self):
        paths = list(gate.PROBE_VARIABLES)
        schema = selected_unit.SCHEMA_DRIVERS
        self.assertEqual({p for p in paths if selected_unit.schema_suite(Path(p))}, schema)
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(gate, 'temporary_probe') as probe, \
                patch.object(gate, 'schema_python') as python, \
                patch.object(gate, 'schema_versions_match', return_value=False), \
                patch.object(gate.subprocess, 'run') as run:
            probe.return_value.__enter__.return_value = self.root / 'cpu'
            python.return_value.__enter__.return_value = self.root / 'python'
            gate.run_jobs([gate.POLICY_TEST, gate.unit_for('tools/serve_schema_v2/test_media.py')])
            self.assertTrue(all(call.kwargs['env'] is None for call in run.call_args_list))
            probe.assert_not_called()
            python.assert_not_called()
            run.reset_mock()
            gate.run_jobs(list(map(gate.unit_for, paths)))
            probe.assert_called_once()
            python.assert_called_once()
            probe.return_value.__exit__.assert_called_once()
            python.return_value.__exit__.assert_called_once()
            for path, call in zip(paths, run.call_args_list, strict=True):
                expected = {gate.PROBE_VARIABLES[path]: str(self.root / 'cpu')}
                if path in schema:
                    expected['Q4T_SCHEMA_PYTHON'] = str(self.root / 'python')
                self.assertEqual(call.kwargs['env'], expected)
            self.assertEqual(dict(os.environ), {})

    def test_explicit_probe_never_falls_back_and_failed_jobs_cleanup(self):
        path = 'tools/serve_custom_tools/test_acceptance.py'
        key = gate.PROBE_VARIABLES[path]
        with patch.dict(os.environ, {key: '/missing'}, clear=True), \
                patch.object(gate, 'temporary_probe') as probe, \
                patch.object(gate.subprocess, 'run') as run:
            self.assertEqual(build_probe.driver_probe(self, path), '/missing')
            gate.run_jobs([gate.unit_for(path)])
            probe.assert_not_called()
            self.assertIsNone(run.call_args.kwargs['env'])
            del os.environ[key]
            run.side_effect = subprocess.CalledProcessError(1, 'driver')
            with self.assertRaises(subprocess.CalledProcessError):
                gate.run_jobs([gate.unit_for(path)])
            probe.return_value.__exit__.assert_called_once()

    def test_rename_preserves_old_risk_and_new_link_must_exist(self):
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root).decode().strip()
        git('init', '-q')
        git('config', 'user.name', 'Fixture')
        git('config', 'user.email', 'fixture@example.invalid')
        self.write('src/runtime/a.cpp', 'code')
        self.write('docs/notes.md', '# notes\n')
        git('add', '.')
        git('commit', '-qm', 'base')
        base = git('rev-parse', 'HEAD')
        git('mv', 'src/runtime/a.cpp', 'docs/new.md')
        self.write('docs/notes.md', '[missing](absent.md)\n')
        git('commit', '-qam', 'rename')
        paths = gate.changed(base, 'HEAD', self.root)
        self.assertEqual(set(paths), {'src/runtime/a.cpp', 'docs/new.md', 'docs/notes.md'})
        self.assertEqual(gate.select(paths, self.root)[2], {'src/runtime/a.cpp': 2})
        with self.assertRaisesRegex(ValueError, 'no target'):
            gate.check_documents(paths, base, 'HEAD', self.root)

    def fixture(self):
        area = 'docs/evidence/case/'
        source = 'src/runtime/a.cpp'
        self.write(source, 'source')
        self.write(area + 'verify.py', "from pathlib import Path\n"
                   "if Path(__file__).with_name('result').read_text() != '42': raise SystemExit(1)\n")
        self.write(area + 'result', '42')
        self.write(area + 'lease.json', json.dumps(dict(status='COMPLETED', child_returncode=0,
                   compute_backend='nvml', nvml_session=dict(completed_queries=2, worker_reaped=True, status='OK'))))
        hashes = lambda paths: {k: gate.file_digest(self.root / k) for k in paths}
        row = dict(level=2, inputs=hashes([source]), verify=area + 'verify.py',
                   device=dict(kind='gpu-lease', record=area + 'lease.json'),
                   artifacts=hashes([area + n for n in ('verify.py', 'result', 'lease.json')]))
        name = area + 'change-validation.json'
        self.write(name, json.dumps(row))
        return row, name

    def test_reusable_evidence_binds_inputs_and_observed_result(self):
        row, name = self.fixture()
        self.write('docs/unrelated.md', 'new')
        level, covered = gate.verify_receipt(self.root, name)
        self.assertEqual(level, 2)
        self.assertIn('src/runtime/a.cpp', covered)
        self.write('src/runtime/a.cpp', 'changed')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            gate.verify_receipt(self.root, name)
        self.write('src/runtime/a.cpp', 'source')
        path = 'docs/evidence/case/result'
        self.write(path, 'wrong')
        row['artifacts'][path] = gate.file_digest(self.root / path)
        self.write(name, json.dumps(row))
        with self.assertRaises(subprocess.CalledProcessError):
            gate.verify_receipt(self.root, name)

    def test_failed_lease_and_missing_observations_are_rejected(self):
        row, name = self.fixture()
        path = row['device']['record']
        self.write(path, json.dumps({'status': 'ENV_ABORT', 'child_returncode': 0}))
        row['artifacts'][path] = gate.file_digest(self.root / path)
        self.write(name, json.dumps(row))
        with self.assertRaisesRegex(ValueError, 'lease'):
            gate.verify_receipt(self.root, name)

        del row['artifacts'][path]
        self.write(name, json.dumps(row))
        with self.assertRaisesRegex(ValueError, 'separate behavior result'):
            gate.verify_receipt(self.root, name)

    def test_host_install_suites_require_device_results_for_direct_and_sibling_changes(self):
        for path in gate.HOST_INSTALL_TESTS:
            self.write(path, 'test fixture')
        production = 'tools/serve_recovery/host_install.py'
        jobs, _, needs = gate.select([production, *gate.HOST_INSTALL_TESTS], self.root)
        self.assertEqual(jobs, [])
        self.assertEqual(needs, dict.fromkeys([production, *gate.HOST_INSTALL_TESTS], 2))
        for module in ('host_install', 'host_systemd', 'device_domain', 'device_resource',
                       'resource_install', 'resource_memory'):
            source = f'tools/serve_recovery/{module}.py'
            with self.subTest(source=source):
                jobs, _, needs = gate.select([source], self.root)
                self.assertEqual(jobs, [])
                self.assertEqual(needs, {source: 2, f'tools/serve_recovery/test_{module}.py': 2})

    def test_cold_issuer_and_owner_checks_follow_their_callers(self):
        source = 'tools/serve_recovery/cold_authority.py'
        jobs, _, needs = gate.select([source], self.root)
        self.assertEqual(jobs, [])
        self.assertEqual(needs, {source: 2, 'tools/serve_recovery/test_cold_issuer.py': 2})
        owner = 'tools/serve_recovery/acceptance_owner.py'
        jobs, _, needs = gate.select([owner], self.root)
        self.assertEqual(needs, {owner: 2})
        self.assertEqual(jobs, [gate.unit_for('tools/serve_recovery/test_' + name + '.py')
                                for name in ('cold_host_acceptance', 'outer_acceptance')])

    def test_host_install_source_hash_needs_a_bound_executed_case(self):
        row, name = self.fixture()
        suite = 'tools/serve_recovery/test_host_install.py'
        self.write(suite, 'test fixture')
        row['inputs'][suite] = gate.file_digest(self.root / suite)
        self.write(name, json.dumps(row))
        self.assertNotIn(suite, gate.verify_receipt(self.root, name)[1])
        log = 'docs/evidence/case/suite.log'
        row['host_unittest'] = {suite: log}
        self.write(name, json.dumps(row))
        with self.assertRaisesRegex(ValueError, 'bound host unittest'):
            gate.verify_receipt(self.root, name)
        passed = ('test_case (tools.serve_recovery.test_host_install.HostTests.test_case) ... ok\n'
                  '\nRan 1 test in 0.3s\n\nOK\n')
        for raw in (passed.replace('test_host_install.', 'test_other.'),
                    passed.replace('... ok', '... skipped'), passed.replace('OK', 'FAILED')):
            self.write(log, raw)
            row['artifacts'][log] = gate.file_digest(self.root / log)
            self.write(name, json.dumps(row))
            with self.assertRaisesRegex(ValueError, 'executed host unittest'):
                gate.verify_receipt(self.root, name)
        self.write(log, passed)
        row['artifacts'][log] = gate.file_digest(self.root / log)
        self.write(name, json.dumps(row))
        self.assertIn(suite, gate.verify_receipt(self.root, name)[1])

    def test_native_policy_fixture_is_private_scoped_and_respects_override(self):
        suite = Path('tools/serve_recovery/test_quota_usage_admin.py')
        with patch.dict(os.environ, {}, clear=True), patch.object(selected_unit.subprocess, 'run') as run:
            with selected_unit.policy_fixture(Path('tools/serve_recovery/test_gateway.py')):
                self.assertNotIn('Q4T_LIMITS_FIXTURE', os.environ)
            with patch.dict(os.environ, Q4T_LIMITS_FIXTURE='prebuilt'):
                with selected_unit.policy_fixture(suite):
                    self.assertEqual(os.environ['Q4T_LIMITS_FIXTURE'], 'prebuilt')
            run.assert_not_called()
            with selected_unit.policy_fixture(suite):
                binary = Path(os.environ['Q4T_LIMITS_FIXTURE'])
                self.assertTrue(binary.parent.is_dir())
                self.assertEqual(binary.name, 'q4t_client_policy_fixture')
            self.assertFalse(binary.parent.exists())
            self.assertNotIn('Q4T_LIMITS_FIXTURE', os.environ)
            self.assertEqual(run.call_count, 2)
            self.assertIn('-DQ4T_CLIENT_POLICY_FIXTURE_ONLY=ON', run.call_args_list[0].args[0])
            self.assertIn(binary.name, run.call_args_list[1].args[0])

    def test_schema_setup_is_limited_to_affected_protocol_suites(self):
        self.assertTrue(selected_unit.schema_suite(Path('tools/serve_responses/test_batches_acceptance.py')))
        self.assertTrue(selected_unit.schema_suite(Path('tools/serve_responses/test_agent_history_contract.py')))
        self.assertTrue(selected_unit.schema_suite(Path('tools/serve_chat_storage/test_contract.py')))
        self.assertTrue(selected_unit.schema_suite(Path('tools/serve_responses/test_contract.py')))
        self.assertTrue(selected_unit.schema_suite(Path('tools/serve_responses/test_web_contract.py')))
        self.assertFalse(selected_unit.schema_suite(Path('tools/serve_chat_storage/test_acceptance.py')))
        for module in ('chat_moderation', 'chat_output_contract', 'chat_annotations'):
            path = Path('tools/serve_protocol/test_' + module + '.py')
            self.assertTrue(selected_unit.schema_suite(path))
        for name in ('tools/examples/test_chat_client.py', 'tools/serve_protocol/test_client_receipts.py',
                     'tools/serve_protocol/sdk.mjs'):
            self.assertFalse(selected_unit.schema_suite(Path(name)))
        pins = dict(line.split('==') for line in selected_unit.SCHEMA_REQUIREMENTS.read_text().splitlines()
                    if line and not line.startswith('#'))
        with patch.object(selected_unit.metadata, 'version', side_effect=pins.__getitem__):
            self.assertTrue(selected_unit.schema_versions_match())
            pins['referencing'] = 'unverified'
            self.assertFalse(selected_unit.schema_versions_match())
        with patch.object(selected_unit.metadata, 'version',
                          side_effect=selected_unit.metadata.PackageNotFoundError):
            self.assertFalse(selected_unit.schema_versions_match())

    def test_wheel_installation_targets_only_the_private_interpreter(self):
        executable = self.root / 'bin/python'
        for bundled in (True, False):
            with self.subTest(bundled=bundled), \
                    patch.object(selected_unit.util, 'find_spec', return_value=object() if bundled else None), \
                    patch.object(selected_unit.subprocess, 'run') as run:
                self.assertEqual(selected_unit.install_test_env(self.root, '-r', 'versions.txt'), executable)
                create, install = run.call_args_list
                self.assertTrue(create.kwargs['check'] and install.kwargs['check'])
                self.assertEqual(create.args[0][-1], self.root)
                self.assertEqual('--without-pip' in create.args[0], not bundled)
                command = install.args[0]
                self.assertIn('--only-binary=:all:', command)
                self.assertEqual(command[-2:], ['-r', 'versions.txt'])
                if bundled:
                    self.assertEqual(command[0], executable)
                else:
                    self.assertEqual(command[command.index('--python')+1], executable)

    def test_selected_python_suite_requires_an_executed_test(self):
        test = 'test_selection.py'
        for source in ('', 'import unittest\n@unittest.skip("unavailable")\n'
                       'class T(unittest.TestCase):\n def test_one(self): pass\n'):
            self.write(test, source)
            result = subprocess.run(['python3', '-IB', gate.ROOT / 'tools/ci/selected_unit.py', test],
                                    cwd=self.root, capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_selected_node_suite_requires_an_executed_test(self):
        runner = gate.ROOT / 'tools/ci/selected_unit.py'
        prefix = "import { test } from 'node:test'; "
        for source, ok in (
            ('', False),
            ("console.log('# pass 8\\n# fail 0');", False),
            (prefix + "test.skip('absent', () => {});", False),
            (prefix + "test('fails', () => { throw Error(); });", False),
            (prefix + "import {statSync} from 'node:fs'; test('ran', () => {"
             "if (!statSync(process.env.Q4T_TEST_OUTPUT_DIR).isDirectory()) throw Error(); });", True),
        ):
            with self.subTest(source=source):
                self.write('test_selection.mjs', source)
                env = os.environ.copy()
                env.pop('Q4T_TEST_OUTPUT_DIR', None)
                result = subprocess.run(['python3', '-IB', runner, 'test_selection.mjs'],
                                        cwd=self.root, capture_output=True, env=env)
                self.assertEqual(result.returncode == 0, ok, result)
        for path, counter in selected_unit.EVAL_JS_TESTS.items():
            for count in (False, 0, 1):
                with self.subTest(path=path, count=count):
                    self.write(path, 'console.log(' + json.dumps(json.dumps({counter: count})) + ');')
                    result = subprocess.run(['python3', '-IB', runner, path], cwd=self.root,
                                            env=dict(os.environ, Q4T_NODE_SDK_DIR=str(self.root)),
                                            capture_output=True)
                    self.assertEqual(result.returncode == 0, count == 1, result)

    def test_reuse_does_not_raise_risk_or_hide_new_device_work(self):
        old = 'docs/evidence/serve-private-tenant-reads-20261215/change-validation.json'
        new = 'docs/evidence/new/change-validation.json'
        self.assertEqual(gate.minimum_risk(['docs/STATUS.md'], {}, {old: 2}), 1)
        self.assertEqual(gate.minimum_risk([new], {}, {old: 2, new: 1}), 1)
        self.assertEqual(gate.minimum_risk([new], {}, {new: 2}), 2)
        self.assertEqual(gate.minimum_risk(['src/core.cpp'], {'src/core.cpp': 2}, {old: 2}), 2)

    def test_collaboration_binds_tip_issue_and_risk(self):
        def commit(message):
            subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
                            'commit', '-q', '--allow-empty', '-m', message], cwd=self.root, check=True)
            return gate.git('rev-parse', 'HEAD', root=self.root).decode().strip()

        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        subject = commit('Refs: #6')
        wrong = commit('Change one field\n\nRefs: #7')
        tip = commit('Fix cancellation\n\nRefs: #6\nQ4T-Evidence: receipt')
        body = 'Refs: #6\r\nQ4T-Level: L2\r\n\r\nScope'
        pr = dict(number=9, head=dict(sha=tip), body=body)
        gate.check_collaboration(pr, 2, self.root)
        for value in (None, '', 'See #6', body.replace('L2', 'L1'), body.replace('L2', 'L4'),
                      body.replace('#6', '#0'), body.replace('#6', '#9'),
                      body + '\nRefs: #7', body + '\n  Refs: #7', body + '\n  Q4T-Level: L1', '```\n' + body + '\n```'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                gate.check_collaboration(dict(pr, body=value), 2, self.root)
        for sha in (subject, wrong, 'HEAD'):
            with self.subTest(sha=sha), self.assertRaises(ValueError):
                gate.check_collaboration(dict(pr, head=dict(sha=sha)), 2, self.root)

    def test_execution_modes_preserve_phase_checks(self):
        full = (gate.ROOT / '.github/workflows/host-checks.yml').read_text()
        header, jobs = full.split('\njobs:', 1)
        self.assertNotIn('pull_request:', header)
        self.assertIn('q4t-rc-*', header)
        self.assertIn('workflow_dispatch:', header)
        self.assertIn('ctest --test-dir build/public-host --no-tests=error', jobs)
        setup, lookup = jobs.split('      - name: Check Python and Node project release lookups\n')
        self.assertIn('npm ci --prefix build/public-host/sdk', setup)
        step = lookup.split('      - name:', 1)[0]
        self.assertIn('Q4T_LOOKUP_SDK_DIR: ${{ github.workspace }}/build/public-host/sdk', step)
        for suite in ('tools/examples/test_response_project_receipt.py', gate.PROJECT_JS_RECEIPT):
            self.assertIn('python3 -IB tools/ci/selected_unit.py ' + suite, step)
        self.assertNotIn('continue-on-error', step)
        self.assertNotIn('if:', step)
        normal = (gate.ROOT / '.github/workflows/change-checks.yml').read_text()
        self.assertIn('  pull_request:', normal)
        self.assertIn('synchronize, edited', normal)
        self.assertIn('  host-contracts:', normal)
        self.assertIn('persist-credentials: false', normal)
        self.assertNotIn('continue-on-error', normal)
        self.assertIn('rev-parse HEAD^2', normal)
        self.assertIn('check_change.py --base', normal)

    def test_phase_binds_exact_head_and_rejects_stale_or_skipped_gates(self):
        row = dict(id=1, head_sha='head', name='Phase host contracts', path=check_phase.WORKFLOW,
                   event='push', head_branch='q4t-rc-first', status='completed', conclusion='success')
        self.assertIs(check_phase.select([row], 'head'), row)
        for bad in [dict(row, head_sha='other'), dict(row, head_branch='main'),
                    dict(row, event='pull_request'), dict(row, status='in_progress', id=2)]:
            with self.assertRaises(ValueError):
                check_phase.select([row, bad] if bad['id'] == 2 else [bad], 'head')
        job = dict(name='phase-host-contracts', conclusion='success', steps=[
            dict(name='Build with warnings as errors', conclusion='success'),
            dict(name='Run all public host contracts', conclusion='success')])
        check_phase.verify_job([job])
        job['steps'][1]['conclusion'] = 'skipped'
        with self.assertRaises(ValueError):
            check_phase.verify_job([job])


if __name__ == '__main__':
    unittest.main()
