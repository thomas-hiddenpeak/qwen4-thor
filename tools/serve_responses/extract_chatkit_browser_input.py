"""Compile the reviewed ChatKit browser request declarations for native and HTTP use."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

CONTRACTS = Path(__file__).resolve().parents[2] / 'src/server/contracts'
DEST = CONTRACTS / 'openai_chatkit_browser_input_v1.json'


def compile_requests(schema):
    definitions = schema['$defs']
    nodes = []
    indexes = {}

    def intern(node):
        key = json.dumps(node, sort_keys=True)
        if key not in indexes:
            indexes[key] = len(nodes)
            nodes.append(node)
        return indexes[key]

    def target(pointer):
        if not pointer.startswith('#/$defs/'):
            raise ValueError('Unresolved browser input reference ' + pointer)
        return definitions[pointer.removeprefix('#/$defs/')]

    def shape(part, *, required_tag=None):
        unknown = part.keys() - {'$ref', 'title', 'description', 'default', 'type',
            'const', 'enum', 'anyOf', 'oneOf', 'discriminator', 'properties',
            'required', 'additionalProperties', 'items'}
        if unknown:
            raise ValueError(f'Unhandled browser input keywords {unknown}')
        if '$ref' in part:
            return shape(target(part['$ref']), required_tag=required_tag)
        if 'const' in part:
            return intern(dict(kind='literal', value=part['const']))
        if 'enum' in part:
            return intern(dict(kind='union', variants=[
                intern(dict(kind='literal', value=value)) for value in part['enum']]))
        if 'oneOf' in part:
            discriminator = part['discriminator']
            choices = part['oneOf']
            if set(discriminator['mapping'].values()) != {p['$ref'] for p in choices}:
                raise ValueError('Browser input discriminator does not cover all variants')
            return intern(dict(kind='union', variants=[
                shape(choice, required_tag=discriminator['propertyName']) for choice in choices]))
        if 'anyOf' in part:
            return intern(dict(kind='union', variants=[shape(p) for p in part['anyOf']]))
        kind = part.get('type', 'any')
        if kind == 'array':
            return intern(dict(kind=kind, element=shape(part['items'])))
        if kind == 'object':
            fields = []
            # Keep the service's existing limits and decoding rules visible in the
            # published schema. The handlers retain their resource-specific HTTP errors.
            constraints = policy.get(part.get('title'), {})
            required = set(part.get('required', []))
            if required_tag:
                required.add(required_tag)
            for name, child in part.get('properties', {}).items():
                field = dict(name=name, type=shape(child), optional=name not in required)
                if name in constraints:
                    field['bounds'] = constraints[name]
                fields.append(field)
            additional = part.get('additionalProperties', True)
            extra = None if additional is False else shape({} if additional is True else additional)
            return intern(dict(kind=kind, fields=fields, additional=extra))
        if kind not in ('string', 'integer', 'number', 'boolean', 'null', 'any'):
            raise ValueError('Unexpected browser input type ' + kind)
        return intern(dict(kind=kind))

    # The native action dispatcher selects a registered action by its wire name.
    # Upstream's generic Python type has a TypeVar default that cannot go on wire.
    definitions['Action_str_Any_']['required'] = ['type']
    page = dict(limit=dict(minimum=0, maximum=100, default=20,
                           description='Zero or null selects the default of 20.'),
                order=dict(default='desc'))
    policy = {
        'Action[str, Any]': dict(type=dict(minLength=1)),
        'ThreadListParams': page, 'ItemsListParams': page,
        'AttachmentCreateParams': dict(name=dict(minLength=1), size=dict(minimum=0)),
        'InputTranscribeParams': dict(audio_base64=dict(minLength=4, maxLength=34952536,
                                                        contentEncoding='base64'),
                                      mime_type=dict(minLength=1, maxLength=255)),
    }
    definitions['InputTranscribeParams']['additionalProperties'] = False
    tag = schema['discriminator']['propertyName']
    roots = {}
    for operation, pointer in sorted(schema['discriminator']['mapping'].items()):
        part = target(pointer)
        if part['properties'][tag]['const'] != operation:
            raise ValueError('Incorrect browser operation discriminator ' + operation)
        roots[operation] = shape(part, required_tag=tag)
    message = definitions['UserMessageInput']
    aliases = dict(message=shape(message), content=shape(message['properties']['content']['items']))
    return dict(profile='q4t-openai-chatkit-browser-input-v1', roots=roots, nodes=nodes,
                aliases=aliases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    pinned = json.loads((CONTRACTS / 'openai_chatkit_browser_output_v1.json').read_bytes())
    for name, digest in pinned['sources_sha256'].items():
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != digest:
            parser.error('reviewed upstream source changed: ' + name)
    sys.path.insert(0, str(source))
    import pydantic
    from chatkit.types import ChatKitReq
    if pydantic.__version__ != pinned['pydantic']:
        parser.error('unexpected Pydantic schema generator version')
    graph = compile_requests(pydantic.TypeAdapter(ChatKitReq).json_schema(mode='validation'))
    graph.update({k: pinned[k] for k in ('repository', 'revision', 'pydantic', 'sources_sha256')})
    wire = json.dumps(graph, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n'
    if args.check:
        if DEST.read_text() != wire:
            parser.error('browser input graph drift')
    else:
        DEST.write_text(wire)


if __name__ == '__main__':
    main()
