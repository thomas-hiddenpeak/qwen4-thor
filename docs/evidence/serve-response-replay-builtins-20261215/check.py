"""Exercise only the persisted read path. No tools or network are invoked."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import corpus


def digest(text):
    return sha256(text.encode()).hexdigest()


def records():
    originals = {}
    for name, events, source, body, wire in corpus.cases():
        if name.endswith('-cancel-prefix'):
            # These are partial live captures, not the saved cancellation journal.
            continue
        assert body and [e['sequence_number'] for e in events] == list(range(len(events)))
        originals[name] = dict(events=events, response=body, request={'stream': True}, history=[])
        yield name, originals[name], dict(original=digest(wire), resource=source)

    mutations = [
        ('mcp-name', 'mcp-native-tunnel', 'output_item.added', 'mcp_call', 'name', 'other'),
        ('mcp-server', 'mcp-native-tunnel', 'output_item.added', 'mcp_list_tools', 'server_label', 'other'),
        ('mcp-list', 'mcp-native-tunnel', 'output_item.added', 'mcp_list_tools', 'tools', [{}]),
        ('mcp-progress', 'mcp-native-tunnel', 'mcp_call.in_progress', None, 'item_id', 'mcp_other'),
        ('mcp-delta', 'mcp-native-tunnel', 'mcp_call_arguments.delta', None, 'delta', '{}'),
        ('mcp-arguments', 'mcp-native-tunnel', 'mcp_call_arguments.done', None, 'arguments', '{}'),
        ('mcp-outcome', 'mcp-native-tunnel', 'mcp_call.completed', None, 'type', 'response.mcp_call.failed'),
        ('mcp-absent', 'mcp-native-tunnel', 'mcp_call_arguments.done', None, None, None),
        ('python-container', 'python-replay', 'output_item.added', 'code_interpreter_call', 'container_id', 'cntr_other'),
        ('python-delta', 'python-replay', 'code_interpreter_call_code.delta', None, 'delta', 'pass'),
        ('python-code', 'python-replay', 'code_interpreter_call_code.done', None, 'code', 'pass'),
        ('python-phase', 'python-replay', 'code_interpreter_call.interpreting', None, None, None),
        ('python-index', 'python-resume', 'code_interpreter_call.completed', None, 'output_index', 1),
        ('python-hidden', 'python-replay', 'output_item.done', 'code_interpreter_call', 'outputs', []),
        ('program-change', 'shell-replay', 'output_item.added', 'program', 'idempotency_key', 'other'),
        ('shell-identity', 'shell-replay', 'output_item.added', 'shell_call', 'call_id', 'call_other'),
        ('shell-index', 'shell-replay', 'shell_call_command.delta', None, 'command_index', 1),
        ('shell-delta', 'shell-cancel-replay', 'shell_call_command.delta', None, 'delta', 'other'),
        ('shell-command', 'shell-replay', 'shell_call_command.done', None, 'command', 'other'),
        ('shell-finish', 'shell-replay', 'shell_call_command.done', None, None, None),
        ('shell-result', 'shell-replay', 'shell_call_output_content.done', None, 'output', []),
        ('shell-wrong-id', 'shell-cancel-replay', 'shell_call_output_content.delta', None, 'item_id', 'sho_other'),
        ('shell-channel', 'shell-replay', 'shell_call_output_content.delta', None, 'delta', {'stderr':'other'}),
        ('file-query', 'file-hidden', 'output_item.added', 'file_search_call', 'queries', ['other']),
        ('file-phase', 'file-hidden', 'file_search_call.searching', None, None, None),
        ('web-action', 'web-offline', 'output_item.added', 'web_search_call', 'action', {'type':'search','query':'other'}),
        ('web-identity', 'web-offline', 'web_search_call.completed', None, 'item_id', 'ws_other'),
        ('discovery', 'discovery-server-custom', 'output_item.added', 'tool_search_call', 'execution', 'client'),
        ('discovery-results', 'discovery-server-custom', 'output_item.added', 'tool_search_output', 'tools', []),
    ]
    for name, source, event, item, field, value in mutations:
        record = copy.deepcopy(originals[source])
        events = record['events']
        target = next(e for e in events if e['type'] == 'response.' + event
                      and (not item or e['item']['type'] == item))
        index = target['sequence_number']
        if field:
            part = target['item'] if item else target
            assert part.get(field) != value, name
            part[field] = value
        else:
            del events[index]
            for i, e in enumerate(events):
                e['sequence_number'] = i
        yield name, record, dict(source=source, changed=index)


def inspect(record, views):
    last = len(record['events']) - 1
    snapshot = record['response']
    result = {}
    assert list(views) == ['get', 'full', 'include', 'last', 'empty', 'foreign']
    for mode, view in views.items():
        status = view['http']
        result[mode] = status
        if mode == 'foreign':
            assert status == 404 and not view['wire'] and not view['terminal']
        elif mode == 'get':
            assert status == 200 and not view['wire']
            assert view['value']['id'] == snapshot['id'] and view['value']['status'] == snapshot['status']
        elif status == 503:
            assert view['code'] == 'response_state_invalid'
            assert view['cursor'] == {'last': last-1, 'empty': last}.get(mode, -1)
            assert not view['wire'] and not view['terminal']
        else:
            assert status == 200 and view['terminal'] and view['cursor'] == last
            if mode != 'include':
                assert view['value'] == views['get']['value']
            wire = view['wire']
            if mode == 'last':
                assert views['full']['wire'].endswith(wire) and wire
            if mode == 'empty':
                assert not wire
            rows = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
            start = {'last': last, 'empty': last+1}.get(mode, 0)
            assert [row['sequence_number'] for row in rows] == list(range(start, last + 1))
            assert [row['type'] for row in rows] == [e['type'] for e in record['events'][start:]]
            if rows and snapshot['status'] == 'completed':
                assert rows[-1]['response'] == view['value']
            if mode in ('full', 'include'):
                result[mode + '_wire'] = digest(wire)
                assert not any('obfuscation' in row for row in rows)
                for e in rows:
                    if e['type'] == 'response.output_item.done':
                        assert e['item'] == view['value']['output'][e['output_index']]
    return result


def run(program):
    results = {}
    items = list(records())
    data = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for _, r, _ in items)
    with tempfile.TemporaryDirectory(dir=program.parent) as tmp:
        output = subprocess.check_output([program, Path(tmp)/'objects'], input=data.encode(), timeout=60)
    it = iter(output.decode().split('\n')[:-1])
    for name, record, origin in items:
        batch = [json.loads(next(it)) for _ in range(6)]
        try:
            got = inspect(record, {row['view']: row for row in batch})
        except Exception:
            print(name, [(x['http'], x['code']) for x in batch])
            raise
        results[name] = dict(**origin, count=len(record['events']), **got)
    assert next(it, None) is None
    return results


if __name__ == '__main__':
    binary = Path(sys.argv[1]).resolve()
    results = run(binary)
    expected = lambda r: 200 if 'original' in r else 503
    misses = [n for n, r in results.items() if any(r[k] != expected(r) for k in ['full','include','last','empty'])]
    print(len(results), 'records;', len(misses), 'mismatches', misses)
    binary.with_suffix('.json').write_text(json.dumps(results, indent=2) + '\n')
    sys.exit(bool(misses))
