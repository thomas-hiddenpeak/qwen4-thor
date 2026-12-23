"""Qualify a widget and pending form across primary and light profiles."""
from functools import partial
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
from typing import Callable

from tools.serve_chat_storage import parts_profiles
from tools.serve_responses import approval_identifiers_profiles as approval_ids
from tools.serve_responses import local_shell_profiles as local_shell
from tools.serve_responses import client_patch_profiles as patch
from tools.serve_responses import client_shell_profiles as shell
from tools.serve_responses import chatkit_interrupted_retry_profiles as interrupted
from tools.serve_responses import compact_window_profiles as windows
from tools.serve_responses import node_sdk_profiles as node_sdk
from tools.serve_responses import program_sdk_profiles as program_sdk
from tools.serve_responses import mcp_error_profiles as mcp_error
from tools.serve_responses import cache_retention_profiles as cache_retention
from tools.serve_responses import video_layer_profiles as layers
from tools.serve_responses import video_track_grid_profiles as grid
from tools.serve_responses import program_fork_profiles as forks
from tools.serve_responses import conversation_compaction_profiles as compact_profiles
from tools.serve_preflight import null_history_profiles
from tools.serve_recovery import profile_live_reuse as reuse, profile_record
from tools.serve_responses import agent_session_control_profiles as session_controls
from tools.serve_responses import eval_cancel_profiles, failure_profiles, video_clip_profiles, tool_map_profiles
from tools.serve_responses import frame_profiles, media_profiles, visual_profiles
from tools.serve_responses import chatkit_image_profiles as images
from tools.serve_responses import chatkit_widget_profiles as widgets
from tools.serve_responses import chatkit_workflow_profiles as workflows
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_responses.assistant_profiles import COMMON
from tools.serve_service import package

ROOT = lifecycle.ROOT
RELEASE = ROOT / 'docs/evidence/serve-chatkit-retry-20261125/delivery.json'
PROOF = ROOT / 'docs/evidence/serve-chatkit-actions-20261125/business.json'
FORM = ROOT / 'docs/evidence/serve-chatkit-structured-20261125/business.json'
ACTOR = Path(__file__).with_name('chatkit_actions_profile_sdk.mjs').resolve()
KEY = 'chatkit_actions_handoff'
RECEIPT = reuse.CHATKIT_ACTIONS_RECEIPT


BROWSER_RELEASE = ROOT / 'docs/evidence/serve-chatkit-actions-20261125/delivery.json'
BROWSER_PROOF = ROOT / 'docs/evidence/serve-chatkit-browser-output-20261125/business.json'
BROWSER_ACTOR = Path(__file__).with_name('chatkit_browser_profile_sdk.mjs').resolve()
BROWSER_KEY = 'chatkit_browser_output_handoff'


GENERATION_RELEASE = ROOT / 'docs/evidence/serve-chatkit-browser-output-20261125/delivery.json'
GENERATION_PROOF = ROOT / 'docs/evidence/serve-chatkit-generation-stream-20261125/combined.json'
GENERATION_ACTOR = Path(__file__).with_name('chatkit_generation_profile_sdk.mjs').resolve()
GENERATION_KEY = 'chatkit_generation_handoff'


def prepare_generation(out, build, deployment):
    proof = package.read(GENERATION_PROOF)
    binary = package.sha(build / 'q4t')
    package.require(proof['binary'] == binary and proof['cancelled'] and
                    proof['web_modes'] == ['live', 'cached'] and proof['web_requests'] == 1 and
                    proof['source_citations'] == 2 and proof['terminal_errors'] == 1,
                    'candidate lacks real interrupted generation and citation evidence')
    lifecycle.prepare_candidate(out, build, deployment, GENERATION_RELEASE, reuse.CHATKIT_BROWSER_REVIEWED,
                                GENERATION_KEY, [GENERATION_PROOF, GENERATION_RELEASE, GENERATION_ACTOR,
                                                 Path(__file__), Path(lifecycle.__file__)])


def check_generation_result(row, previous=None):
    expected = str(package.read(GENERATION_RELEASE)['publication']['publication_revision'])
    source = row['source']
    ids = {'workflow': 'agent_', 'thread': 'cthr_', 'file': 'file_', 'item': 'msg_', 'user': 'item_'}
    package.require(row['sdk'] == '7.47.0' and row['chat'] == '42' and row['revision'] == expected
                    and all(source[key].startswith(prefix) for key, prefix in ids.items())
                    and source['received'].strip() and source['partial'].startswith(source['received'])
                    and len(source['document_sha256']) == 64, 'invalid original partial or source document')
    if previous is None:
        package.require(row['phase'] == 'primary' and 'recovered' not in row,
                        'primary must leave the interrupted document review in its thread')
        return
    check_generation_result(previous)
    result = row['recovered']
    recovered_ids = result['ids']
    package.require(row['phase'] == 'light' and source == previous['source'] and
                    len(recovered_ids) == len(set(recovered_ids)) == 4 and
                    recovered_ids[:2] == [source['user'], source['item']] and
                    recovered_ids[2].startswith('item_') and recovered_ids[3].startswith('msg_') and
                    result['answer'] == expected and result['file_sha256'] == source['document_sha256'] and
                    result['peer'] == result['sibling'] == 404,
                    'document, partial message, client isolation or continued answer changed')


def prepare_browser(out, build, deployment):
    proof = package.read(BROWSER_PROOF)
    final = proof['runs']['02']
    package.require(final['run']['status'] == 'PASS' and final['run']['unchanged_default'] and
                    final['binary'] == package.sha(build/'q4t') and
                    len(set(final['review']['actual_event_kinds'])) == 12 and
                    final['review']['previous_counterexamples'] == 4 and
                    proof['cancel']['committed_cancelled_title'] is False,
                    'current engine lacks qualified browser output and cancellation')
    lifecycle.prepare_candidate(out, build, deployment, BROWSER_RELEASE, reuse.CHATKIT_ACTIONS_REVIEWED,
                                BROWSER_KEY, [BROWSER_PROOF, BROWSER_RELEASE, BROWSER_ACTOR,
                                              Path(__file__), Path(lifecycle.__file__)])


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    combined = proof['combined']
    package.require(proof['run']['status'] == combined['run']['status'] == 'PASS' and
                    combined['run']['unchanged_default'] and proof['reference_operations'] == 16 and
                    len(set(proof['candidate_operations'])) == 16 and combined['actor'] == package.sha(ACTOR)
                    and combined['engine'] == package.sha(build/'q4t') and
                    package.read(FORM)['upstream_check']['persisted_rows_validated'] == 2,
                    'missing independently checked form, action, or combined engine')
    lifecycle.prepare_candidate(out, build, deployment, RELEASE, reuse.CHATKIT_RETRY_REVIEWED,
                                KEY, [PROOF, FORM, RELEASE, ACTOR, Path(__file__), Path(lifecycle.__file__)])


def check_source(row, release):
    expected = str(package.read(release)['publication']['publication_revision'])
    package.require(row['sdk'] == '7.47.0' and row['chat'] == '42' and row['revision'] == expected,
                    'unexpected SDK, core chat or release')
    source = row['source']
    identifiers = dict(workflow='agent_', file='file_', thread='cthr_', widget='item_',
                       form='fc_', call='call_', user='item_')
    package.require(all(source[k].startswith(prefix) for k, prefix in identifiers.items())
                    and len({source[k] for k in identifiers}) == len(identifiers),
                    'missing original workflow, thread, widget or tool identity')
    return expected, source


def check_result(row, previous=None):
    expected, source = check_source(row, RELEASE)
    if previous is None:
        package.require(row['phase'] == 'primary' and 'recovered' not in row,
                        'primary must leave the form pending')
        return
    check_result(previous)
    result = row['recovered']
    ids = result['ids']
    package.require(row['phase'] == 'light' and source == previous['source'] and
                    result['foreign'] == result['deleted'] == 404 and
                    result['new_turn'] == result['untyped'] == result['duplicate'] == 409 and
                    result['answered_form'] == source['form'] and result['call'] == source['call'] and
                    result['answer'] == expected and result['widget_label'] == 'verified ' + expected and
                    len(ids) == len(set(ids)) == 4 and ids[:3] == [source['user'],source['form'],source['widget']]
                    and ids[3].startswith('msg_'), 'persisted widget, form identity or answer changed')


def check_browser_result(row, previous=None):
    expected, source = check_source(row, BROWSER_RELEASE)
    if previous is None:
        package.require(row['phase'] == 'primary' and 'recovered' not in row,
                        'primary must leave the release question pending')
        return
    check_browser_result(previous)
    r = row['recovered']
    ids = r['ids']
    package.require(row['phase'] == 'light' and source == previous['source'] and
                    r['title'] == 'Verified ' + expected and r['answer'] == expected and
                    r['removed'] == source['widget'] and r['answered_form'] == source['form'] and
                    r['call'] == source['call'] and len(ids) == len(set(ids)) == 3 and
                    ids[:2] == [source['user'], source['form']] and ids[2].startswith('msg_') and
                    r['events'] == ['stream_options','progress_update','notice','thread.item.removed','thread.updated']
                    and r['late_error'] == 'error' and r['peer'] == r['missing'] == 404 and r['duplicate'] == 409,
                    'browser stream, committed title, removed widget or completed form changed')


@dataclass(frozen=True)
class Handoff:
    key: str
    release: Path
    actor: Path
    receipt: str
    predecessor: str
    reviewed: dict
    check: Callable


def handoff(plan):
    if node_sdk.KEY in plan:
        return Handoff(node_sdk.KEY, node_sdk.RELEASE, node_sdk.ACTOR,
                       reuse.NODE_SDK_RECEIPT, reuse.PROGRAM_SDK_RECEIPT,
                       reuse.PROGRAM_SDK_REVIEWED, node_sdk.check)
    if program_sdk.KEY in plan:
        return Handoff(program_sdk.KEY, program_sdk.RELEASE, program_sdk.ACTOR,
                       reuse.PROGRAM_SDK_RECEIPT, reuse.COMPACT_MEDIA_RECEIPT,
                       reuse.COMPACT_MEDIA_REVIEWED, program_sdk.check)
    if windows.MEDIA.key in plan:
        return Handoff(windows.MEDIA.key, windows.RELEASE, windows.ACTOR,
                       reuse.COMPACT_MEDIA_RECEIPT, reuse.MCP_ERROR_RECEIPT,
                       reuse.MCP_ERROR_REVIEWED, partial(windows.check, suite=windows.MEDIA))
    if windows.KEY in plan:
        return Handoff(windows.KEY, windows.RELEASE, windows.ACTOR, reuse.COMPACT_WINDOW_RECEIPT,
                       reuse.MCP_ERROR_RECEIPT, reuse.MCP_ERROR_REVIEWED, windows.check)
    if mcp_error.KEY in plan:
        return Handoff(mcp_error.KEY, mcp_error.RELEASE, mcp_error.ACTOR, reuse.MCP_ERROR_RECEIPT,
                       reuse.CACHE_RETENTION_RECEIPT, reuse.CACHE_RETENTION_REVIEWED, mcp_error.check)
    if cache_retention.KEY in plan:
        return Handoff(cache_retention.KEY, cache_retention.RELEASE, cache_retention.ACTOR,
                       reuse.CACHE_RETENTION_RECEIPT, reuse.LAYER_RECEIPT, reuse.LAYER_REVIEWED,
                       cache_retention.check)
    if layers.KEY in plan:
        return Handoff(layers.KEY, layers.RELEASE, layers.ACTOR, reuse.LAYER_RECEIPT,
                       reuse.INTERRUPTED_RETRY_RECEIPT, reuse.INTERRUPTED_RETRY_REVIEWED, layers.check)
    if interrupted.KEY in plan:
        return Handoff(interrupted.KEY, interrupted.RELEASE, interrupted.ACTOR, reuse.INTERRUPTED_RETRY_RECEIPT,
                       reuse.GRID_RECEIPT, reuse.GRID_REVIEWED, interrupted.check)
    if grid.KEY in plan:
        return Handoff(grid.KEY, grid.RELEASE, grid.ACTOR, reuse.GRID_RECEIPT,
                       reuse.FORK_RECEIPT, reuse.FORK_REVIEWED, grid.check)
    if forks.KEY in plan:
        return Handoff(forks.KEY, forks.RELEASE, forks.ACTOR, reuse.FORK_RECEIPT,
                       reuse.CLIENT_SHELL_RECEIPT, reuse.CLIENT_SHELL_REVIEWED, forks.check)
    if shell.KEY in plan:
        return Handoff(shell.KEY, shell.RELEASE, shell.ACTOR, reuse.CLIENT_SHELL_RECEIPT,
                       reuse.PATCH_RECEIPT, reuse.PATCH_REVIEWED, shell.check)
    if patch.KEY in plan:
        return Handoff(patch.KEY, patch.RELEASE, patch.ACTOR, reuse.PATCH_RECEIPT,
                       reuse.LOCAL_SHELL_RECEIPT, reuse.LOCAL_SHELL_REVIEWED, patch.check)
    if local_shell.KEY in plan:
        return Handoff(local_shell.KEY, local_shell.RELEASE, local_shell.ACTOR,
                       reuse.LOCAL_SHELL_RECEIPT, reuse.APPROVAL_IDS_RECEIPT,
                       reuse.APPROVAL_IDS_REVIEWED, local_shell.check)
    if approval_ids.KEY in plan:
        return Handoff(approval_ids.KEY, approval_ids.RELEASE, approval_ids.ACTOR,
                       reuse.APPROVAL_IDS_RECEIPT, reuse.COMPACT_RECEIPT, reuse.COMPACT_REVIEWED,
                       approval_ids.check)
    if compact_profiles.KEY in plan:
        return Handoff(compact_profiles.KEY, compact_profiles.RELEASE, compact_profiles.ACTOR,
                       reuse.COMPACT_RECEIPT, reuse.PARTS_RECEIPT, reuse.PARTS_REVIEWED,
                       compact_profiles.check)
    if parts_profiles.KEY in plan:
        return Handoff(parts_profiles.KEY, parts_profiles.RELEASE, parts_profiles.ACTOR,
                       reuse.PARTS_RECEIPT, reuse.NULL_HISTORY_RECEIPT, reuse.NULL_HISTORY_REVIEWED,
                       parts_profiles.check)
    if null_history_profiles.KEY in plan:
        return Handoff(null_history_profiles.KEY, null_history_profiles.RELEASE, null_history_profiles.ACTOR,
                       reuse.NULL_HISTORY_RECEIPT, reuse.TOOL_MAP_RECEIPT, reuse.TOOL_MAP_REVIEWED,
                       null_history_profiles.check)
    if tool_map_profiles.KEY in plan:
        return Handoff(tool_map_profiles.KEY, tool_map_profiles.RELEASE, tool_map_profiles.ACTOR,
                       reuse.TOOL_MAP_RECEIPT, reuse.REGION_RECEIPT, reuse.REGION_REVIEWED,
                       tool_map_profiles.check)
    if video_clip_profiles.REGION_KEY in plan:
        return Handoff(video_clip_profiles.REGION_KEY, video_clip_profiles.REGION_RELEASE,
                       video_clip_profiles.ACTOR, reuse.REGION_RECEIPT, video_clip_profiles.RECEIPT,
                       reuse.VIDEO_CLIP_REVIEWED, video_clip_profiles.check_regions)
    if video_clip_profiles.KEY in plan:
        return Handoff(video_clip_profiles.KEY, video_clip_profiles.RELEASE, video_clip_profiles.ACTOR,
                       video_clip_profiles.RECEIPT, failure_profiles.RECEIPT,
                       reuse.RESPONSE_FAILURE_REVIEWED, video_clip_profiles.check)
    if failure_profiles.KEY in plan:
        return Handoff(failure_profiles.KEY, failure_profiles.RELEASE,
                       failure_profiles.ACTOR, failure_profiles.RECEIPT,
                       eval_cancel_profiles.RECEIPT, reuse.EVAL_CANCEL_REVIEWED, failure_profiles.check)
    if eval_cancel_profiles.KEY in plan:
        return Handoff(eval_cancel_profiles.KEY, eval_cancel_profiles.RELEASE,
                       eval_cancel_profiles.ACTOR, eval_cancel_profiles.RECEIPT,
                       frame_profiles.RECEIPT, reuse.FRAME_REVIEWED, eval_cancel_profiles.check)
    if frame_profiles.KEY in plan:
        return Handoff(frame_profiles.KEY, frame_profiles.RELEASE, frame_profiles.ACTOR,
                       frame_profiles.RECEIPT, visual_profiles.RECEIPT,
                       reuse.VISUAL_ANSWER_REVIEWED, frame_profiles.check)
    if visual_profiles.KEY in plan:
        return Handoff(visual_profiles.KEY, visual_profiles.RELEASE, visual_profiles.ACTOR,
                       visual_profiles.RECEIPT, media_profiles.RECEIPT,
                       reuse.MEDIA_HANDOFF_REVIEWED, visual_profiles.check)
    if media_profiles.KEY in plan:
        return Handoff(media_profiles.KEY, media_profiles.RELEASE, media_profiles.ACTOR,
                       media_profiles.RECEIPT, reuse.SESSION_CONTROL_RECEIPT,
                       reuse.SESSION_CONTROL_REVIEWED, media_profiles.check)
    if session_controls.KEY in plan:
        structured = 'failed' in plan[session_controls.KEY]
        return Handoff(session_controls.KEY, session_controls.RELEASE,
                       session_controls.STRUCTURED_ACTOR if structured else session_controls.ACTOR,
                       session_controls.RECEIPT, reuse.CHATKIT_WIDGET_RECEIPT,
                       reuse.CHATKIT_WIDGET_REVIEWED, session_controls.check_structured if structured else session_controls.check)
    if widgets.KEY in plan:
        return Handoff(widgets.KEY, widgets.RELEASE, widgets.ACTOR, widgets.RECEIPT,
                       reuse.CHATKIT_IMAGE_RECEIPT, reuse.CHATKIT_IMAGE_REVIEWED, widgets.check)
    if images.KEY in plan:
        return Handoff(images.KEY, images.RELEASE, images.ACTOR, images.RECEIPT,
                       reuse.CHATKIT_WORKFLOW_RECEIPT, reuse.CHATKIT_WORKFLOW_REVIEWED, images.check)
    if workflows.KEY in plan:
        return Handoff(workflows.KEY, workflows.RELEASE, workflows.ACTOR, reuse.CHATKIT_WORKFLOW_RECEIPT,
                       reuse.CHATKIT_GENERATION_RECEIPT, reuse.CHATKIT_GENERATION_REVIEWED, workflows.check)
    if GENERATION_KEY in plan:
        return Handoff(GENERATION_KEY, GENERATION_RELEASE, GENERATION_ACTOR, reuse.CHATKIT_GENERATION_RECEIPT,
                       reuse.CHATKIT_BROWSER_RECEIPT, reuse.CHATKIT_BROWSER_REVIEWED, check_generation_result)
    if BROWSER_KEY in plan:
        return Handoff(BROWSER_KEY, BROWSER_RELEASE, BROWSER_ACTOR, reuse.CHATKIT_BROWSER_RECEIPT,
                       reuse.CHATKIT_ACTIONS_RECEIPT, reuse.CHATKIT_ACTIONS_REVIEWED, check_browser_result)
    return Handoff(KEY, RELEASE, ACTOR, RECEIPT, reuse.CHATKIT_RETRY_RECEIPT, reuse.CHATKIT_RETRY_REVIEWED,
                   check_result)


def verify(phase, plan, capabilities):
    spec = handoff(plan)
    prior_file = phase / 'previous-profile.json'
    prior = profile_record.read(prior_file)
    name, change = plan['name'], plan[spec.key]
    expected = dict(prior['capabilities'], protocol_source_sha256=change['protocol'])
    if spec.key == shell.KEY:
        expected['responses'] = reuse.client_shell_capability(expected['responses'])
    if spec.key == patch.KEY:
        expected['responses'] = reuse.client_patch_capability(expected['responses'])
    if spec.key == local_shell.KEY:
        expected['responses'] = reuse.local_shell_capability(expected['responses'])
    if spec.key == layers.KEY:
        expected['file_inputs'] = reuse.layer_file_inputs(expected['file_inputs'])
    if spec.key == grid.KEY:
        expected['file_inputs'] = reuse.track_grid_file_inputs(expected['file_inputs'])
    if spec.key == video_clip_profiles.REGION_KEY:
        expected['file_inputs'] = reuse.region_file_inputs(expected['file_inputs'])
    if spec.key == video_clip_profiles.KEY:
        expected['file_inputs'] = reuse.clipped_file_inputs(expected['file_inputs'])
    if spec.key in (visual_profiles.KEY, frame_profiles.KEY, tool_map_profiles.KEY, null_history_profiles.KEY):
        expected['template'] = dict(expected['template'],
                                    renderer_source_sha256=package.sha(ROOT / 'src/server/chat_template.cpp'))
    package.require(package.sha(prior_file) == change['previous'] == spec.reviewed[name]
                    and plan['selected_sha256'] == change['release'] == package.read(spec.release)['publication']['primary']
                    and prior['capacity'] == plan['capacity'] and package.same_json(expected, capabilities),
                    'unexpected change in release identity, capacity or runtime declarations')
    previous = package.read(phase.parent / 'primary' / spec.receipt) if name == 'light' else None
    row = package.read(phase / spec.receipt)
    spec.check(row, previous)
    if spec.key == node_sdk.KEY:
        node_sdk.verify_captures(phase/'node-sdk-wire', row)
    if spec.key == program_sdk.KEY:
        program_sdk.verify_captures(phase/'program-sdk-wire', row)
    if spec.key in windows.SUITES:
        suite = windows.SUITES[spec.key]
        windows.verify_captures(phase/suite.capture_directory, row, suite=suite)
    if spec.key == mcp_error.KEY:
        mcp_error.verify_captures(phase/'mcp-error-wire', row)
    if spec.key == cache_retention.KEY:
        cache_retention.verify_captures(phase/'cache-retention-wire', row)
    inherited = prior['business']['live']['evidence_sha256']
    package.require(COMMON <= inherited.keys() and spec.predecessor in inherited,
                    'missing reviewed predecessor evidence')
    return {**{k:v for k,v in inherited.items() if k not in COMMON}, spec.receipt: package.sha(phase / spec.receipt)}


def business(stage, capabilities):
    plan = stage.plan
    spec = handoff(plan)
    params = dict(base=f"https://127.0.0.1:{plan['public_port']}/v1",
                  key=stage.keys['alpha'], other=stage.keys['beta'], phase=plan['name'],
                  sdk=plan['sdk_directory'], model='qwen3.8-flash-next')
    sdk_handoffs = {node_sdk.KEY: (node_sdk, 'node-sdk-wire'),
                    program_sdk.KEY: (program_sdk, 'program-sdk-wire'),
                    mcp_error.KEY: (mcp_error, 'mcp-error-wire'),
                    cache_retention.KEY: (cache_retention, 'cache-retention-wire'),
                    **{key: (windows, suite.capture_directory)
                       for key, suite in windows.SUITES.items()}}
    if spec.key in sdk_handoffs:
        module, directory = sdk_handoffs[spec.key]
        settings = plan[spec.key]
        if spec.key == node_sdk.KEY:
            settings = settings['sdk_directories']
        elif spec.key not in windows.SUITES:
            settings = settings['interpreters']
        options = {'suite': windows.SUITES[spec.key]} if spec.key in windows.SUITES else {}
        params['certificate'] = plan['tls']['certificate']
        previous = (package.read(stage.out.parent/'primary'/spec.receipt)
                    if plan['name'] == 'light' else None)
        with (stage.out/'responses-sdk.stderr').open('xb') as errors:
            row = module.exercise(params, settings, errors,
                                  stage.out/directory, previous, **options)
        package.save(stage.out/spec.receipt, row)
        verify(stage.out, plan, capabilities)
        return
    if spec.key in (failure_profiles.KEY, video_clip_profiles.KEY, video_clip_profiles.REGION_KEY, tool_map_profiles.KEY, null_history_profiles.KEY,
                    parts_profiles.KEY, compact_profiles.KEY, approval_ids.KEY, local_shell.KEY, patch.KEY, shell.KEY, forks.KEY, grid.KEY, layers.KEY):
        settings = plan[spec.key]
        module = failure_profiles if spec.key == failure_profiles.KEY else video_clip_profiles
        wire = 'failure-wire' if spec.key == failure_profiles.KEY else 'video-clip-wire'
        if spec.key == tool_map_profiles.KEY:
            module, wire = tool_map_profiles, 'tool-map-wire'
        elif spec.key == layers.KEY:
            module, wire = layers, 'video-layer-wire'
        elif spec.key == grid.KEY:
            module, wire = grid, 'video-track-grid-wire'
        elif spec.key == forks.KEY:
            module, wire = forks, 'program-fork-wire'
        elif spec.key == shell.KEY:
            module, wire = shell, 'client-shell-wire'
        elif spec.key == patch.KEY:
            module, wire = patch, 'client-patch-wire'
        elif spec.key == local_shell.KEY:
            module, wire = local_shell, 'local-shell-wire'
        elif spec.key == approval_ids.KEY:
            module, wire = approval_ids, 'approval-identifiers-wire'
        elif spec.key == compact_profiles.KEY:
            module, wire = compact_profiles, 'compact-conversation-wire'
        elif spec.key == parts_profiles.KEY:
            module, wire = parts_profiles, 'stored-parts-wire'
        elif spec.key == null_history_profiles.KEY:
            module, wire = null_history_profiles, 'null-history-wire'
        params.update(settings.get('fixture', {}), certificate=plan['tls']['certificate'])
        previous = (package.read(stage.out.parent/'primary'/spec.receipt)
                    if plan['name'] == 'light' else None)
        with (stage.out/'responses-sdk.stderr').open('xb') as errors:
            extra = {'regions': True} if spec.key == video_clip_profiles.REGION_KEY else {}
            row = module.exercise(params, settings['interpreter'], errors, stage.out/wire, previous, **extra)
        package.save(stage.out/spec.receipt, row)
        verify(stage.out, plan, capabilities)
        return
    if spec.key == eval_cancel_profiles.KEY:
        params['certificate'] = plan['tls']['certificate']
        previous = (package.read(stage.out.parent / 'primary' / spec.receipt)
                    if plan['name'] == 'light' else None)
        with (stage.out / 'eval-cancel-sdk.stderr').open('xb') as errors:
            row = eval_cancel_profiles.exercise(params, plan[spec.key]['interpreters'], errors,
                                                previous, captures=stage.out / 'eval-wire')
        package.save(stage.out / spec.receipt, row)
        verify(stage.out, plan, capabilities)
        return
    if spec.key == interrupted.KEY:
        command = plan['command']
        params['interruptedRetry'] = dict(release=str(interrupted.RELEASE),
                                          capture=str(stage.out/'interrupted-retry-wire'),
                                          store=command[command.index('--object-store-dir') + 1])
    if spec.key == BROWSER_KEY:
        params['legacy_thread_snapshot'] = (
            plan['binary_sha256'] == package.read(BROWSER_PROOF)['runs']['02']['binary'])
    if spec.actor == frame_profiles.ACTOR:
        params.update(frame_profiles.sdk_parameters(stage))
    if spec.actor == visual_profiles.ACTOR:
        params.update(visual_profiles.sdk_parameters(stage))
    if spec.actor == media_profiles.ACTOR:
        params.update(media_profiles.sdk_parameters(stage))
    if spec.actor == session_controls.STRUCTURED_ACTOR:
        params['failed'] = plan[spec.key]['failed']
    if plan['name'] == 'light':
        params['previous'] = package.read(stage.out.parent / 'primary' / spec.receipt)
    with (stage.out / 'chatkit-actions-sdk.stderr').open('xb') as err:
        run = subprocess.run(['node', spec.actor], input=json.dumps(params), text=True,
                             stdout=subprocess.PIPE, stderr=err, timeout=150,
                             env=dict(os.environ, NODE_EXTRA_CA_CERTS=plan['tls']['certificate']))
    package.require(run.returncode == 0, 'ChatKit SDK failed; see chatkit-actions-sdk.stderr')
    package.save(stage.out / spec.receipt, json.loads(run.stdout))
    verify(stage.out, plan, capabilities)
