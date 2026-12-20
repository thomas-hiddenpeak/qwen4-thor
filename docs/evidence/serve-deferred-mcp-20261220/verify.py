"""Check deferred MCP activations against native search and project approval records."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DRIVER = HERE.parent/'serve-shell-receipt-ownership-20261220'
PREVIOUS = HERE.parent/'serve-mcp-declaration-20261220'
SOURCE = runpy.run_path(str(HERE.parent/'serve-mcp-approval-correlation-20261216/scenarios.py'))
SEARCH = runpy.run_path(str(HERE.parent/'serve-discovery-bindings-20261216/replay.py'))
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def frames(response):
    initial = dict(response, output=[], status='in_progress', usage=None, error=None, incomplete_details=None,
                   completed_at=None)
    events = [dict(type='response.created', response=initial)]
    for index, item in enumerate(response['output']):
        start = item
        if item['type'] == 'tool_search_call':
            start = dict(item, status='in_progress', arguments={})
        elif item['type'] == 'mcp_list_tools':
            start = dict(item, tools=[])
        events.append(dict(type='response.output_item.added', item=start, output_index=index))
        if item['type'] == 'mcp_list_tools':
            for phase in ('in_progress', 'completed'):
                events.append(dict(type='response.mcp_list_tools.' + phase, item_id=item['id'], output_index=index))
        events.append(dict(type='response.output_item.done', item=item, output_index=index))
    events.append(dict(type='response.' + response['status'], response=response))
    for index, event in enumerate(events):
        event['sequence_number'] = index
    return events


def add_switches(add, server, directory, proposal, prefix):
    name = proposal['name']
    for change, patch in [('address', dict(server_url='https://old.invalid/')),
                          ('policy', dict(require_approval='always')),
                          ('filter', dict(allowed_tools=['earlier_read']))]:
        prior = dict(server, **patch)
        entry = dict(type='additional_tools', role='developer', tools=[prior])
        old_name = 'earlier_read' if change == 'filter' else name
        listing = dict(directory, id='before', tools=[dict(directory['tools'][0], name=old_name)])
        old_ask = dict(proposal, name=old_name)
        for parallel in (False, True):
            root = change + ('-parallel-' if parallel else '-serial-')
            kwargs = dict(history=[entry], parallel=parallel)
            add(root+'refresh', [listing, *prefix, directory, proposal], old=change != 'filter', **kwargs)
            add(root+'old', [listing, *prefix, old_ask], valid=parallel, **kwargs)
            add('opaque-'+root+'old', [listing, *prefix, old_ask], valid=parallel, opaque=True, **kwargs)
            if change == 'filter':
                add('opaque-'+root+'new', [listing, *prefix, proposal], valid=False, old=False, opaque=True, **kwargs)
                add(root+'new', [listing, *prefix, proposal], valid=False, old=False, **kwargs)

    # An unchanged binding reuses a previously listed directory, including a second search.
    loaded = dict(type='additional_tools', role='developer', tools=[server])
    repeated = [dict(prefix[0], id='search2'), dict(prefix[1], id='result2')]
    add('unchanged', [directory, *prefix, *repeated, proposal], history=[loaded])
    prior = dict(loaded, tools=[dict(server, server_url='https://old.invalid/mcp')])
    add('next-iteration', [directory, *prefix, *repeated, proposal], history=[prior], parallel=True, valid=False)
    add('prior-catalog', [*prefix, proposal], history=[prior, directory], valid=False)


def fixtures():
    # Reuse the server's search path and slot, substituting the project's MCP declaration.
    original = SOURCE['rows']()['approved/json/ok']
    prior = json.loads(original['prior'])
    sample = SEARCH['samples']()['json']
    call, returned = sample['resource']['output'][:2]
    directory, proposal = prior['output']
    server = dict(original['initial']['tools'][0], defer_loading=True, server_url='https://q4t.invalid/mcp')
    assert call['arguments']['paths'] == [server['server_label']] == [directory['server_label']]
    search = dict(returned, tools=[server])
    tail = [directory, proposal]
    prefix = [call, search]
    loaded = dict(type='additional_tools', role='developer', tools=[server])
    shadow = dict(loaded, tools=[dict(server, allowed_tools=['other'])])
    rows = {}

    def add(label, output, *, valid=True, old=True, history=None, opaque=False, parallel=False):
        body = dict(original['initial'], tool_choice='auto', max_tool_calls=8, parallel_tool_calls=parallel,
                    tools=[sample['request']['tools'][0], server])
        body.pop('text')
        resource = dict(prior, output=output, tool_choice='auto', max_tool_calls=8,
                        parallel_tool_calls=parallel, tools=body['tools'])
        if history is not None:
            body['input'] = history
        if opaque:
            body['previous_response_id'] = resource['previous_response_id'] = 'resp_prior'
        for status in ('completed', 'failed', 'incomplete', 'cancelled'):
            reply = dict(resource, status=status, background=status == 'cancelled')
            if status != 'completed':
                reply.update(completed_at=None)
            if status == 'failed':
                reply['error'] = dict(code='server_error', message='fixture')
            if status == 'incomplete':
                reply['incomplete_details'] = dict(reason='max_output_tokens')
            events = frames(reply)
            for mode in ('get', 'lookup', 'stream', 'numeric'):
                if status == 'cancelled' and mode in ('stream', 'numeric'):
                    continue
                stream = {'get': [], 'lookup': events[:2], 'stream': events, 'numeric': events[1:]}[mode]
                wire = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in stream)
                key = '/'.join((status, label, mode))
                rows[key] = dict(body=dict(body, background=reply['background'], stream=mode != 'get'), rid=reply['id'],
                                 saved=json.dumps(reply), wire=wire, mode=mode,
                                 after=0 if mode == 'numeric' else None, beta=mode == 'numeric',
                                 last=len(events)-1, old=status if old else 'rejected',
                                 new=status if valid else 'rejected')

    add('found', prefix + tail)
    add('again', prefix + [dict(call, id='c2'), dict(search, id='s2')] + tail)
    add('history', tail, history=prefix)
    add('added', tail, history=[loaded])
    add('opaque', tail, opaque=True)
    add('restored', prefix + tail, history=[shadow], old=False)
    add('missing', tail, valid=False)
    add('late', [directory] + prefix + [proposal], valid=False)
    add('other-path', [dict(call, arguments=dict(paths=['elsewhere'])), dict(search, tools=[])] + tail, valid=False)
    add('unfinished-history', tail, history=[call, dict(search, status='incomplete')], valid=False)
    add('prior-only', [proposal], history=[directory], valid=False)
    for key, patch in [('target', dict(server_url='https://other.invalid/')),
                       ('description', dict(server_description='other')),
                       ('credential', dict(headers={'x-test': 'fixture'})),
                       ('approval', dict(require_approval='never'))]:
        add(key, [call, dict(search, tools=[dict(server, **patch)])] + tail, valid=False, old=key != 'approval')
    removed = {k:v for k,v in server.items() if k != 'server_url'}
    add('removed-target', [call, dict(search, tools=[removed])] + tail, valid=False)
    add('foreign', prefix + [dict(directory, server_label='other'), proposal], valid=False, old=False)
    add_switches(add, server, directory, proposal, prefix)
    return rows


def collect(work, sdk, rows, pins):
    for side, receipt in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((work/side/path).read_bytes()).hexdigest() == digest
    payload = json.dumps(rows).encode()

    def run(pair):
        side, tag = pair
        cmd = ([sdk[tag], '-IBWignore', DRIVER/'read.py', work/side] if tag.startswith('python-')
               else ['node', DRIVER/'read.mjs', work/side, sdk[tag]])
        result = json.loads(subprocess.run(cmd, input=payload, stdout=subprocess.PIPE,
                                           check=True, timeout=90).stdout)
        assert result.pop('tag') == tag
        return side, tag, result

    values = dict(old={}, new={})
    with ThreadPoolExecutor(3) as pool:
        for side, tag, clients in pool.map(run, [(s, t) for s in pins for t in TAGS]):
            values[side][tag] = clients
    path = work/'observations.json.gz'
    path.write_bytes(gzip.compress(json.dumps(values, separators=(',', ':')).encode(), mtime=0))
    return path


def check(records, rows):
    assert set(records) == {'old', 'new'}
    counts = dict(positive=0, stopped=0, restored=0, preserved=0)
    for version, versions in records.items():
        assert set(versions) == set(TAGS)
        for tag, clients in versions.items():
            assert set(clients) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
            for client, cases in clients.items():
                assert cases.keys() == rows.keys()
                for key, observed in cases.items():
                    c = rows[key]
                    path = c['mode']
                    state = c[version]
                    terminal = path in ('numeric', 'stream') and state != 'rejected'
                    position = None if path == 'get' else 0
                    reads = [True, False] if path == 'lookup' else [path != 'get']
                    expected = [reads, state, terminal, c['last'] if terminal else position]
                    assert observed == expected, (version, tag, client, key, observed, expected)
                    if version == 'new':
                        if c['new'] != c['old']:
                            counts['stopped' if state == 'rejected' else 'restored'] += 1
                        else:
                            counts['preserved' if state == 'rejected' else 'positive'] += 1
    assert len(rows) == 588
    assert counts == dict(positive=2240, stopped=2380, restored=420, preserved=840)
    return counts


def main():
    def load(path):
        return json.loads(path.read_bytes())

    pins = dict(old=load(PREVIOUS/'readback.json'), new=load(HERE/'readback.json'))
    assert pins['new']['previous_archive_sha256'] == pins['old']['final_archive_sha256']
    old, new = (p['files'] for p in pins.values())
    assert len(old) == 8 and old.keys() == new.keys()
    assert sorted(k for k in old if old[k] != new[k]) == pins['new']['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    for path, digest in new.items():
        assert sha256((HERE.parents[2]/path).read_bytes()).hexdigest() == digest
    rows = fixtures()
    path = HERE/'observations.json.gz'
    if len(sys.argv) == 3:
        work, sdk = map(Path, sys.argv[1:])
        path = collect(work, load(sdk), rows, pins)
    print(len(rows), check(json.loads(gzip.decompress(path.read_bytes())), rows))


if __name__ == '__main__':
    main()
