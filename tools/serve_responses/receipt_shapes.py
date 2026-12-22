"""Build both standalone readers from public histories, outputs and append messages.

References become indexes and identical shapes share one entry. The
additional public history rules (media selectors, IDs and redaction) remain
in the readers because they also depend on the original request.
"""
import argparse
import json
from pathlib import Path
import sys

HOME = Path(__file__).resolve().parent
if str(HOME.parents[1]) not in sys.path:
    sys.path.insert(0, str(HOME.parents[1]))
from tools.serve_responses.web_contract import DOMAIN_PATTERN

SCHEMA = HOME.parents[1]/'docs/serve-application-v1.schema.json'
START = 'BEGIN generated conversation shapes'
END = 'END generated conversation shapes'
READERS = ('stream_client.py', 'stream_client.mjs')
ITEM_READERS = ('write_client.py', 'write_client.mjs')
PATTERNS = {r'^[A-Za-z0-9_-]{1,128}(?![\s\S])',
            r'^(?!\.{1,2}$)[^\\:/\x00-\x1f\x7f]+(?![\s\S])',
            r'^[A-Za-z][A-Za-z0-9+.-]*:[^\x00-\x20\x7f]*(?![\s\S])',
            DOMAIN_PATTERN, r'^[^\r\n\u0000]*(?![\s\S])',
            r'^[A-Z]{2}(?![\s\S])'}


def compiler(defs):
    nodes, indexes, active = [], {}, set()

    def resolve(ref):
        if set(ref) != {'$ref'} or not ref['$ref'].startswith('#/$defs/'):
            raise ValueError(f'Expected a local reference, got {ref}')
        return defs[ref['$ref'].split('/')[-1]]

    def intern(schema):
        # The retained message IDs use the same ASCII alphabet as public
        # history IDs, with the length expressed outside the pattern.
        if schema == {'type': 'string', 'minLength': 1, 'maxLength': 128,
                      'pattern': r'^[A-Za-z0-9_-]+(?![\s\S])'}:
            return intern({'type': 'string', 'pattern': r'^[A-Za-z0-9_-]{1,128}(?![\s\S])'})
        if '$ref' in schema:
            key = schema['$ref']
            if key in active:
                raise ValueError('Recursive conversation shapes need a bounded reader')
            active.add(key)
            target = resolve({'$ref': key})
            extra = {k: v for k, v in schema.items() if k != '$ref'}
            index = intern({'allOf': [target, extra]} if extra else target)
            active.remove(key)
            return index
        if 'const' in schema and (len(schema) != 1 or type(schema['const']) not in (str, bool)):
            raise ValueError('Review non-scalar or combined const rules')
        if 'enum' in schema and not all(isinstance(v, str) for v in schema['enum']):
            raise ValueError('Review non-string enum rules')
        if 'minLength' in schema and schema['minLength'] != 1:
            raise ValueError('Review string length in both readers')
        if ('if' in schema or 'then' in schema) and set(schema) != {'if', 'then'}:
            raise ValueError('Review combined conditional rules')
        row = {}
        for key, value in schema.items():
            if key == 'properties':
                row[key] = {name: intern(prop) for name, prop in value.items()}
            elif key in ('anyOf', 'allOf'):
                row[key] = [intern(choice) for choice in value]
            elif key in ('items', 'contains', 'if', 'then'):
                row[key] = intern(value)
            elif key == 'additionalProperties':
                row[key] = False if value is False else intern(value)
            elif key == 'type' and value in ('string', 'number', 'integer', 'boolean', 'object', 'array', 'null'):
                row[key] = value
            elif key == 'pattern' and value in PATTERNS:
                row[key] = value
            elif key in ('const', 'enum', 'required', 'minimum', 'maximum', 'minLength',
                         'x-q4t-max-utf8-bytes', 'minItems', 'maxItems', 'uniqueItems'):
                row[key] = value
            else:
                raise ValueError(f'Unsupported conversation rule {key}={value!r}')
        if row.get('uniqueItems') and 'enum' not in nodes[row['items']]:
            raise ValueError('Only scalar enumeration uniqueness is supported')
        if set(row) == {'anyOf'}:
            choices = list(dict.fromkeys(row['anyOf']))
            if len(choices) == 1:
                return choices[0]
            if all('const' in nodes[i] for i in choices):
                row = {'enum': [nodes[i]['const'] for i in choices]}
            else:
                row = {'anyOf': choices}
        frozen = json.dumps(row, sort_keys=True)
        if frozen not in indexes:
            indexes[frozen] = len(nodes)
            nodes.append(row)
        return indexes[frozen]

    return resolve, intern, nodes


def graph(defs):
    resolve, intern, nodes = compiler(defs)
    union, public = defs['conversation_item']['allOf']
    if public != {'$ref': '#/$defs/public_history_item'}:
        raise ValueError('Review the public history projection')
    def variants(ref):
        roots = {}
        for variant in resolve(ref)['anyOf']:
            item = resolve(variant)
            kind = resolve(item['properties']['type'])['const']
            if kind in roots:
                raise ValueError(f'Duplicate item type {kind}')
            roots[kind] = intern(item)
        return roots

    # A GET can contain a function result retained by Responses. Only
    # compile the direct append union for the receipt reader. Verify that
    # all other variants and the public envelope remain identical.
    append, legacy_message = defs['conversation_append']['properties']['data']['items']['anyOf']
    if legacy_message != {'$ref': '#/$defs/legacy_receipt_message'}:
        raise ValueError('Review the legacy append item')
    expected = list(resolve(append)['anyOf'])
    strict, = (ref for ref in expected if
               resolve(resolve(ref)['properties']['type'])['const'] == 'function_call_output')
    expected[expected.index(strict)] = {'$ref': '#/$defs/stored_function_result'}
    shell, = (ref for ref in expected if
              resolve(resolve(ref)['properties']['type'])['const'] == 'shell_call')
    expected[expected.index(shell)] = {'$ref': '#/$defs/stored_shell_call'}
    if resolve(union) != {'anyOf': expected}:
        raise ValueError('Review the public history variants')
    roots, outputs = variants(append), variants(defs['output_item'])
    # Use the receipt union. It preserves historical phases that are no
    # longer accepted on new writes. Media sources depend on the selector.
    receipts = defs['conversation_receipt_item']
    if (set(receipts) != {'anyOf', 'allOf'} or
            receipts['allOf'] != [{'$ref': '#/$defs/submitted_media_item'}]):
        raise ValueError('Review the append receipt projection')
    messages = []
    for ref in receipts['anyOf']:
        item = resolve(ref)
        if 'properties' not in item:
            if ref['$ref'] not in ('#/$defs/retained_input_message', '#/$defs/retained_assistant_input'):
                raise ValueError('Review the retained message types')
            messages.append(ref)
        elif {'role', 'content'} <= item['properties'].keys():
            messages.append(ref)
    if len(messages) != 5:
        raise ValueError('Review the append message alternatives')
    message = intern({'anyOf': messages})
    legacy = intern(defs['legacy_receipt_message'])
    # Responses input accepts a different function result union than a
    # direct conversation append. Resolve by discriminator, never by SDK ID.
    inputs = [resolve(ref).get('properties', {}) for ref in resolve(defs['input_item'])['anyOf']]
    results = [item['output'] for item in inputs if 'type' in item and
               resolve(item['type']).get('const') == 'function_call_output']
    if len(results) != 1:
        raise ValueError('Review the Responses function result type')
    record = resolve(strict)
    public_result = dict(record, properties=dict(record['properties'], output=results[0]))
    if defs['stored_function_result'] != public_result:
        raise ValueError('Review the stored function result envelope')
    function_result = intern(results[0])
    # Never add these to the ordinary append or public output unions.
    selected, identity = defs['compact_agent_item']['allOf']
    agents = {}
    for ref in selected['anyOf']:
        item = ref
        while '$ref' in item:
            item = resolve(item)
        kind = resolve(item['properties']['type'])['const']
        agents[kind] = intern({'allOf': [ref, identity]})
    if set(agents) != {'message', 'multi_agent_call', 'multi_agent_call_output'}:
        raise ValueError('Review the selected compact item types')
    # Validate the submitted form before filling in defaults. A public
    # receipt may include fields that the original client cannot provide.
    actions = {}
    for kind in ('shell_call', 'local_shell_call', 'apply_patch_call', 'computer_call'):
        for name in (kind, kind + '_output'):
            source, = (resolve(ref) for ref in resolve(defs['input_item'])['anyOf']
                       if 'type' in resolve(ref).get('properties', {}) and
                       resolve(resolve(ref)['properties']['type']).get('const') == name)
            actions[name] = intern(source)
            if name == 'shell_call':
                record = resolve(shell)
                properties = dict(record['properties'], environment=source['properties']['environment'])
                if defs['stored_shell_call'] != dict(record, properties=properties):
                    raise ValueError('Review the stored shell call envelope')
    stored_shell = intern(defs['stored_shell_call'])
    return roots, outputs, message, legacy, function_result, agents, actions, stored_shell, nodes


def render(name, roots, output, message, legacy, function_result, agents, actions, stored_shell, nodes):
    js = name.endswith('.mjs')
    comment = '//' if js else '#'
    table = 'const conversationNodes = [' if js else '_CONVERSATION_NODES = ('
    lines = [f'{comment} {START} (tools/serve_responses/receipt_shapes.py)']
    for group, tags in [('conversation', roots), ('output', output)]:
        label = 'const '+group+'Shapes' if js else '_'+group.upper()+'_SHAPES'
        lines.append(label+' = {')
        lines.extend(f"  '{key}': {value}," for key, value in sorted(tags.items()))
        lines.append('};' if js else '}')
    lines.append(f'const compactAgentShapes = {agents!r};' if js
                 else f'_COMPACT_AGENT_SHAPES = {agents!r}')
    lines.append(f'const appendMessageShape = {message};' if js else f'_APPEND_MESSAGE_SHAPE = {message}')
    lines.append(f'const legacyReceiptMessage = {legacy};' if js else f'_LEGACY_RECEIPT_MESSAGE = {legacy}')
    lines.append(f'const functionResultShape = {function_result};' if js
                 else f'_FUNCTION_RESULT_SHAPE = {function_result}')
    lines.append(f'const actionInputShapes = {actions!r};' if js else f'_ACTION_INPUT_SHAPES = {actions!r}')
    lines.append(f'const storedShellShape = {stored_shell};' if js else f'_STORED_SHELL_SHAPE = {stored_shell}')
    lines.append(table)
    for index, node in enumerate(nodes):
        body = json.dumps(node, separators=(',', ':')) if js else repr(node)
        lines.append(f'  {body},  {comment} {index}')
    lines.extend(['];' if js else ')', f'{comment} {END}'])
    return '\n'.join(lines)


def item_fields(defs, page='conversation_items', intern=None):
    """Capture the top-level public GET envelope, without a runtime Schema dependency."""
    def resolve(ref):
        seen = set()
        while '$ref' in ref:
            key = ref['$ref']
            if len(ref) != 1 or not key.startswith('#/$defs/') or key in seen:
                raise ValueError('Review the conversation item reference')
            seen.add(key)
            ref = defs[key.removeprefix('#/$defs/')]
        return ref

    def choices(schema):
        value = resolve(schema)
        if set(value) == {'allOf'} and all(resolve(x).get('type') == 'array' for x in value['allOf']):
            return ['array']
        if set(value) == {'anyOf'}:
            return sorted({name for child in value['anyOf'] for name in choices(child)})
        if set(value) == {'const'}:
            if isinstance(value['const'], str):
                return ['='+value['const']]
            if type(value['const']) is bool:
                return ['true' if value['const'] else 'false']
        if value == {'type': 'string', 'minLength': 1}:
            return ['nonempty_string']
        if (value.get('type') in ('object', 'array') or set(value) == {'type'}
                and value['type'] in ('null', 'number', 'string', 'boolean')):
            return [value['type']]
        if not value:
            return ['any']
        raise ValueError('Review the field types for conversation item GET')

    wrapper = resolve(defs[page])
    page_keys = {'object', 'first_id', 'last_id', 'has_more', 'data'}
    if (set(wrapper['properties']) != page_keys or set(wrapper['required']) != page_keys
            or wrapper['additionalProperties'] is not False):
        raise ValueError('Review the public history page fields')
    rows = resolve(wrapper['properties']['data'])
    if page == 'agent_history_input_items_list':
        rows, = rows['anyOf']
        base, *extra = rows['items']['anyOf']
        if base != {'$ref':'#/$defs/stored_response_input'}:
            raise ValueError('Review the agent input page')
        variants = resolve(base)['anyOf'] + extra
    else:
        variants = resolve(rows['items'])['anyOf']
    result = {}
    for variant in variants:
        body = resolve(variant)
        if variant.get('$ref') in ('#/$defs/retained_input_message', '#/$defs/retained_assistant_input'):
            body, public = body['allOf']
            if public != defs['conversation_append']['properties']['data']['items']['anyOf'][0]:
                raise ValueError('Review the retained message intersection')
        properties = body['properties']
        tag, = choices(properties['type'])
        if (not tag.startswith('=') or body.get('additionalProperties') is not False
                or 'id' not in properties or 'type' not in body['required']):
            raise ValueError('Review the public conversation item envelope')
        fields = {k: choices(v) for k, v in properties.items() if k not in ('type', 'id')}
        shape = dict(required=sorted(set(body['required']) - {'type', 'id'}), fields=fields)
        if intern:
            # Message and tool result parts have projection-dependent rules.
            # Everything else follows the exact variant on this route.
            members = {}
            for key, types in fields.items():
                if not {'array', 'object'}.intersection(types):
                    continue
                if (tag == '=message' and key == 'content' or key == 'output'
                        and tag in ('=function_call_output', '=custom_tool_call_output',
                                    '=multi_agent_call_output')):
                    continue
                members[key] = intern(properties[key])
            if members:
                shape['members'] = members
        group = result.setdefault(tag[1:], [])
        if shape not in group:
            group.append(shape)
    return result


def content_graph(defs, compiled=None):
    """Compile stored parts separately from the larger append receipt graph."""
    resolve, intern, nodes = compiled or compiler(defs)

    def select(group, tag):
        for ref in defs[group]['anyOf']:
            item = resolve(ref)
            fields = item.get('properties')
            if fields is None and ref['$ref'] not in (
                    '#/$defs/retained_input_message', '#/$defs/retained_assistant_input'):
                raise ValueError('Review the stored item variants')
            if fields and resolve(fields['type']).get('const') == tag:
                yield fields

    message, = select('stored_conversation_item', 'message')
    roots = dict(conversation=intern(message['content']))
    for fields in select('stored_response_input', 'message'):
        role = resolve(fields['role'])
        if role == {'const': 'assistant'}:
            name = 'generated'
        elif (set(role) == {'anyOf'} and
              {resolve(r)['const'] for r in role['anyOf']} == {'user', 'system', 'developer'}):
            name = 'submitted'
        else:
            raise ValueError('Review the stored message roles')
        if name in roots:
            raise ValueError('Review duplicate stored message selectors')
        roots[name] = intern(fields['content'])
    # Assistant submissions keep the ordinary input shape under a nonempty
    # intersection. Empty arrays already match the generated assistant shape.
    retained = defs['retained_input_message']['allOf'][0]['properties']['content']
    assistant = defs['retained_assistant_input']['allOf'][0]['properties']['content']
    tags = ['input_text', 'input_image', 'input_file']
    if (intern(retained) != roots.get('submitted') or assistant != {'allOf': [
            retained, dict(type='array', minItems=1, items=dict(properties=dict(type=dict(enum=tags))))]}):
        raise ValueError('Review retained message content')
    for kind in ('function_call_output', 'custom_tool_call_output'):
        conversation, = select('stored_conversation_item', kind)
        inputs, = select('stored_response_input', kind)
        if intern(inputs['output']) != intern(conversation['output']):
            raise ValueError('Review tool result content in both page formats')
        roots[kind] = intern(inputs['output'])
    roots['agent'] = intern(resolve(defs['agent_output_message'])['properties']['content'])
    roots['multi_agent_call_output'] = intern(resolve(defs['agent_input_result'])['properties']['output'])
    if set(roots) != {'conversation', 'generated', 'submitted', 'agent', 'multi_agent_call_output',
                      'function_call_output', 'custom_tool_call_output'}:
        raise ValueError('Review public content selectors')
    for kind, names in (('file_search_call', ('queries', 'results')),
                        ('web_search_call', ('action', 'results')),
                        ('code_interpreter_call', ('outputs',))):
        conversation, = select('stored_conversation_item', kind)
        inputs, = select('stored_response_input', kind)
        for name in names:
            index = intern(conversation[name])
            if intern(inputs[name]) != index:
                raise ValueError('Review tool members in both page formats')
            roots[kind + '.' + name] = index
    for node in nodes:
        if (node.keys() - {'type','properties','required','additionalProperties','items','const','enum',
                           'anyOf','allOf','minimum','maximum','minLength','pattern','x-q4t-max-utf8-bytes'}
                or node.get('additionalProperties', False) is not False and (
                    type(node['additionalProperties']) is not int or node.get('type') != 'object'
                    or node.get('properties') or node.get('required'))
                or node.get('type') == 'object' and not {
                    'properties', 'required', 'additionalProperties'} <= node.keys()
                or node.get('type') == 'array' and 'items' not in node
                or node.get('type') == 'boolean'
                or any(key in node and len(node) != 1 for key in ('anyOf', 'allOf', 'enum'))):
            raise ValueError('Review content constraints in both history helpers')
    return roots, nodes


def history_graph(defs):
    compiled = compiler(defs)
    content = content_graph(defs, compiled)
    _, intern, nodes = compiled
    profiles = {name: item_fields(defs, page, intern) for name, page in (
        ('item', 'conversation_items'), ('input', 'input_items_list'),
        ('agent', 'agent_history_input_items_list'))}
    # A dynamic mapping can have a key named "type". Only treat this as a
    # discriminator on closed records with a declared type property.
    for node in nodes:
        if (node.get('additionalProperties', False) is not False
                and (node.get('properties') or node.get('required'))):
            raise ValueError('Review mixed fixed and dynamic history keys')
    return profiles, content


def render_items(name, profiles, content):
    js = name.endswith('.mjs')
    comment = '//' if js else '#'
    lines = [f'{comment} {START} (tools/serve_responses/receipt_shapes.py)']
    previous = {}
    for group, table in profiles.items():
        label = group+'Fields' if js else '_'+group.upper()+'_FIELDS'
        lines.append(f'const {label} = new Map([' if js else label+' = {')
        if previous:
            if previous.keys() - table.keys():
                raise ValueError('Review history types before inheriting the previous table')
            lines.append('  ...'+parent+',' if js else '    **'+parent+',')
        for kind, fields in sorted(table.items()):
            if previous.get(kind) == fields:
                continue
            if js:
                lines.append(f"  ['{kind}', {json.dumps(fields, separators=(',', ':'))}],")
            else:
                lines.append(f"    '{kind}': {fields!r},")
        lines.append(']);' if js else '}')
        previous, parent = table, label
    roots, nodes = content
    encode = (lambda obj: json.dumps(obj, separators=(',', ':'))) if js else repr
    lines.append(f'const contentShapes = {encode(roots)};' if js else f'_CONTENT_SHAPES = {roots!r}')
    lines.append('const contentNodes = [' if js else '_CONTENT_NODES = (')
    for i,node in enumerate(nodes):
        lines.append(f'  {encode(node)},  {comment} {i}')
    lines.append('];' if js else ')')
    lines.append(f'{comment} {END}')
    return '\n'.join(lines)


def generate(check=True):
    defs = json.loads(SCHEMA.read_bytes())['$defs']
    tables = graph(defs)
    profiles, content = history_graph(defs)
    for name in READERS + ITEM_READERS:
        path = HOME/name
        source = path.read_text()
        lines = source.splitlines()
        begin, = [i for i, line in enumerate(lines) if START in line]
        end, = [i for i, line in enumerate(lines) if END in line]
        lines[begin:end+1] = [render(name, *tables) if name in READERS else render_items(name, profiles, content)]
        expected = '\n'.join(lines)+'\n'
        if source != expected:
            if check:
                raise ValueError(f'Run python3 -IB tools/serve_responses/receipt_shapes.py for {name}')
            path.write_text(expected)
    return len(tables[0]), len(tables[-1])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    print('Conversation variants and nodes', generate(parser.parse_args().check))
