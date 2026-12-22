"""Keep the recorded project call and answer. Vary this turn's declarations only."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
DRIVER = HERE.parent/'serve-chat-stored-turn-wire-20261221'


def rows():
    prior = runpy.run_path(str(DRIVER/'cases.py'))['fixtures']()
    # The saved input contains a completed legacy lookup and an empty modern
    # list. This turn's real read_release call still uses modern IDs.
    turn = prior['legacy-2-2-2']
    answer = prior['frames']
    result = {}
    fn = dict(type='function', function=dict(name='read_release'))
    rich = turn['request']['tools'][0]
    wide = dict(type='function', function=dict(name='查资料'))
    custom = dict(type='custom', custom=dict(name='lookup'))

    def subset(*tools, mode='auto', **extra):
        return dict(type='allowed_tools', allowed_tools=dict(tools=list(tools), mode=mode, **extra))

    def case(key, valid, *, source=turn, **controls):
        row = deepcopy(source)
        for k in ('functions', 'function_call', 'tools', 'tool_choice', 'parallel_tool_calls', 'response_format'):
            row['request'].pop(k, None)
        row['request'].update(controls)
        row['verdict'] = 'ok' if valid else 'invalid'
        result[key] = row

    case('omitted', True, tools=[rich])
    case('auto', True, tools=[rich, wide], tool_choice='auto')
    case('named', True, tools=[rich], tool_choice=fn)
    case('allowed', True, tools=[rich, custom], tool_choice=subset(fn, mode='required'))
    case('legacy-parallel', True, functions=[rich['function']], tools=None, tool_choice=None,
         parallel_tool_calls=True)
    case('legacy-null', True, source=answer, functions=[rich['function']], tool_choice=None)
    case('modern-null-aliases', True, functions=None, function_call=None, tools=[rich])
    case('empty-list', True, source=answer, tools=[wide], tool_choice=subset())
    case('none', True, source=answer, tools=[wide], tool_choice='none')
    case('strict-null', True, tools=[dict(fn, function=dict(fn['function'], strict=None))])
    case('custom-text', True, tools=[rich, dict(custom, custom=dict(name='other', format=dict(type='text')))])
    grammar = dict(type='grammar', grammar=dict(syntax='regex', definition='[0-9]+'))
    case('custom-grammar', True, tools=[rich, dict(custom, custom=dict(name='other', format=grammar))])
    many = [fn]+[dict(type='function', function=dict(name=f'fn{i}')) for i in range(128)]
    case('limit', True, tools=many[:-1])
    case('above-limit', False, tools=many)
    case('legacy-empty', False, source=answer, functions=[])
    case('legacy-rich', False, functions=[rich['function']], function_call=rich['function'],
         parallel_tool_calls=True)
    case('legacy-mixed', False, functions=[fn['function']], tools=[fn])
    case('parallel-null', False, tools=[rich], parallel_tool_calls=None)
    case('null', False, tools=[rich], tool_choice=None)
    case('null-no-tools', False, source=answer, tool_choice=None)
    case('null-with-null-aliases', False, tools=[rich], functions=None, function_call=None, tool_choice=None)
    case('wrong-kind', False, tools=[rich], tool_choice=dict(type='custom', custom=fn['function']))
    case('named-with-description', False, tools=[rich], tool_choice=rich)
    case('named-extra', False, tools=[rich], tool_choice=dict(fn, custom=custom['custom']))
    case('allowed-extra', False, tools=[rich], tool_choice=dict(subset(fn), other=True))
    case('subset-extra', False, tools=[rich], tool_choice=subset(fn, other=True))
    case('rich-reference', False, tools=[rich], tool_choice=subset(rich))
    case('duplicate', False, tools=[rich], tool_choice=subset(fn, fn))
    case('undeclared', False, tools=[rich], tool_choice=subset(custom))
    case('required-empty', False, tools=[rich], tool_choice=subset(mode='required'))
    case('declaration-extra', False, tools=[dict(rich, other=True)])
    for key, fields in [('strict-int', dict(strict=1)), ('parameters-null', dict(parameters=None)),
                        ('properties-null', dict(parameters=dict(properties=None))),
                        ('description-null', dict(description=None)), ('function-extra', dict(extra=True))]:
        case(key, False, tools=[dict(fn, function=dict(fn['function'], **fields))])
    for key, fmt in [('format-null', None), ('text-extra', dict(type='text', grammar={})),
                     ('syntax', dict(type='grammar', grammar=dict(syntax='other', definition='x'))),
                     ('grammar-long', dict(type='grammar', grammar=dict(syntax='lark', definition='字'*5462)))]:
        case(key, False, tools=[rich, dict(custom, custom=dict(name='other', format=fmt))])
    for key, controls in [('required', dict(tool_choice='required')), ('named', dict(tool_choice=fn)),
                          ('subset', dict(tool_choice=subset(fn))), ('parallel', dict(parallel_tool_calls=False)),
                          ('structured', dict(response_format=dict(type='json_object')))]:
        case('wide-'+key, False, tools=[rich, wide], **controls)
    for key in ('timing', 'swap-frames', 'replace-source', 'result', 'args', 'refusal'):
        result[key] = prior[key]
    return result
