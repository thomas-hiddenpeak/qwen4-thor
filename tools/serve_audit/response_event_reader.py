"""Consume retained Responses SSE through the installed public Python SDK."""
import importlib.metadata
import json
import sys
from typing import get_args

import openai


def model_type(model):
    if isinstance(model, dict):
        return {}
    field = type(model).model_fields.get('type')
    tags = list(get_args(field.annotation)) if field else []
    return {'model': type(model).__name__, 'declared_tags': tags}


def read(client, name, compact=False, event_type=None):
    observed = []
    failure = None
    try:
        if compact:
            from tools.serve_responses.compact_client import CompactStreamEvent
            event_type = CompactStreamEvent
        if event_type is not None:
            raw = client.responses.with_raw_response.create(model='thor-replay', input=name, stream=True)
            stream = raw.parse(to=openai.Stream[event_type])
        else:
            stream = client.responses.create(model='thor-replay', input=name, stream=True)
        with stream:
            for event in stream:
                value = event if isinstance(event, dict) else event.model_dump(
                    mode='json', exclude_unset=True, by_alias=True, warnings=False)
                entry = dict(value=value, **model_type(event))
                if compact and value['type'] in {'response.output_item.added', 'response.output_item.done'}:
                    entry['item_type'] = model_type(event.item)
                if compact and value['type'] == 'response.completed':
                    entry['output_types'] = [model_type(item) for item in event.response.output]
                observed.append(entry)
    except openai.APIError as exc:
        failure = {'api_error': True, 'class': type(exc).__name__,
                   'code': exc.code, 'message': exc.message}
    return {'events': observed, 'error': failure}


if __name__ == '__main__':
    plan = json.load(sys.stdin)
    version = 'python-' + importlib.metadata.version('openai')
    with openai.OpenAI(api_key='local-replay', base_url=plan['base'], max_retries=0) as client:
        results = {case: read(client, case) for case in plan['cases']}
        observations = {'sdk': version, 'cases': results}
        if 'compaction' in plan['cases']:
            observations['compact_reader'] = read(client, 'compaction', compact=True)
        if plan.get('compatible_cases'):
            from tools.serve_responses.compact_client import CompatibleStreamEvent
            observations['compatible_reader'] = {
                name: read(client, name, event_type=CompatibleStreamEvent) for name in plan['compatible_cases']}
            members = get_args(get_args(CompatibleStreamEvent)[0])
            observations['declared_events'] = sorted(tag for model in members
                for tag in get_args(model.model_fields['type'].annotation))
    print(json.dumps(observations,
                     ensure_ascii=False, separators=(',', ':')))
