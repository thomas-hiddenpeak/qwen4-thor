"""Fixed JSON requests shared by capacity and cold-start acceptance."""

DOCUMENT = 'docs/SERVE_MEMORY_STOP_2026-11-03.md'


def requests():
    base = dict(model='qwen3.8-flash-next', temperature=0,
                enable_thinking=False, max_completion_tokens=256)
    schema = dict(type='object', properties=dict(answer=dict(type='integer', const=42)),
                  required=['answer'], additionalProperties=False)
    tool = dict(type='function', function=dict(name='project_document', strict=True,
        description='Read an actual project document and return its SHA256 digest.',
        parameters=dict(type='object', properties=dict(path=dict(type='string', const=DOCUMENT)),
                        required=['path'], additionalProperties=False)))
    return dict(
        schema=dict(base, messages=[dict(role='user', content='Compute 17+25 as JSON.')],
            response_format=dict(type='json_schema', json_schema=dict(
                name='arithmetic', strict=True, schema=schema))),
        tool=dict(base, messages=[dict(role='user', content='Use project_document to read '+
            DOCUMENT+'. Then report only the first 12 hexadecimal digits of its actual SHA256.')],
            tools=[tool], tool_choice='required', parallel_tool_calls=False),
        embedding=dict(model='qwen3-embedding-0.6b', input='!',
                       dimensions=32, encoding_format='float'))
