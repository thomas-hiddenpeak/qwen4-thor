"""Replay browser response captures through the reviewed ChatKit serializer."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

CONTRACT = (Path(__file__).resolve().parents[2] /
            'src/server/contracts/openai_chatkit_browser_output_v1.json')
SERVER_SHA256 = '198261a407ab8f0d8a2fc6c0e44d9f42888617d2f6ea7a18c5185a39eb6adc3d'
SHAPES = ('events', 'item', 'thread', 'threads', 'items', 'action')


def first_difference(actual, expected, path=()):
    if isinstance(actual, dict) and isinstance(expected, dict):
        for name in sorted(actual.keys() | expected.keys()):
            child = (*path, name)
            if name not in actual:
                return child, 'missing field'
            if name not in expected:
                return child, 'extra field'
            difference = first_difference(actual[name], expected[name], child)
            if difference:
                return difference
    elif isinstance(actual, list) and isinstance(expected, list):
        if len(actual) != len(expected):
            return path, 'different array length'
        for index, (left, right) in enumerate(zip(actual, expected)):
            difference = first_difference(left, right, (*path, index))
            if difference:
                return difference
    elif actual != expected or isinstance(actual, bool) != isinstance(expected, bool):
        return path, 'different JSON value'
    return None


def pointer(parts):
    return ''.join('/' + str(key).replace('~', '~0').replace('/', '~1') for key in parts)


def load_reference(source):
    contract = json.loads(CONTRACT.read_bytes())
    expected = {**contract['sources_sha256'], 'chatkit/server.py': SERVER_SHA256}
    for path, digest in expected.items():
        if hashlib.sha256((source / path).read_bytes()).hexdigest() != digest:
            raise ValueError(f'upstream source digest differs for {path}')
    sys.path.insert(0, str(source))
    from chatkit.server import ChatKitServer
    from chatkit.types import (HiddenContextItem, Page, SDKHiddenContextItem,
                               SyncCustomActionResponse, Thread, ThreadCreatedEvent,
                               ThreadItem, ThreadItemDoneEvent, ThreadStreamEvent,
                               ThreadUpdatedEvent)
    import pydantic

    if pydantic.__version__ != contract['pydantic']:
        raise ValueError(f"this contract was extracted with pydantic {contract['pydantic']}")
    shapes = dict(events=ThreadStreamEvent, item=ThreadItem, thread=Thread,
                  threads=Page[Thread], items=Page[ThreadItem], action=SyncCustomActionResponse)
    def project(shape, value):
        def public_thread(thread):
            return ChatKitServer._to_thread_response(None, thread)

        hidden = (HiddenContextItem, SDKHiddenContextItem)
        if shape == 'thread':
            value = public_thread(value)
        elif shape == 'threads':
            value.data = [public_thread(thread) for thread in value.data]
        elif shape == 'items':
            value.data = [item for item in value.data if not isinstance(item, hidden)]
        elif isinstance(value, (ThreadCreatedEvent, ThreadUpdatedEvent)):
            value.thread = public_thread(value.thread)
        elif isinstance(value, ThreadItemDoneEvent) and isinstance(value.item, hidden):
            raise ValueError('hidden completion has no browser event')
        return json.loads(ChatKitServer._serialize(None, value))

    adapters = {name: pydantic.TypeAdapter(model) for name, model in shapes.items()}
    return contract['revision'], adapters, project


def use_template_widgets(model, raw):
    """Use the official dynamic type at widget fields of an already validated response."""
    from chatkit.types import WidgetComponentUpdated, WidgetItem, WidgetRootUpdated
    from chatkit.widgets import DynamicWidgetComponent, DynamicWidgetRoot
    from pydantic import BaseModel

    if isinstance(model, (WidgetItem, WidgetRootUpdated)):
        model.widget = DynamicWidgetRoot.model_validate(raw['widget'])
        return True
    if isinstance(model, WidgetComponentUpdated):
        model.component = DynamicWidgetComponent.model_validate(raw['component'])
        return True
    found = False
    if isinstance(model, BaseModel) and isinstance(raw, dict):
        # Traverse typed envelopes and pages. User data stays opaque.
        for name in ('thread', 'items', 'data', 'item', 'updated_item', 'update'):
            if (name in raw and name in type(model).model_fields and
                    use_template_widgets(getattr(model, name), raw[name])):
                found = True
    elif isinstance(model, list) and isinstance(raw, list) and len(model) == len(raw):
        for item, wire in zip(model, raw, strict=True):
            if use_template_widgets(item, wire):
                found = True
    return found


def check(raw, shape, adapter, project):
    from openai._streaming import SSEDecoder
    from pydantic import ValidationError

    decoder = None
    values = (raw,)
    if shape == 'events':
        decoder = SSEDecoder()
        values = (event.data for event in decoder.iter_bytes(iter([raw])) if event.data)
    count = 0
    for count, data in enumerate(values, 1):
        actual = json.loads(data)
        try:
            typed = adapter.validate_python(actual)
        except ValidationError as error:
            problem = error.errors(include_input=False, include_url=False)[0]
            raise ValueError(f"object {count} {pointer(problem['loc'])}: {problem['type']}") from None
        expected = project(shape, typed)
        difference = first_difference(actual, expected)
        if difference:
            # A strict component and a template component can both validate the
            # same JSON. Only the template preserves custom non-null fields.
            # Compare the actual official serialization in either case.
            alternative = adapter.validate_python(actual)
            try:
                template = use_template_widgets(alternative, actual)
            except ValidationError:
                template = False
            if template:
                difference = first_difference(actual, project(shape, alternative))
        if difference:
            path, reason = difference
            raise ValueError(f'object {count} {pointer(path)}: {reason}')
    if decoder:
        pending = decoder.decode('')
        if pending and pending.data:
            raise ValueError('capture ends before the final event delimiter')
    if not count:
        raise ValueError('capture contains no JSON objects')
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='reviewed upstream chatkit-python tree')
    parser.add_argument('shape', choices=SHAPES)
    parser.add_argument('captures', type=Path, nargs='+')
    args = parser.parse_args()
    try:
        revision, shapes, project = load_reference(args.source.resolve(strict=True))
        rows = []
        for capture in args.captures:
            raw = capture.read_bytes()
            try:
                count = check(raw, args.shape, shapes[args.shape], project)
            except ValueError as error:
                raise ValueError(f'{capture.name}: {error}') from None
            rows.append(dict(file=capture.name, sha256=hashlib.sha256(raw).hexdigest(), objects=count))
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(dict(upstream=revision, shape=args.shape, captures=rows), indent=2))


if __name__ == '__main__':
    main()
