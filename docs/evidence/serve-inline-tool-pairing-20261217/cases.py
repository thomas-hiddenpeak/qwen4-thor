"""Self-contained request histories, expressed independently from the validator."""
from hashlib import sha256
import json


def identity(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':')).encode()).hexdigest()


def cases():
    first = dict(type='function_call', name='read', call_id='one', arguments='{}')
    second = dict(first, name='list', call_id='two')
    raw = dict(type='custom_tool_call', name='write', call_id='three', input='raw text')
    out = dict(type='function_call_output', call_id='one', output='ok')
    two = dict(out, call_id='two')
    custom = dict(out, type='custom_tool_call_output', call_id='three')
    auto = dict(type='function_call_output', output='ok')
    user = dict(role='user', content='steer')
    system = dict(role='developer', content='instruction')
    note = dict(type='reasoning', summary=[dict(type='summary_text', text='progress')])
    narrated = dict(type='message', status='completed', role='assistant',
                    content=[dict(type='output_text', text='a', annotations=[])])
    extra = dict(type='additional_tools', role='developer', tools=[])
    direct = dict(type='direct')
    ns = [dict(first, namespace='a'), dict(second, namespace='b', name='read')]
    search = dict(type='tool_search_call', call_id='s', arguments={})
    found = dict(type='tool_search_output', call_id='s', tools=[])
    later = {'async': True}
    slow = dict(first, **later)
    for label, items in [
        ('explicit', [first, out]), ('function-alone', [first]), ('custom-alone', [raw]),
        ('custom', [raw, custom]), ('orphan', [out]), ('orphan-anonymous', [auto]),
        ('custom-orphan', [custom]), ('future', [out, first]), ('returned-twice', [first, out, out]),
        ('once-inferred', [first, auto]), ('twice-inferred', [first, auto, auto]),
        ('inferred-explicit', [first, auto, out]), ('explicit-inferred', [first, out, auto]),
        ('wrong-id', [first, two]), ('wrong-kind', [first, dict(custom, call_id='one')]),
        ('wrong-custom', [raw, dict(out, call_id='three')]), ('custom-inferred', [raw, auto]),
        ('mixed-kinds', [first, raw, auto, custom]), ('custom-null', [raw, dict(custom, call_id=None)]),
        ('independent-order', [first, second, two, out]), ('ambiguous', [first, second, auto, two]),
        ('resolved-by-name', [first, second, dict(auto, name='list'), auto]),
        ('resolved-by-prior', [first, second, out, auto]),
        ('unresolved-name', [first, second, dict(auto, name='other'), two]),
        ('same-name', [*ns, dict(auto, name='read'), two]),
        ('by-namespace', [*ns, dict(auto, namespace='b'), auto]),
        ('by-both', [*ns, dict(auto, namespace='a', name='read'), auto]),
        ('wrong-pair', [ns[0], dict(out, namespace='b')]),
        ('wrong-name', [first, dict(out, name='list')]),
        ('wrong-space', [first, dict(out, namespace='a')]),
        ('null-filters', [first, dict(out, name=None, namespace=None)]),
        ('direct', [dict(first, caller=direct), dict(auto, caller=direct)]),
        ('null-caller', [dict(first, caller=None), dict(auto, caller=None)]),
        ('reused-id', [first, out, first, out]), ('duplicate-id', [first, first, out]),
        ('cross-kind-reuse', [first, out, dict(raw, call_id='one'), dict(custom, call_id='one')]),
        ('reused-item-id', [dict(first, id='item1'), dict(out, id='item1')]),
        ('different-steps', [first, out, second, two]),
        ('interrupted', [first, second, out, raw, custom, two]),
        ('user', [first, user, out]), ('user-again', [first, user, user, auto]),
        ('user-parallel', [first, second, out, user, auto]),
        ('user-before-new', [first, user, second, out, two]),
        ('user-after', [first, user, out, second, two]),
        ('developer', [first, system, out]), ('tool-update', [first, extra, out]),
        ('assistant', [first, dict(role='assistant', content='hi'), out]),
        ('narration', [first, narrated, second, two, out]),
        ('narration-after', [first, second, out, narrated, two]),
        ('reasoning', [first, note, second, two, out]),
        ('reasoning-after', [first, second, out, note, two]),
        ('async', [slow]), ('custom-async', [dict(raw, **later)]),
        ('awaiting', [first, dict(second, **later), out]),
        ('pending-sync', [slow, second, out]), ('blocked', [slow, second, auto, two]),
        ('late', [slow, user, out]), ('later-step', [slow, user, second, two, auto]),
        ('next-turn', [slow, user, second, out, two]),
        ('search-in-batch', [first, search, found, out]),
        ('search-last', [first, search, out, found]),
        ('search-overlap', [first, dict(search, call_id='one'), out, dict(found, call_id='one')]),
        ('search-between', [first, second, out, search, found, two]),
        ('search-inference', [search, first, auto, found]),
        ('search-progress', [search, first, dict(found, status='in_progress'), auto, found]),
        ('search-late', [slow, search, found, out]),
        ('search-then-call', [search, found, first, out]),
        ('content', [first, dict(out, output=[dict(type='input_text', text='answer')])]),
        ('empty-content', [first, dict(out, output=[])]), ('empty-output', [first, dict(out, output='')]),
        ('empty-args', [dict(first, arguments=''), auto]), ('historical-broken', [dict(first, arguments='no'), out]),
        ('null-async', [dict(first, **{'async': None}), out]),
        ('short-async', [dict(slow, arguments=''), out]),
        ('null-id', [first, dict(auto, call_id=None)]),
        ('blank-id', [first, dict(auto, call_id='')]),
        ('blank-namespace', [first, dict(auto, namespace='')]),
        ('null-namespace', [dict(first, namespace=None), out]),
    ]:
        yield label, items
    for status in ('in_progress', 'incomplete', 'completed', None):
        yield 'explicit-'+str(status), [dict(first, status=status), out]
        yield 'auto-'+str(status), [dict(first, status=status), auto]
        yield 'result-'+str(status), [first, dict(out, status=status)]
    for label, token in [('empty', ''), ('long', 'x'*257), ('exact', 'x'*256),
                         ('multibyte', '中'*86), ('spaces', 'some words'), ('ctrl', 'a\n'), ('angle', 'a<b')]:
        yield 'id-'+label, [dict(first, call_id=token), dict(out, call_id=token)]
        yield 'name-'+label, [dict(first, name=token), out]
        yield 'space-'+label, [dict(first, namespace=token), out]
    for label, text in [('nonobject', '[]'), ('bad', '{'), ('trailing', '{}x'),
                        ('duplicate', '{"n":1,"n":2}'), ('nan', '{"n":NaN}'),
                        ('large-exponent', '{"n":1e400}'), ('deep', '{"a":'+'['*65+'0'+']'*65+'}')]:
        yield 'pending-'+label, [dict(slow, arguments=text)]
        yield 'historical-'+label, [dict(slow, arguments=text), auto]

    shell = dict(type='shell_call', call_id='sh', action={'commands':['read notes']},
                 environment={'type':'local'}, status='completed')
    stdout = dict(type='shell_call_output', call_id='sh', output=[
        dict(stdout='ok', stderr='', outcome={'type':'exit','exit_code':0})])
    patch = dict(type='apply_patch_call', call_id='p', status='completed',
                 operation={'type':'delete_file','path':'notes.md'})
    edited = dict(type='apply_patch_call_output', call_id='p', status='failed', output='absent')
    for label,items in [
            ('shell', [shell, stdout]), ('patch', [patch, edited]), ('shell-missing', [shell]),
            ('patch-orphan', [edited]), ('shell-duplicate', [shell, stdout, stdout]),
            ('shell-swapped', [shell, dict(edited,call_id='sh')]),
            ('patch-swapped', [patch, dict(stdout,call_id='p')]),
            ('mixed', [shell, patch, first, raw, auto, edited, stdout, custom]),
            ('shell-other', [shell, dict(out,call_id='sh')]),
            ('function-other', [first, dict(stdout,call_id='one')]),
            ('interleave', [shell, patch, edited, first, stdout, auto]),
            ('abandoned', [shell, user, first, stdout, auto]),
            ('unfinished', [dict(shell,status='in_progress'),stdout]),
            ('unfinished-result', [shell,dict(stdout,status='in_progress')]),
            ('failure', [patch,edited,second,two]),
            ('caller', [dict(shell,caller=direct),dict(stdout,caller=direct)]),
            ('narrated', [first,dict(narrated,id='msg_a'),out]),
            ('narrated-after', [first,second,two,dict(narrated,id='msg_a'),out]),
            ('reason', [first,dict(note,id='rs_a'),out]),
            ('reason-after', [first,second,two,dict(note,id='rs_a'),out]),
            ('short-item', [dict(first,id='fc_0'),dict(out,id='fco_0')]),
            ('invalid-item', [dict(first,id='foo.bar'),auto]),
            ('long-item', [dict(first,id='a'*129),auto]),
            ('null-item', [first,dict(out,id=None)]),
            ('search-first', [search,found,dict(first,call_id='s'),dict(out,call_id='s')])]:
        yield 'extra-'+label,items
    for size in (128,129):
        yield 'parallel-'+str(size), [
            *[dict(first,call_id=str(n)) for n in range(size)],
            *[dict(out,call_id=str(n)) for n in reversed(range(size))]]


def bodies():
    return {k: dict(input=[dict(role='user', content='check'), *v]) for k, v in cases()}
