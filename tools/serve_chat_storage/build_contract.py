"""Stored Chat shapes; official wire roles differ from the SDK's assistant type."""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def replay_only():
    return dict(const=True, description=(
        'q4t lookup only. Requires the original Idempotency-Key and the same '
        'client, request target and body. Never starts a new write.'))


def metadata():
    return dict(anyOf=[dict(type='null'), dict(type='object', maxProperties=16,
        propertyNames=dict(maxLength=64),
        additionalProperties=dict(type='string', maxLength=512))])


def definitions():
    from tools.serve_protocol.build_contract import (
        ascii_identifier, audio_part_limit, file_part_limit, legacy_tool_exclusion)

    def rewrite(value):
        if isinstance(value, dict):
            return {key: child.replace('#/$defs/', '#/$defs/chat_')
                    if key == '$ref' and isinstance(child, str) else rewrite(child)
                    for key, child in value.items()}
        if isinstance(value, list):
            return [rewrite(child) for child in value]
        return value

    transport = json.loads((ROOT/'docs/serve-transport-v1.schema.json').read_text())
    result = {'chat_'+key: rewrite(value) for key, value in transport['$defs'].items()}
    ref = lambda name: {'$ref': '#/$defs/'+name}
    def obj(properties, required=()):
        return dict(type='object', properties=properties, required=list(required),
                    additionalProperties=False)
    identifier = ascii_identifier()
    query = dict(after=identifier, limit=dict(type='integer', minimum=1, maximum=100,
                 default=20), order=dict(enum=['asc', 'desc'], default='asc'))
    result['stored_chat_query'] = obj(dict(query, model=dict(type='string'),
                                          metadata=metadata()))
    condition = dict(type='string', minLength=32, maxLength=32, pattern='^[0-9a-f]{32}$',
                     description='Optional q4t history ID from creation, keyed replay or a stored Chat GET. '
                                 'A different or untagged history returns 409 before mutation.')
    result['stored_chat_item_query'] = obj(dict(q4t_history_id=condition))
    result['stored_chat_messages_query'] = obj(dict(query, q4t_history_id=condition))
    result['stored_chat_update'] = obj(
        dict(metadata=metadata(), q4t_replay_only=replay_only()), ('metadata',))
    result['stored_chat'] = ref('chat_completion')
    result['stored_chat_deleted'] = obj(dict(id=identifier,
        object=dict(const='chat.completion.deleted'), deleted=dict(const=True)),
        ('id', 'object', 'deleted'))
    # Original input messages, not the generated assistant output. Preserve
    # fields as accepted by the shared message contract, including tool links.
    message = json.loads((ROOT/'docs/serve-vision-request-v1.schema.json').read_text())
    # The public stored message projection adds IDs, nullable names, text plus
    # original multimodal parts. Keep the shared tool-call definitions intact.
    def message_rewrite(value):
        if isinstance(value, dict):
            return {key: child.replace('#/$defs/', '#/$defs/chat_input_')
                    if key == '$ref' and isinstance(child, str) else message_rewrite(child)
                    for key, child in value.items()}
        if isinstance(value, list):
            return [message_rewrite(child) for child in value]
        return value
    for name in ('message', 'textPart', 'refusalPart', 'historyCall',
                 'imagePart', 'videoPart', 'filePart', 'audioPart', 'cacheBreakpoint'):
        shape = message['$defs'][name]
        result['chat_input_'+name] = message_rewrite(shape)
    props = copy.deepcopy(message['$defs']['message']['properties'])
    props = message_rewrite(props)
    # Standard stored parts always carry a discriminator and object-shaped URLs.
    parts = ('textPart', 'imagePart', 'filePart', 'audioPart')
    wire_parts = []
    for name in parts:
        shape = dict(allOf=[ref('chat_input_'+name)], required=['type'])
        if name == 'imagePart':
            shape['properties'] = dict(image_url=dict(type='object'))
        wire_parts.append(shape)
    audio = message['properties']['messages']['x-q4t-audio-items']
    files = message['properties']['messages']['x-q4t-file-sources']
    props.update(id=identifier, name=dict(type=['string', 'null']),
                 content=dict(type=['string', 'null']),
                 content_parts=dict(anyOf=[dict(type='null'),
                     dict(type='array', **audio_part_limit(audio['limit']), items=dict(oneOf=wire_parts))]))
    props['original_content_parts'] = dict(type='array', minItems=1, **audio_part_limit(audio['limit']), items=dict(
        oneOf=[ref('chat_input_'+name) for name in (*parts, 'videoPart', 'refusalPart')]))
    stored = obj(props, ('id', 'role', 'content', 'content_parts'))
    # A page may split calls from results. Only enforce rules local to a row.
    stored['x-q4t-assistant-history'] = 'stored'
    stored['x-q4t-stored-projection'] = True
    # A projected video can contribute dozens of visible image parts. Only
    # its original source array participates in file expansion admission.
    stored['allOf'] = [legacy_tool_exclusion(), {
        'if': dict(required=['original_content_parts']),
        'then': dict(properties=dict(original_content_parts=file_part_limit(files['limit']))),
        'else': dict(properties=dict(content_parts=file_part_limit(files['limit'])))}]
    refusal = ref('chat_input_refusalPart')
    stored['if'] = dict(required=['original_content_parts'], properties=dict(
        original_content_parts=dict(contains=refusal)))
    # An explicit top-level refusal can differ from the original fragments.
    stored['then'] = dict(required=['refusal'], properties=dict(
        role=dict(const='assistant'), refusal=dict(type='string'),
        original_content_parts=dict(items=dict(oneOf=[ref('chat_input_textPart'), refusal]))))
    result['stored_chat_message'] = stored
    for name, item in [('stored_chat_list', 'stored_chat'),
                       ('stored_chat_messages', 'stored_chat_message')]:
        result[name] = obj(dict(object=dict(const='list'), data=dict(type='array',
            maxItems=100, items=ref(item)), first_id=dict(type=['string', 'null']),
            last_id=dict(type=['string', 'null']), has_more=dict(type='boolean')),
            ('object', 'data', 'first_id', 'last_id', 'has_more'))
        result[name]['x-q4t-stored-page'] = item
    result['stored_chat_messages']['properties']['data']['x-q4t-visual-items'] = dict(
        source='stored', limit=message['x-q4t']['max_media_items'])
    result['stored_chat_messages']['properties']['data']['x-q4t-audio-items'] = dict(audio, source='stored')
    result['stored_chat_messages']['properties']['data']['x-q4t-file-sources'] = dict(files, source='stored')
    return result
