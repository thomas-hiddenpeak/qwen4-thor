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

if __name__ == '__main__':
    print(json.dumps(dict(rows=rows, capabilities=dict(application_state=dict(stored_write_receipts=caps)))))
