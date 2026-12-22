"""Offline mixed pages. A lazy result list can refresh between traversals."""
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd() / 'tools/examples'))
import chat_client as chat


class Batch(list):
    def __init__(self, first, second):
        super().__init__(first)
        self.second = second
        self.reads = 0

    def __iter__(self):
        self.reads += 1
        return super().__iter__() if self.reads == 1 else iter(self.second)


results = {}
for key, (cid, pages, later) in json.load(sys.stdin).items():
    before = deepcopy([pages, later])
    if key.startswith('bytes-'):
        bill = sum(len(chat.dump_json(page).encode()) for page in pages)
        pages[1]['data'][-1]['content'] += 'a' * (2**25 - bill + int(key[-1]))
    batch = Batch(pages[1]['data'], later) if later else None
    second = dict(pages[1], data=batch) if batch else pages[1]
    try:
        messages = chat.restore_stored_messages(cid, [pages[0], second], expected_count=6)
    except chat.ProtocolError:
        result = 'invalid'
    else:
        assert len(messages) == 6 and messages[4]['tool_call_id'] == messages[3]['tool_calls'][0]['id']
        assert messages[1]['role'] == 'assistant' and messages[1]['content'] == before[0][0]['data'][1]['original_content_parts']
        value = messages[2]['content']
        result = [messages[4]['content'], value[0]['input_audio']['data'] if isinstance(value, list) else None]
        messages[3]['tool_calls'][0]['id'] = 'edited'
    if not key.startswith('bytes-'):
        assert [pages, later] == before
    results[key] = [result, batch.reads if batch else 0]
print(json.dumps(results))
