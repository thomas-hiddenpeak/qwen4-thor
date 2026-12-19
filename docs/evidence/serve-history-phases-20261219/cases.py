"""Canonical readbacks and original submissions. No user-owned records."""
def samples():
    for role in ('user', 'developer', 'system', 'assistant'):
        for phase in ('omitted', None, 'commentary', 'final_answer', 'invalid'):
            name = role + '-' + str(phase)
            msg = dict(role=role, content='792')
            if phase != 'omitted':
                msg['phase'] = phase
            yield name + '-short', [msg]
            typed = dict(msg, type='message')
            yield name + '-typed', [typed]
            parts = dict(typed, content=[dict(type='input_text', text='792')])
            yield name + '-parts', [parts]
            yield name + '-page', [dict(parts, status='completed', id='msg_a')]
    pair = [dict(role='assistant', type='message', status='completed', id='msg_' + str(i),
                 phase=phase, content=[dict(type='output_text', text=str(791+i), annotations=[])])
            for i, phase in enumerate(('commentary', 'final_answer'))]
    yield 'pair', pair
    yield 'repeated', [pair[0], dict(pair[1], id=pair[0]['id'])]
    yield 'mixed', [pair[0], dict(role='user', phase='final_answer', content='792')]
    yield 'bad-type', [dict(role='assistant', phase=True, content='792')]
    yield 'bad-role', [dict(pair[0], role='developer')]
    yield 'bad-part', [dict(pair[1], content=[dict(type='input_text', text=792)])]
    yield 'bad-status', [dict(pair[1], status='unknown', content=[dict(type='input_text', text='792')])]
    yield 'bad-agent', [dict(pair[0], agent=dict(agent_name='reader'), phase='unknown')]
    yield 'changed-part', [dict(pair[0], content=[dict(type='input_text', text='792'),
                                                  pair[0]['content'][0]])]
