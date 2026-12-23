"""Native prompt definitions and constraints on typed SDK references."""
import copy


def definitions(request_properties, session_properties):
    from tools.serve_protocol.build_contract import ascii_identifier

    def obj(properties, required):
        return dict(type='object', properties=properties,
                    required=list(required), additionalProperties=False)

    def ref(name):
        return {'$ref': '#/$defs/'+name}

    version = dict(type='string', minLength=1, maxLength=9, pattern='^[1-9]',
                   **{'not': dict(pattern='[^0-9]')})
    revision = dict(type='integer', minimum=1, maximum=9007199254740991)
    identifier = ascii_identifier()
    generation_fields = ('model instructions input reasoning text tools tool_choice '
        'parallel_tool_calls temperature top_p top_logprobs max_output_tokens '
        'max_tool_calls truncation include context_management prompt_cache_key '
        'prompt_cache_retention prompt_cache_options moderation access_programs').split()
    variables = dict(type='object', maxProperties=64,
        propertyNames=dict(type='string', minLength=1, maxLength=64,
            **{'not': dict(pattern=r'[\u0000-\u0020\u007f{}]'),
               'x-q4t-max-utf8-bytes': 64}),
        additionalProperties=dict(enum=['string', 'input_text', 'input_image', 'input_file']))

    # Persistent templates never take private tool credentials. Apply these
    # restrictions only to tool declarations, not function parameter schemas.
    def when(types, properties):
        tag = dict(required=['type'], properties=dict(type=dict(enum=types)))
        return {'if': tag, 'then': dict(properties=properties)}

    grants = dict(properties=dict(network_policy=dict(properties=dict(
        domain_secrets=dict(anyOf=[dict(type='null'), dict(type='array', maxItems=0)])))))
    tools = dict(items=ref('prompt_public_tool'))
    public_tool = dict(allOf=[
        when(['mcp'], dict(authorization=dict(const=''), headers=dict(maxProperties=0))),
        when(['shell'], dict(environment=grants)),
        when(['code_interpreter'], dict(container=grants)),
        when(['namespace'], dict(tools=tools))])
    history = when(['additional_tools', 'tool_search_output'], dict(tools=tools))

    def template(api, fields):
        fields['tools'].update(tools)
        fields['input'].update(maxItems=512, items=history)
        required = ['request', 'variables']
        if api == 'realtime':
            required.append('api')
        else:
            fields['input']['x-q4t-prompt-search-history'] = True
        return obj(dict(api=dict(const=api), request=obj(fields, ()),
                        variables=ref('prompt_variables')), required)

    responses = {key: copy.deepcopy(request_properties[key]) for key in generation_fields}
    # ValidateDefinition projects session.update without prompt or the hidden
    # input prefix. The server supplies type=realtime when it is absent.
    realtime = {key: copy.deepcopy(session_properties[key]) for key in (
        'type', 'model', 'instructions', 'audio', 'include', 'output_modalities',
        'parallel_tool_calls', 'reasoning', 'tools', 'tool_choice', 'tracing', 'truncation')}
    realtime['max_output_tokens'] = dict(anyOf=[
        dict(type='integer', minimum=1, maximum=4096), dict(const='inf')])
    realtime['input'] = dict(anyOf=[copy.deepcopy(request_properties['input']), dict(type='null')])
    definition = dict(oneOf=[ref('prompt_responses_definition'), ref('prompt_realtime_definition')],
                      **{'x-q4t-prompt-variables': True})
    # Keep the SDK's typed alternatives for individual variable values.
    # Lookup, default selection and matching a specific version require state.
    reference_fields = dict(id=identifier, variables=dict(
        maxProperties=variables['maxProperties'], propertyNames=variables['propertyNames']))
    reference = obj(dict(reference_fields, version=dict(anyOf=[version, dict(type='null')])), ('id',))
    resolved = obj(dict(reference_fields, version=version), ('id', 'version'))
    brief = obj(dict(version=version, created_at=dict(type='integer', minimum=0)),
                ('version', 'created_at'))
    resource = obj(dict(id=identifier, object=dict(const='prompt'),
        created_at=dict(type='integer', minimum=0), revision=revision,
        default_version=version, versions=dict(type='array', minItems=1, maxItems=64,
                                               items=brief)),
        ('id', 'object', 'created_at', 'revision', 'default_version', 'versions'))
    full = obj(dict(id=identifier, object=dict(const='prompt.version'),
        version=version, created_at=dict(type='integer', minimum=0), definition=ref('prompt_definition')),
        ('id', 'object', 'version', 'created_at', 'definition'))
    return dict(
        prompt_reference=dict(anyOf=[reference, dict(type='null')]),
        prompt_resolved=dict(anyOf=[resolved, dict(type='null')]),
        prompt_variables=variables, prompt_public_tool=public_tool,
        prompt_responses_definition=template('responses', responses),
        prompt_realtime_definition=template('realtime', realtime),
        prompt_definition=definition,
        prompt_create=obj(dict(definition=ref('prompt_definition')), ('definition',)),
        prompt_append=obj(dict(definition=ref('prompt_definition'), expected_revision=revision),
                          ('definition', 'expected_revision')),
        prompt_select=obj(dict(default_version=version, expected_revision=revision),
                          ('default_version', 'expected_revision')),
        prompt_resource=resource, prompt_version=full,
        prompt_deleted=obj(dict(id=identifier, object=dict(const='prompt.deleted'),
            deleted=dict(const=True)), ('id', 'object', 'deleted')),
        prompt_list=obj(dict(object=dict(const='list'), data=dict(type='array', items=ref('prompt_resource')),
            first_id=dict(anyOf=[identifier, dict(type='null')]),
            last_id=dict(anyOf=[identifier, dict(type='null')]), has_more=dict(type='boolean')),
            ('object', 'data', 'first_id', 'last_id', 'has_more')),
        prompt_query=obj(dict(limit=dict(type='integer', minimum=1, maximum=100),
            order=dict(enum=['asc', 'desc']), after=identifier, before=identifier), ()))
