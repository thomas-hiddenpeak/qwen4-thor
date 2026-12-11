"""Replay recorded native and packaged ChatKit traffic with the reviewed server."""
import argparse
import asyncio
import base64
import gzip
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys
from types import SimpleNamespace


def digest(data):
    return hashlib.sha256(data).hexdigest()


def cases(evidence, name):
    public = json.loads((evidence / (name + '.json')).read_bytes())
    raw = (evidence / (name + '.http.json.gz')).read_bytes()
    if digest(raw) != public['capture_sha256']:
        raise ValueError('changed HTTP capture: ' + name)
    for role, group in json.loads(gzip.decompress(raw))['runs'].items():
        profiles = group if name == 'device' else {'service': group}
        for profile, row in profiles.items():
            yield '/'.join((name, role, profile)), row


def body(row, label):
    raw = base64.b64decode(row['bodies'][label], validate=True)
    exchange, = (entry for entry in row['sdk']['exchanges'] if entry['label'] == label)
    if not (exchange['status'] == 200 and exchange['saved_original']
            and digest(raw) == exchange['response_sha256']):
        raise ValueError('expected an original successful response for ' + label)
    return raw


async def receipt(server, request_type, row):
    observed = []
    async def accept(thread, items, kind, context):
        observed.append((thread, items, kind))
    sdk = row['sdk']
    target = (sdk['thread'], [sdk['item']], sdk['kind'])
    request = request_type.model_validate({'type': 'items.feedback', 'params': {
        'thread_id': target[0], 'item_ids': target[1], 'kind': target[2]}})
    wire = await server._process_non_streaming(SimpleNamespace(add_feedback=accept), request, None)
    if observed != [target]:
        raise ValueError('official handler received a different feedback target')
    return wire


def check(evidence, source):
    repo = evidence.resolve().parents[2]
    sys.path.insert(0, str(repo))
    from tools.serve_responses import replay_chatkit_browser as browser
    revision, adapters, project = browser.load_reference(source)
    from chatkit.server import ChatKitServer
    from chatkit.types import ItemsFeedbackReq
    result = {}
    control = None
    for mode in ('device', 'managed'):
        for label, row in cases(evidence, mode):
            events = [browser.check(body(row, phase), 'events', adapters['events'], project)
                      for phase in ('browser-call', 'browser-stream')]
            history = body(row, 'browser-history')
            pages = browser.check(history, 'items', adapters['items'], project)
            official = asyncio.run(receipt(ChatKitServer, ItemsFeedbackReq, row))
            if any(body(row, vote) != official for vote in ('visible-vote', 'repeat-vote')):
                raise ValueError('feedback response differs from the official handler')
            result[label] = dict(tool_events=events[0], answer_events=events[1],
                                 history_pages=pages, history_items=len(json.loads(history)['data']),
                                 feedback_receipts=2)
            if control is None:
                control = json.loads(history)
    expected = {f'device/{role}/{profile}' for role in ('primary', 'fallback')
                for profile in ('primary', 'light')}
    expected.update(f'managed/{role}/service' for role in ('primary', 'fallback'))
    if result.keys() != expected or not control:
        raise ValueError('expected four native and two installed sessions')
    sample = control['data'][0]
    controls = []
    for kind in ('hidden_context_item', 'sdk_hidden_context'):
        hidden = dict(type=kind, id='receipt_control', thread_id=sample['thread_id'],
                      created_at=sample['created_at'], content='control')
        page = {**control, 'data': [*control['data'], hidden]}
        # These are valid stored items. The official browser projection must remove them.
        adapters['items'].validate_python(page)
        try:
            browser.check(json.dumps(page).encode(), 'items', adapters['items'], project)
        except ValueError as error:
            if '/data' not in str(error):
                raise
        else:
            raise ValueError('browser exposed ' + kind)
        controls.append(kind)
    inputs = [repo / 'tools/serve_responses/replay_chatkit_browser.py',
              repo / 'src/server/contracts/openai_chatkit_browser_output_v1.json']
    inputs.extend(evidence / (mode + suffix) for mode in ('device', 'managed')
                  for suffix in ('.json', '.http.json.gz'))
    return dict(reference_revision=revision, official_server_sha256=browser.SERVER_SHA256,
                pydantic=importlib.metadata.version('pydantic'),
                openai=importlib.metadata.version('openai'), sessions=result,
                inputs={str(path.resolve().relative_to(repo)): digest(path.read_bytes())
                        for path in inputs}, hidden_controls=controls, additional_model_starts=0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='reviewed chatkit-python source checkout')
    parser.add_argument('--evidence', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    print(json.dumps(check(args.evidence, args.source.resolve(strict=True)), indent=2))
