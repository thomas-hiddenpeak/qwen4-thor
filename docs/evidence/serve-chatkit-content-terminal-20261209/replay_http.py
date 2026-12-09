"""Compare the recorded browser SSE with the official ChatKit message projection."""
import argparse
import asyncio
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def browser_message(events, item_id):
    result = []
    for event in events:
        if event.get('item_id') == item_id:
            result.append(dict(type=event['type'], item_id=item_id,
                               update=event['update']))
        elif event.get('item', {}).get('id') == item_id:
            result.append(dict(type=event['type'], item_id=item_id,
                               content=event['item']['content']))
    return result


async def check(directory, chatkit):
    from openai.types.responses import ResponseStreamEvent
    from pydantic import TypeAdapter

    sys.path.insert(0, str(chatkit.resolve(strict=True)))
    sys.path.insert(0, str(directory))
    import chatkit.agents
    from replay import project

    receipt = json.loads((directory / 'business.json').read_bytes())
    if sha(Path(chatkit.agents.__file__).read_bytes()) != receipt['reference']['converter_sha256']:
        raise ValueError('The ChatKit converter differs from the recorded source')
    archive = receipt['archive']
    payload = (directory / archive['file']).read_bytes()
    if sha(payload) != archive['sha256']:
        raise ValueError('The browser capture differs from the receipt')
    total = 0
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        if tar.getnames() != sorted(archive['members']):
            raise ValueError('Unexpected browser archive members')
        files = {}
        for name, digest in archive['members'].items():
            data = tar.extractfile(name).read()
            if sha(data) != digest:
                raise ValueError(f'Changed archive member {name}')
            files[name] = data

    for role, observation in receipt['roles'].items():
        events = json.loads(files[role + '/public-events.json'])['events']
        frames = [json.loads(line[6:]) for line in files[role + '/browser-stream.wire'].splitlines()
                  if line.startswith(b'data: ')]
        item_id = observation['item']
        native = browser_message(frames, item_id)
        end, = [i for i, e in enumerate(events) if e['type'] == 'response.output_text.done']
        adapter = TypeAdapter(ResponseStreamEvent)
        expected = await project(events, adapter)
        prefix = await project(events[:end + 1], adapter)
        if native != expected or native[:len(prefix)] != prefix:
            raise ValueError(f'{role} returned a different message projection')
        if len(prefix) != observation['canonical_prefix_frames'] or len(native) != observation['matched_assistant_frames']:
            raise ValueError(f'{role} returned a different event count')
        update = prefix[-1]['update']
        if update['type'] != 'assistant_message.content_part.done' or update['content']['annotations'] != []:
            raise ValueError(f'{role} did not end the text at the canonical event')
        history = json.loads(files[role + '/browser-history.wire'])['data']
        management = json.loads(files[role + '/sdk-history.wire'])['data']
        item, = [i for i in history if i['id'] == item_id]
        managed, = [i for i in management if i['id'] == item_id]
        part, = item['content']
        annotation, = part['annotations']
        expected_url = {'type': 'url', 'source': {'type': 'url', 'url': annotation['source']['url']}}
        if native[-1]['content'] != item['content'] or managed['content'] != [
                {'type': 'output_text', 'text': part['text'], 'annotations': [expected_url]}]:
            raise ValueError(f'{role} returned a different stored citation')
        foreign = json.loads(files[role + '/foreign-history.wire'])
        if foreign['error']['code'] != 'object_not_found' or observation['statuses'][-1] != 404:
            raise ValueError(f'{role} returned an unexpected foreign read result')
        total += len(native)
        print(f'{role} matched {len(native)} message frames and the {len(prefix)}-frame prefix')
    if total != receipt['official_matched_full']:
        raise ValueError('Unexpected total message count')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('chatkit_source', type=Path)
    parser.add_argument('--directory', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    asyncio.run(check(args.directory.resolve(strict=True), args.chatkit_source))
