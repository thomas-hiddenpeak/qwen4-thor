"""Vary MCP request controls while leaving the recorded response bytes intact."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE.parent / 'serve-response-mcp-directory-20261215/replay.py'))


def cases():
    original = BASE['cases']()
    rows = {k: original[k] for k in ('direct', 'approval', 'approved', 'denied', 'lost-tool-receipt', 'complete')}
    choice = original['direct']['request']['tool_choice']
    assert choice == {'type': 'mcp', 'server_label': 'project', 'name': 'read_project_record'}
    assert original['approved']['request']['tool_choice'] == original['denied']['request']['tool_choice'] == 'none'
    assert json.loads(original['direct']['raw'])['output'][0]['tools'][0]['annotations']['readOnlyHint'] is True
    family = dict(type='mcp', server_label='project')
    wrong = dict(choice, name='read_private_record')
    other = dict(choice, server_label='other')

    def set_case(label, source='direct', *, selector=None, policy=None, caller=None):
        row = deepcopy(original[source])
        request = row['request']
        server, = request['tools']
        if selector is not None:
            request['tool_choice'] = selector
            # Keep the directory's allowed names independent of tool_choice.
            server.pop('allowed_tools', None)
        if policy is not None:
            server['require_approval'] = policy
        if caller is not None:
            server['allowed_callers'] = [caller]
        row['valid'] = '/' not in label
        rows[label] = row

    def allow(*items):
        return dict(type='allowed_tools', mode='auto', tools=list(items))

    read = dict(read_only=True, tool_names=[choice['name']])
    write = dict(read_only=False)
    set_case('family', selector=family)
    set_case('allow', selector=allow(choice))
    set_case('approval_family', 'approval', selector=allow(family))
    set_case('never_read', policy=dict(never=read))
    set_case('priority', 'approval', policy=dict(always=read, never=read))
    set_case('unmatched', 'approval', policy=dict(never=write))
    set_case('explicit', 'approval', policy='always')
    set_case('direct_caller', caller='direct')
    for mode, source in [('json', 'direct'), ('sse', 'complete'), ('suffix', 'resume'), ('recover', 'recover')]:
        set_case(mode + '/none', source, selector='none')
        set_case(mode + '/wrong_name', source, selector=wrong)
        set_case(mode + '/allow_other', source, selector=allow(other))
        set_case(mode + '/approval', source, policy='always')
    set_case('approval/disabled', 'approval', selector='none')
    set_case('approval/other', 'approval', selector=other)
    set_case('approval/never', 'approval', policy='never')
    set_case('approval/never_read', 'approval', policy=dict(never=read))
    set_case('json/unmatched', policy=dict(never=write))
    set_case('json/priority', policy=dict(always=read, never=read))
    set_case('json/other_filter', policy=dict(never=dict(tool_names=[wrong['name']])))
    set_case('json/allow_wrong_name', selector=allow(wrong))
    set_case('json/only_program', caller='programmatic')
    set_case('json/unknown_outcome', 'lost-tool-receipt', policy='always')
    default = deepcopy(original['direct'])
    del default['request']['tools'][0]['require_approval']
    rows['json/default'] = dict(default, valid=False)
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    data = runpy.run_path(str(BASE['DRIVER']))['capture'](json.loads(plan.read_bytes()), source, cases())
    with output.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    for sdk, report in data['results'].items():
        print(sdk, sum(v[0] for v in report.values()), 'of', len(report))
