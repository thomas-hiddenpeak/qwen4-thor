"""Run the nine captured POSTs through the pinned ChatKitServer.process entry point."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


async def replay(reference):
    from chatkit.server import ChatKitServer
    from chatkit.types import (
        AssistantMessageItem, HiddenContextItem, Page, SDKHiddenContextItem, ThreadMetadata,
    )

    class OrdinaryStore:
        def __init__(self):
            now = datetime(2026, 12, 1, tzinfo=timezone.utc)
            self.threads = [ThreadMetadata(id=f'cthr_page_{i:03}', created_at=now) for i in range(103)]
            self.items = []
            self.calls = []
            for index in range(103):
                fields = dict(id=f'ci_page_{index:03}', created_at=now, thread_id=self.threads[-1].id)
                if index in (0, 19):
                    item = HiddenContextItem(**fields, content={'phase': 'paging fixture'})
                elif index in (1, 100):
                    item = SDKHiddenContextItem(**fields, content='paging fixture')
                else:
                    item = AssistantMessageItem(**fields, content=[])
                self.items.append(item)

        def page(self, rows, limit, order, after):
            self.calls.append(dict(limit=limit, order=order, after=after))
            ordered = rows if order == 'asc' else list(reversed(rows))
            start = next(i + 1 for i, item in enumerate(ordered) if item.id == after) if after else 0
            selected = ordered[start:start + limit]
            more = start + len(selected) < len(ordered)
            return Page(data=selected, has_more=more, after=selected[-1].id if more else None)

        async def load_threads(self, *, limit, after, order, context):
            return self.page(self.threads, limit, order, after)

        async def load_thread(self, thread_id, *, context):
            return next(row for row in self.threads if row.id == thread_id)

        async def load_thread_items(self, thread_id, *, limit, after, order, context):
            if thread_id != self.threads[-1].id:
                raise ValueError(thread_id)
            return self.page(self.items, limit, order, after)

    class ReadServer(ChatKitServer):
        async def respond(self, *args):
            raise ValueError('unexpected model call')
            yield

    store = OrdinaryStore()
    server = ReadServer(store=store)
    for name, expected in reference['cases'].items():
        request = dict(type=expected['operation'], params=expected['params'])
        result = await server.process(json.dumps(request), {})
        body = json.loads(result.json)
        page = body['items'] if request['type'] == 'threads.get_by_id' else body
        output = dict(store=store.calls[-1], ids=[row['id'] for row in page['data']],
                      has_more=page['has_more'], after=page.get('after'))
        if any(value != expected[field] for field, value in output.items()):
            raise ValueError('official output drift in ' + name)
    if len(store.calls) != len(reference['cases']) or len(store.calls) != 9:
        raise ValueError('official store call count')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    source = parser.parse_args().source.resolve(strict=True)
    reference = json.loads((HERE / 'reference.json').read_bytes())
    for name, digest in reference['source'].items():
        if hashlib.sha256((source / 'chatkit' / name).read_bytes()).hexdigest() != digest:
            raise ValueError('upstream source drift in ' + name)
    sys.path.insert(0, str(source))
    asyncio.run(replay(reference))
    print('Reproduced all nine reference responses using the pinned ChatKit server.')


if __name__ == '__main__':
    main()
