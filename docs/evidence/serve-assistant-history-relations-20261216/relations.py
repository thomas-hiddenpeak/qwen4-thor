"""Offline Chat input and stored-page fixtures for the two cross-field rules."""
from copy import deepcopy
import json


def citation(start, end):
    return dict(type='url_citation', url_citation=dict(start_index=start, end_index=end,
                title='材料', url='https://example.invalid/source'))


def cases():
    base = dict(role='assistant', content='答复')
    values = [('absent', {}), ('null', dict(reasoning=None)),
              ('null-legacy', dict(reasoning_content=None)), ('legacy', dict(reasoning_content='说明')),
              ('canonical', dict(reasoning='说明')), ('null-pair', dict(reasoning=None, reasoning_content=None))]
    for key, attrs in values:
        yield 'alias-' + key, dict(base, **attrs)
    for i, pair in enumerate([('a', 'a'), ('a', None), (None, 'a'), ('', ''), ('', 'a'), ('A', 'a'),
                              ('a ', 'a'), ('\u00e9', 'e\u0301'), ('🧑‍💻', '🧑‍💻'), ('\n', '\r\n')]):
        yield f'pair-{i}', dict(base, reasoning=pair[0], reasoning_content=pair[1])
    mixed = [dict(type='text', text=' 先'), dict(type='refusal', refusal='拒😀'),
             dict(type='text', text='后 ')]
    texts = [('plain', '中😀e\u0301', 4), ('spaces', ' \n\t ', 4), ('empty', '', 0),
             ('parts', [dict(text='中'), dict(type='text', text='文😀')], 3),
             ('refusal', [dict(type='refusal', refusal='拒绝')], 2),
             ('mixed', mixed, 6)]
    for kind, text, count in texts:
        for key, start, end in [('all', 0, count), ('at-end', count, count),
                                ('over', count, count + 1), ('start-over', count + 1, count + 1),
                                ('backwards', count, max(0, count - 1))]:
            yield kind + '-' + key, dict(base, content=text, annotations=[citation(start, end)])
    for index, annotations in enumerate([None, [], [citation(0, 0)]]):
        yield f'null-content-{index}', dict(base, content=None, annotations=annotations)
    for index, span in enumerate([(0, 1), (2, 1), (0, 3)]):
        yield f'second-{index}', dict(base, annotations=[citation(0, 2), citation(*span)])
    yield 'ignore-metadata', dict(base, refusal='outside', annotations=[citation(0, 3)])
    yield 'include-parts', dict(base, content=mixed, refusal='outside', annotations=[citation(1, 6)])
    yield 'null-alias-cited', dict(base, reasoning_content='x', reasoning=None, annotations=[citation(0, 2)])
    yield 'both-invalid', dict(base, reasoning='x', reasoning_content='y', annotations=[citation(2, 1)])


def request(message):
    return dict(messages=[dict(role='user', content='1'), message,
                          dict(role='user', content='2')], enable_thinking=False,
                parse_response=False)


def stored(message):
    """Construct a wire fixture. C++ projections are checked separately against prior HTTP captures."""
    row = dict(deepcopy(message), id='msg_2', name=None, content_parts=None)
    content = row['content']
    if isinstance(content, list):
        visible = [dict(part, type='text') for part in content if 'text' in part]
        refusals = [p['refusal'] for p in content if 'refusal' in p]
        if refusals or any('type' not in part for part in content):
            row['original_content_parts'] = content
        if refusals:
            row.setdefault('refusal', ''.join(refusals))
        row['content'] = ''.join(p['text'] for p in visible) if visible else None
        row['content_parts'] = visible or None
    return dict(object='list', data=[row], first_id=row['id'], last_id=row['id'], has_more=False)


def schemas(docs):
    def load(name):
        return json.loads((docs / name).read_bytes())
    for key, filename in [('text', 'serve-chat-request-v1'), ('vision', 'serve-vision-request-v1'),
                          ('messages', 'serve-message-profile-v3')]:
        yield key, load(filename + '.schema.json'), request
    app = load('serve-application-v1.schema.json')
    yield 'application', dict(app, **{'$ref': '#/$defs/stored_chat_messages'}), stored
    bundle = load('serve-openapi-bundle-v1.json')
    def embedded(part):
        return dict(components=bundle['components'], allOf=[part['content']['application/json']['schema']])
    paths = bundle['paths']
    for label, route in [('chat', '/v1/chat/completions'), ('preflight', '/v1/chat/preflight')]:
        body = paths[route]['post']['requestBody']
        yield label, embedded(body), request if label == 'chat' else lambda m: dict(request=request(m))
    response = paths['/v1/chat/completions/{completion_id}/messages']['get']['responses']['200']
    yield 'stored', embedded(response), stored
