"""Conversation replay-only lookups. All examples are synthetic projections."""
import json

caps = dict(header='Idempotency-Key', match='same_client_key_target_and_body',
            lookup_field='q4t_replay_only', lookup_value=True,
            missing_receipt='stored_write_outcome_unknown',
            post_paths=['/v1/conversations/{conversation_id}/items'])
target = '/v1/conversations/conv_x/items'
results = '?include%5B%5D=web_search_call.results'
both = results+'&include%5B%5D=web_search_call.action.sources'

web = dict(id='ws', type='web_search_call', status='completed')
image = dict(type='image_result', image_url='https://example.org/a',
             source_website_url='https://example.org', image_height=50, thumbnail_width=None)
visible = dict(web, results=[image])
action = dict(type='search', queries=['a'], sources=[dict(type='url', url='https://example.org')])
ref = dict(type='item_reference', id='ws')
rows = []


def add(name, source, selector, item, valid):
    reply = dict(object='list', data=[item], has_more=False, first_id='ws', last_id='ws')
    rows.append(dict(name=name, request=dict(items=[source]), target=target+selector, reply=reply, valid=valid))


for kind, source in [('reference', ref), ('restore', web)]:
    add(kind+'/visible', source, results, visible, True)
    add(kind+'/hidden', source, '', dict(web, results=None), True)
    add(kind+'/missing', source, '', web, True)
    add(kind+'/leaked', source, '', visible, False)
    add(kind+'/no-source', source, results, dict(web, results=[dict(type='image_result', image_url='i')]), False)
    add(kind+'/bad-width', source, results, dict(web, results=[dict(image, thumbnail_width=1.5)]), False)
    add(kind+'/extra', source, results, dict(web, results=[dict(image, extra=None)]), False)
    add(kind+'/not-array', source, results, dict(web, results={}), False)
    add(kind+'/null-action', source, results, dict(visible, action=None), False)
add('both', ref, both, dict(visible, action=action), True)
add('hidden-sources', ref, results, dict(visible, action=action), False)
add('match', visible, results, visible, True)
add('changed', visible, results, dict(web, results=[dict(image, image_height=60)]), False)
add('redacted', visible, '', dict(web, results=None), True)
add('wrong-type', ref, results, dict(visible, action=dict(type='find', pattern='abc', url='x')), False)
add('control', ref, '', dict(web, action=dict(type='search', query='abc')), True)


# Pass raw lexical numbers through the SDK. Encoding a Python float here would
# erase the very difference under test before the reader saw the response.
for key in ('image_height', 'image_width', 'thumbnail_height', 'thumbnail_width'):
    payload = dict(web, results=[dict(image, **{key: 50})])
    for kind, source in [('ref', ref), ('match', payload)]:
        for name, token, valid in [('rounded', '50.000000000000001', False), ('exponent', '50e0', True)]:
            add('/'.join([kind, name, key]), source, results, payload, valid)
            wire = json.dumps(rows[-1]['reply'])
            old = '"'+key+'": 50'
            assert wire.count(old) == 1
            rows[-1]['raw'] = wire.replace(old, '"'+key+'": '+token)

for name, value, valid in [('large', 9007199254740993, True), ('exact', 9007199254740992, True)]:
    add(name, ref, results, dict(web, results=[dict(image, image_height=value)]), valid)
    rows[-1]['raw'] = json.dumps(rows[-1]['reply'])
    rows[-1]['node'] = name == 'exact'
for name, text, valid in [('unpaired', '\ud800', False), ('astral', '🐋', True)]:
    add('unicode/'+name, ref, results, dict(web, results=[dict(image, source_website_url=text)]), valid)
    add('query/'+name, ref, '', dict(web, action=dict(type='search', query=text)), valid)
    for row in rows[-2:]:
        row['raw'] = json.dumps(row['reply'])

if __name__ == '__main__':
    print(json.dumps(dict(rows=rows, capabilities=dict(application_state=dict(stored_write_receipts=caps)))))
