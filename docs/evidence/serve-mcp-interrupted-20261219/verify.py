"""Check interrupted MCP calls and approvals with the prior SDK transports."""
import argparse
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-failed-messages-20261219'
DRIVERS = HERE.parent / 'serve-interrupted-call-20261219'
BASE = runpy.run_path(str(HERE.parent / 'serve-responses-progress-20261219/verify.py'))
MCP = runpy.run_path(str(HERE.parent / 'serve-mcp-approval-correlation-20261216/scenarios.py'))


def fixtures():
    original = MCP['rows']()
    cases = {}

    def add(name, body, source, prefix, output, *, status='failed', after=None,
            lookup=False, conflict=False, prior_reject=False, previous=0):
        assert name not in cases and (status != 'cancelled' or lookup)
        value = dict(source, status=status, output=output, completed_at=None,
                     error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                     incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
        frames = list(prefix)
        if not lookup:
            frames.append(dict(type='response.' + status, response=value))
        start = 0 if after is None else after + 1
        cases[name] = dict(body=dict(body, stream=True), rid=source['id'], status=status, after=after,
                           wire=BASE['wire'](frames[start:], start), saved=json.dumps(value) if lookup else None,
                           conflict=conflict, prior_reject=prior_reject, final=len(frames)-1,
                           previous=after if after is not None else previous)

    for action in ('approved', 'denied'):
        sample = original[action + '/sse/inline']
        body, source = sample['request'], json.loads(sample['saved'])
        frames, call = MCP['stream'](source)[:6], source['output'][0]
        error = call['error']
        changed = dict(call, error=dict(error, content=dict(error['content'], message='changed'))) if error else (
            dict(call, output='other'))
        for label, state, lookup, after in [
                ('failure', 'failed', False, None), ('short', 'incomplete', False, None),
                ('suffix', 'failed', False, 4), ('lookup', 'failed', True, None),
                ('cancel', 'cancelled', True, None), ('cancel-suffix', 'cancelled', True, 4)]:
            opts = dict(status=state, lookup=lookup, after=after)
            key = action + '-' + label
            add(key, body, source, frames, [call], **opts)
            for tag, output in [('receipt', [changed]), ('drop', []), ('id', [dict(call, id='other')]),
                                ('approval', [dict(call, approval_request_id='another')]),
                                ('arguments', [dict(call, arguments='{}')]),
                                ('duplicate', [call, dict(call, id='copy')])]:
                add(key + '-' + tag, body, source, frames, output, conflict=True,
                    prior_reject=state == 'cancelled' and tag not in ('receipt', 'duplicate'), **opts)

        add(action + '-not-started', body, source, frames[:1], [])
        add(action + '-open-lookup', body, source, frames[:2], [call], lookup=True)
        add(action + '-open-changed', body, source, frames[:2], [dict(call, name='other')], conflict=True)
        add(action + '-prefix-changed', body, source, frames[:4], [dict(call, arguments='{}')],
            lookup=True, after=2, conflict=True)
        add(action + '-terminal-changed', body, source, frames[:1], [dict(call, arguments='{}')], conflict=True)
        if error:
            add('legacy-denial', body, source, frames, [dict(call, error=json.dumps(error))], lookup=True)
            add('denied-but-executed', body, source, frames[:1],
                [dict(call, status='completed', error=None, output='done')], conflict=True)
            add('denied-but-calling', body, source, frames[:1],
                [dict(call, status='calling', error=None, output=None)], conflict=True)
            continue
        unknown = dict(type='mcp_tool_execution_error', content=dict(code='mcp_result_unknown'))
        add('unknown', body, source, frames[:4], [dict(call, status='failed', error=unknown, output=None)])
        fragment = call['arguments'][:4]
        item = dict(call, status='incomplete', output=None, arguments=fragment)
        delta = dict(type='response.mcp_call_arguments.delta', item_id=item['id'], output_index=0, delta=fragment)
        pending = [frames[0], dict(frames[1], item=dict(item, status='in_progress', arguments='')), frames[2], delta]
        add('no-result', body, source, pending, [item])
        add('no-result-done', body, source, pending + [dict(frames[5], item=item)], [item], status='incomplete')
        add('changed-fragment', body, source, pending, [dict(item, arguments='{')], conflict=True)
        add('partial-with-result', body, source, pending, [dict(item, output='done')], conflict=True)
        add('open-promoted', body, source, pending, [call], lookup=True, status='cancelled')

        prior = json.loads(sample['prior'])
        listing, proposal = prior['output']
        loc = dict(output_index=0, item_id=listing['id'])
        directory = [dict(type='response.created', response=dict(id=prior['id'])),
                     dict(type='response.output_item.added', output_index=0, item=dict(listing, tools=[])),
                     dict(type='response.mcp_list_tools.in_progress', **loc),
                     dict(type='response.mcp_list_tools.completed', **loc),
                     dict(type='response.output_item.done', output_index=0, item=listing)]
        proposal_events = directory + [dict(type='response.output_item.' + step, output_index=1, item=proposal)
                                       for step in ('added', 'done')]
        initial = sample['initial']
        add('directory', initial, prior, directory, [listing])
        altered = deepcopy(listing)
        altered['tools'][0]['description'] = 'changed'
        add('changed-directory', initial, prior, directory, [altered], conflict=True)
        add('interrupted-listing', initial, prior, directory[:3],
            [dict(listing, tools=[], error='MCP listing interrupted')])
        add('proposal', initial, prior, proposal_events, [listing, proposal])
        add('changed-proposal', initial, prior, proposal_events, [listing, dict(proposal, arguments='{}')],
            conflict=True)
        direct = dict(initial, tools=[dict(t, require_approval='never') for t in initial['tools']])
        fresh = dict(item, approval_request_id=None)
        direct_events = directory + [
            dict(type='response.output_item.added', output_index=1,
                 item=dict(fresh, status='in_progress', arguments='')),
            dict(type='response.mcp_call.in_progress', output_index=1, item_id=fresh['id']),
            dict(delta, output_index=1),
            dict(type='response.output_item.done', output_index=1, item=fresh)]
        add('fresh-fragment', direct, prior, direct_events, [listing, fresh], status='incomplete')
        add('fresh-disallowed', initial, prior, direct_events, [listing, fresh], status='incomplete', conflict=True)
        denial = dict(type='mcp_tool_execution_error', content=dict(code='mcp_approval_denied'))
        refused = dict(call, status='failed', output=None, error=denial)
        add('denial-no-id', direct, prior, directory, [listing, dict(refused, approval_request_id=None)],
            lookup=True, conflict=True)
        add('denial-hidden-history', {}, source, frames[:1], [refused], lookup=True)
        # A program owns the selection only while that program is open.
        direct_call = dict(call, approval_request_id=None)
        program = dict(type='program', id='p', call_id='parent', code='pass', fingerprint='fp')
        end = dict(type='program_output', id='po', call_id='parent', result='ok', status='completed')
        module = dict(type='programmatic_tool_calling')
        child = [listing, program, direct_call]

        def configuration(caller='programmatic', approval='never'):
            tools = [dict(t, allowed_callers=[caller], require_approval=approval) for t in initial['tools']]
            return (dict(initial, tools=tools + [module], tool_choice=module),
                    dict(prior, tools=tools + [module], tool_choice=module))

        enabled, echoed = configuration()
        add('program-child', enabled, echoed, directory, child, lookup=True)
        add('stricter-proposal', enabled, echoed, directory, [listing, program, proposal], lookup=True)
        for state in ('failed', 'incomplete', 'cancelled'):
            opts = dict(status=state, lookup=True, conflict=True)
            add('undeclared-' + state, initial, prior, directory, child, **opts)
            add('malformed-' + state, enabled, echoed, directory,
                [listing, dict(type='program', call_id=''), direct_call], **opts)
            add('closed-' + state, enabled, echoed, directory,
                [listing, program, end, dict(program, id='again'), direct_call], **opts)
            add('id-clash-' + state, initial, prior, directory,
                [listing, proposal, dict(type='message', id=proposal['id'], role='assistant',
                                        status='completed', content=[])], **opts)
            add('wrong-caller-' + state, *configuration('direct'), directory, child, **opts)
            add('needs-approval-' + state, *configuration(approval='always'), directory, child, **opts)
        def visible(index, item):
            return [dict(type='response.output_item.' + step, output_index=index, item=item)
                    for step in ('added', 'done')]

        # A missing end would turn a direct selection into a program child.
        # An omitted start would make a program-only selection look direct.
        started = directory + visible(1, program)
        ended = started + visible(2, end)
        marker = dict(type='message', id='q', role='assistant', status='completed', content=[])
        for state in ('failed', 'incomplete', 'cancelled'):
            opts = dict(status=state, lookup=True, conflict=True, prior_reject=state == 'cancelled')
            add('erased-end-' + state, enabled, echoed, ended,
                [listing, program, marker, direct_call], **opts)
            allow_direct = dict(direct, tools=direct['tools'] + [module], tool_choice='auto')
            returned = dict(prior, tools=allow_direct['tools'], tool_choice='auto')
            add('erased-start-' + state, allow_direct, returned, started, [listing, marker, direct_call], **opts)
        # RunMcp can publish a direct proposal while a program waits for a local function.
        local = dict(type='function', name='local', allowed_callers=['programmatic'])
        waiting = dict(type='function_call', name='local', id='fc', call_id='child', arguments='{}',
                       status='completed', caller=dict(type='program', caller_id='parent'))
        tools = [dict(t, allowed_callers=['direct'], require_approval='always') for t in initial['tools']]
        tools += [module, local]
        for parallel in (True, False):
            body = dict(initial, tools=tools, tool_choice='auto', parallel_tool_calls=parallel, max_tool_calls=4)
            reply = dict(prior, tools=tools, tool_choice='auto', parallel_tool_calls=parallel, max_tool_calls=4)
            for status in ('failed', 'incomplete', 'cancelled'):
                add(f'parallel-proposal-{parallel}-{status}', body, reply, directory,
                    [listing, program, waiting, proposal], status=status, lookup=True, conflict=not parallel)
    runpy.run_path(str(HERE / 'hosted.py'))['append'](add, BASE)
    return cases


def collect(sdk, directory):
    data = json.dumps(fixtures())
    result = {}
    for version, stage in (('old', PRIOR), ('new', HERE)):
        root = directory / version
        proof = json.loads((stage / 'readback.json').read_bytes())
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest
                   for p, digest in proof['files'].items())
        result[version] = {}
        for tag in BASE['TAGS']:
            cmd = ([sdk[tag], '-IB', DRIVERS / 'read.py', root] if tag.startswith('python-')
                   else ['node', DRIVERS / 'read.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, text=True, input=data, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(f'{tag} {version}: {run.stderr}')
            row = json.loads(run.stdout)
            assert row.pop('tag') == tag
            result[version][tag] = row
    return result


def verify(result):
    old, new = [json.loads((d / 'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert old['final_archive_sha256'] == new['previous_archive_sha256']
    assert old['files'].keys() == new['files'].keys()
    changed = {p for p, digest in new['files'].items() if digest != old['files'][p]}
    assert changed == set(new['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    cases = fixtures()
    assert set(result) == {'old', 'new'}
    for version, clients in result.items():
        assert set(clients) == set(BASE['TAGS'])
        for tag, modes in clients.items():
            assert set(modes) == ({'sync', 'asynchronous'} if tag.startswith('python-') else {'node'})
            for mode, rows in modes.items():
                assert rows.keys() == cases.keys()
                for name, case in cases.items():
                    reject = case['conflict' if version == 'new' else 'prior_reject']
                    end = not reject and not case['saved']
                    expected = dict(reads=[True, False] if case['saved'] else [True], calls=[],
                                    state='rejected' if reject else case['status'], terminal=end,
                                    sequence=case['final' if end else 'previous'])
                    assert rows[name] == expected, (version, tag, mode, name, rows[name], expected)
    rejected = sum(c['conflict'] for c in cases.values()) * 10
    previous = sum(c['prior_reject'] for c in cases.values()) * 10
    reads = sum(bool(c['saved']) for c in cases.values()) * 10
    print(f'{len(cases)*10} pairs, {rejected-previous} corrected, {previous} kept rejected, '
          f'{len(cases)*10-rejected} valid, {reads} additional reads per version')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.sdk:
        observations = collect(json.loads(args.sdk.read_bytes()), args.directory)
        args.output.write_text(json.dumps(observations, separators=(',', ':')) + '\n')
    else:
        observations = json.loads(gzip.decompress((HERE / 'observation.json.gz').read_bytes()))
    verify(observations)
