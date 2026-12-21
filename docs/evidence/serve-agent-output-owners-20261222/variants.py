"""Mutate only fields visible to the application on replay of native messages."""
from copy import deepcopy
from pathlib import Path
import sys
import json

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'serve-agent-result-readers-20261216'))
from cases import cases as prior_cases


def matrix():
    rows = prior_cases()
    for view in ('ordinary', 'include'):
        for path in ('json', 'stream', 'resume', 'fallback'):
            base = rows[view + '-' + path]

            def variant(name, valid=False):
                key = '/'.join((view, path, name))
                assert key not in rows
                rows[key] = dict(deepcopy(base), valid=valid)
                return rows[key]

            def output(row):
                if path in ('json', 'fallback'):
                    return row['response']['output']
                return row['events'][-1]['response']['output']

            for index, item in ((0, 'call'), (1, 'result'), (3, 'child')):
                output(variant(item + '-owner'))[index]['agent']['id'] = 'other'
                if index != 3:
                    output(variant(item + '-extra'))[index]['unrelated'] = True
                    output(variant(item + '-status'))[index]['status'] = None
                    output(variant(item + '-null-owner'))[index]['agent'] = None
            output(variant('answer-owner'))[-1]['agent'] = dict(agent_name='root', id=None)
            # Keep all copies identical, so a comparison alone cannot catch this.
            for name, identifier in (('limit', 'é' * 128), ('over', 'é' * 128 + 'a')):
                row = variant(name, name == 'limit')
                for i in (0, 1):
                    output(row)[i]['call_id'] = identifier
                for e in row['events'] or []:
                    if e['sequence_number'] in (2, 3, 4, 5):
                        e['item']['call_id'] = identifier
            if path == 'json':
                continue
            for seq in (2, 5, 8, 10, 12, 13, 14, 15):
                def event(name):
                    row = variant('event-' + str(seq) + '-' + name)
                    return next(e for e in row['events'] if e['sequence_number'] == seq)

                event('owner')['agent']['id'] = None
                if seq not in (10, 12):
                    event('item')['item']['agent']['extra'] = False
                if seq in (2, 5, 14, 15):
                    event('status')['item']['status'] = None
    # Keep each GET and final event consistent. Interrupted generation may
    # end before the executor can emit a result, including during wait_agent.
    for state in ('failed', 'incomplete', 'cancelled'):
        for path in ('json', 'fallback', 'stream', 'resume'):
            if state == 'cancelled' and path in ('stream', 'resume'):
                continue  # Cancellation is a stored state, not an SSE event.
            changes = ['pair', 'id', 'answer', 'owner', 'action', 'error']
            if path in ('json', 'fallback'):
                changes.extend(['open', 'bad-json', 'orphan', 'duplicate', 'again'])
            for change in changes:
                row = deepcopy(rows['ordinary-' + path])
                row['valid'] = change in ('pair', 'open')
                resource = row['response']
                resource.update(status=state, completed_at=None)
                if state == 'failed':
                    resource['error'] = dict(code='server_error', message='execution stopped')
                if state == 'incomplete':
                    resource['incomplete_details'] = dict(reason='max_output_tokens')
                items = resource['output']
                receipt = items[4]
                part = receipt['output'][0]
                if change == 'id':
                    receipt['call_id'] = 'other'
                elif change == 'answer':
                    part['text'] = part['text'].replace('"37"', '"88"')
                elif change == 'owner':
                    receipt['agent']['agent_name'] = 'root/other'
                elif change == 'action':
                    receipt['action'] = 'send_message'
                elif change == 'error':
                    part['text'] = '{"error":"tool_call_budget_exhausted"}'
                elif change in ('open', 'bad-json'):
                    del items[3:]
                    if change == 'bad-json':
                        items[-1]['arguments'] = '{'
                elif change == 'orphan':
                    del items[2]
                elif change in ('duplicate', 'again'):
                    items.insert(5, dict(items[2 if change == 'duplicate' else 4], id='another'))
                if path == 'fallback':
                    row['events'] = row['events'][:2]
                elif path in ('stream', 'resume'):
                    for event in row['events']:
                        if event['sequence_number'] in (14, 15):
                            event.update(item=deepcopy(receipt), agent=deepcopy(receipt['agent']))
                    row['events'][-1].update(type='response.' + state, response=deepcopy(resource))
                rows['/'.join((state, path, change))] = row
    # Minimal stored projections may contain a historical wait without a
    # preceding spawn. A visible but unusable child cannot count as absent.
    for state in ('completed', 'incomplete', 'failed', 'cancelled'):
        for change in ('one', 'prior', 'parent', 'refusal', 'split', 'deep', 'deeper', 'empty',
                       'stale', 'unknown', 'mixed', 'role', 'queued', 'closed', 'before', 'no-run'):
            row = deepcopy(rows['ordinary-json'])
            row['request'] = dict(input='delegate', multi_agent=dict(enabled=True))
            row['valid'] = change in ('one', 'prior', 'parent', 'refusal', 'deep', 'deeper', 'before', 'no-run')
            call, child, result = row['response']['output'][2:5]
            items = [call, child, result]
            part, = child['content']
            split = [dict(part, text=letter) for letter in '37']
            if change == 'prior':
                items.remove(child)
            elif change in ('before', 'no-run'):
                items = [call, result] if change == 'no-run' else [child, call, result]
                result['output'][0]['text'] = '{"error":"tool_call_budget_exhausted"}'
            elif change in ('queued', 'closed'):
                result['output'][0]['text'] = json.dumps(dict(
                    agent_name='root/reader', parent='root', status=change))
            elif change == 'parent':
                items.append(dict(child, agent=dict(agent_name='root'), id='msg_parent', content=split))
            elif change == 'refusal':
                child['content'] = [dict(type='refusal', refusal='37')]
            elif change in ('deep', 'deeper'):
                owner = 'root' + ('/' + 'a' * 64) * (15 if change == 'deep' else 16)
                target = owner + '/' + 'b' * 64
                child['agent']['agent_name'] = target
                call['agent']['agent_name'] = result['agent']['agent_name'] = owner
                call['arguments'] = json.dumps(dict(target=target))
                result['output'][0]['text'] = json.dumps(
                    dict(agent_name=target, parent=owner, status='completed', output='37'))
            elif change in ('split', 'empty'):
                result_part = result['output'][0]
                result_part['text'] = result_part['text'].replace('"37"', '"88"')
                child['content'] = split if change == 'split' else []
            elif change == 'stale':
                items.insert(2, dict(child, id='msg_later', content=[]))
            elif change == 'unknown':
                part['type'] = 'unknown'
            elif change == 'mixed':
                part['refusal'] = '88'
            elif change == 'role':
                child['role'] = 'user'
            row['response'] = dict(object='response', id=row['response']['id'], status=state, output=items)
            rows['minimal/' + state + '/' + change] = row
    return rows
