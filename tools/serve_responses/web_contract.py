"""Current web-search request fields, shared by Chat and Responses schemas."""

# Match file_detail::Host after the search filter excludes URL syntax.
# The optional final dot counts toward the 253-byte total. Keep the alphabet
# explicitly ASCII across Python, JavaScript and JSON Schema implementations.
_LABEL = r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
DOMAIN_PATTERN = (r'^(?=[A-Za-z0-9.-]{1,253}(?![\s\S]))'
                  + _LABEL + r'(?:\.' + _LABEL + r')*\.?(?![\s\S])')


def obj(properties, required=()):
    return dict(type='object', properties=properties, required=list(required),
                additionalProperties=False)


def nullable(value):
    return dict(anyOf=[value, dict(type='null')])


def location(chat, *, preview=False):
    # JSON Schema patterns are searched. Python's $ also matches just
    # before a final LF, which the native location and domain checks reject.
    text = dict(type='string', pattern=r'^[^\r\n\u0000]*(?![\s\S])',
                **{'x-q4t-max-utf8-bytes': 256})
    fields = {name: dict(text) for name in ('city', 'country', 'region', 'timezone')}
    fields['country'] = dict(type='string', pattern=r'^[A-Z]{2}(?![\s\S])')
    if chat:
        return nullable(obj(dict(type=dict(const='approximate'),
                                 approximate=obj(fields)), ('type', 'approximate')))
    return nullable(obj(dict(type=dict(const='approximate'),
                             **{name: nullable(value) for name, value in fields.items()}),
                        ('type',) if preview else ()))


def chat_options():
    return nullable(obj(dict(
        search_context_size=dict(enum=['low', 'medium', 'high']),
        user_location=location(True))))


def update_tools(definitions, graph):
    for key in ('response_create', 'input_tokens_request'):
        fields = definitions[str(graph['roots'][key])]['properties']
        fields['tool_choice'] = dict(anyOf=[
            fields['tool_choice'],
            obj(dict(type=dict(enum=['web_search', 'web_search_2025_08_26'])), ('type',))])

    def literals(index):
        node = graph['nodes'][index]
        if node['kind'] == 'literal':
            return {node['value']}
        if node['kind'] == 'union':
            return set().union(*(literals(i) for i in node['variants']))
        return set()

    for index, node in enumerate(graph['nodes']):
        fields = {f['name']: f['type'] for f in node.get('fields', [])}
        if not {'type', 'search_context_size', 'user_location'} <= fields.keys():
            continue
        types = literals(fields['type'])
        if not types or not all(str(value).startswith('web_search') for value in types):
            continue
        properties = definitions[str(index)]['properties']
        preview = any(str(value).startswith('web_search_preview') for value in types)
        properties['user_location'] = location(False, preview=preview)
        if preview:
            continue
        domain = dict(type='string', minLength=1, pattern=DOMAIN_PATTERN)
        domains = nullable(dict(type='array', maxItems=100, items=domain))
        properties.update(dict(
            filters=nullable(obj(dict(allowed_domains=domains, blocked_domains=domains))),
            external_web_access=dict(type='boolean'),
            return_token_budget=dict(enum=['default', 'unlimited']),
            search_content_types=dict(type='array', minItems=1, maxItems=2,
                                      uniqueItems=True, items=dict(enum=['text', 'image'])),
            image_settings=obj(dict(max_results=dict(type='integer', minimum=1, maximum=128),
                                    caption=dict(type='boolean')))))
        definitions[str(index)]['allOf'] = [
            {'if': {'required': ['image_settings']},
             'then': {'required': ['search_content_types'], 'properties': {
                 'search_content_types': {'contains': {'const': 'image'}}}}}]
