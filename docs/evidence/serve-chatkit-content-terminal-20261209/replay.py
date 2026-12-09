"""Replay the published assistant events with the comparison ChatKit checkout."""
import argparse
import asyncio
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace


class EmptyStore:
    async def load_thread_items(self, *args):
        from chatkit.types import Page
        return Page(data=[], has_more=False, after=None)


class RecordedRun:
    def __init__(self, events, adapter):
        self.events = events
        self.adapter = adapter

    async def stream_events(self):
        for raw in self.events:
            event = self.adapter.validate_python(raw)
            if event.type != raw['type']:
                raise ValueError(f"SDK changed the event type {raw['type']}")
            yield SimpleNamespace(type='raw_response_event', data=event)


async def project(events, adapter):
    from chatkit.agents import AgentContext, stream_agent_response
    from chatkit.server import ChatKitServer
    from chatkit.types import ThreadMetadata

    thread = ThreadMetadata(id='cthr_replay', created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    context = AgentContext(thread=thread, store=EmptyStore(), request_context={})
    result = []
    async for event in stream_agent_response(context, RecordedRun(events, adapter)):
        row = json.loads(ChatKitServer._serialize(None, event))
        if row['type'] == 'thread.item.updated':
            result.append(dict(type=row['type'], item_id=row['item_id'], update=row['update']))
        elif row['type'] in ('thread.item.added', 'thread.item.done') and row['item']['type'] == 'assistant_message':
            result.append(dict(type=row['type'], item_id=row['item']['id'], content=row['item']['content']))
        else:
            raise ValueError(f"Unexpected browser event {row['type']}")
    return result


async def verify(root):
    directory = Path(__file__).resolve().parent
    receipt = json.loads((directory / 'terminal.json').read_bytes())
    sha = lambda data: hashlib.sha256(data).hexdigest()
    sys.path.insert(0, str(root.resolve(strict=True)))
    import chatkit.agents
    from openai.types.responses import ResponseStreamEvent
    from pydantic import TypeAdapter

    if sha(Path(chatkit.agents.__file__).read_bytes()) != receipt['reference']['converter_sha256']:
        raise ValueError('The ChatKit converter differs from the recorded source')
    raw = (directory / 'message-events.json.gz').read_bytes()
    if sha(raw) != receipt['capture_sha256']:
        raise ValueError('The published Responses capture has changed')
    cases = json.loads(gzip.decompress(raw))
    adapter = TypeAdapter(ResponseStreamEvent)
    for capture, expected in zip(cases, receipt['cases'], strict=True):
        if capture['label'] != expected['label'] or capture['response_id'] != expected['response_id']:
            raise ValueError('Capture and receipt identify different requests')
        events = capture['events']
        done, = [i for i, event in enumerate(events) if event['type'] == 'response.output_text.done']
        if events[done]['sequence_number'] != expected['done_input_sequence']:
            raise ValueError('Stored text completion moved')
        for name, rows in [('prefix', events[:done + 1]), ('full', events)]:
            actual = await project(rows, adapter)
            encoded = json.dumps(actual, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
            reference = expected['after'][name]
            if len(actual) != reference['browser_events'] or sha(encoded) != reference['sha256']:
                raise ValueError(f"Projection differs for {capture['label']} {name}")
    print(f'{len(cases)} complete streams and {len(cases)} text-completion prefixes matched.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('chatkit_source', type=Path)
    asyncio.run(verify(parser.parse_args().chatkit_source))
