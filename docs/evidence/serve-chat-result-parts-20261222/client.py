"""Capture exact SDK requests for the newly assembled Chat follow-ups."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

root, mode = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, str(root))
from tools.examples import chat_client as client
assert Path(client.__file__).resolve() == root/'tools/examples/chat_client.py'

sent = []


def receive(request):
    assert request.method == 'POST' and str(request.url) == 'https://fixture.invalid/v1/chat/completions'
    sent.append(json.loads(request.content))
    return httpx.Response(200, json=sample['reply'])


results = {}
with openai.OpenAI(api_key='fixture', base_url='https://fixture.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(receive))) as sdk:
    for name, sample in json.load(sys.stdin).items():
        before = deepcopy(sample)
        turn = client.parse_completion(sample['reply'], preserve_tool_arguments=sample['error'])
        args = sample['prefix'], turn, sample['results']
        append = client.append_tool_errors if sample['error'] else client.append_tool_results
        if sample['error']:
            try:
                client.append_tool_results(*args, native_text_parts=True) if mode=='new' else client.append_tool_results(*args)
            except client.ProtocolError:
                pass
            else:
                raise AssertionError('malformed arguments authorized')
        row = {}
        for label in (['default','native'] if mode == 'new' else ['default']):
            try:
                assembled = append(*args, **({'native_text_parts':True} if label=='native' else {}))
            except client.ProtocolError:
                row[label] = 'rejected'
            else:
                assert assembled == sample['body']['messages']
                row[label] = 'accepted'
        if mode == 'new' and row['native'] == 'accepted':
            assert not sent
            sdk.chat.completions.create(model=sample['body']['model'], messages=assembled)
            row['wire'], = sent
            sent.clear()
        if 'pages' in sample:
            row['read'] = client.restore_stored_messages(sample['cid'], sample['pages'])
            try:
                client.restore_stored_messages(sample['cid'], sample['bad'])
            except client.ProtocolError:
                row['damaged'] = 'rejected'
            else:
                raise AssertionError('changed input accepted')
        assert sample == before
        results[name] = row
print(json.dumps(dict(version=openai.__version__, observations=results)))
