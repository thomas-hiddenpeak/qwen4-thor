"""Use real reply bytes. Edit the caller's dictionary only after wire encoding."""
from copy import deepcopy
from email.message import Message
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock

sys.path.insert(0, sys.argv[1])
import chat_client as client


def rows(name):
    return json.loads(gzip.decompress((Path(sys.argv[2]) / name).read_bytes()))


single, pair, _ = rows('audio-http.json.gz')
pdf = rows('combined-http.json.gz')[0]


def read(request, reply, edit):
    api = client.ChatClient('http://localhost')
    api.opener = MagicMock()
    raw = reply['response'].encode()
    assert sha256(raw).hexdigest() == reply['response_sha256']
    sent = request['request']
    body = deepcopy(sent['request'])
    plan = json.loads(raw)

    def after_encoding(out, timeout):
        assert json.loads(out.data) == sent and out.full_url.endswith('/chat/preflight')
        if edit == 'reuse':
            body.clear()
            body.update(deepcopy(reply['request']['request']))
        elif edit == 'model':
            body['model'] = 'next/voice'
        elif edit == 'drop_model':
            body.pop('model')
        elif edit == 'remove_part':
            body['messages'][0]['content'].pop()
        elif edit == 'change_type':
            body['messages'][0]['content'][-1]['type'] = 'input_audio'
        elif edit == 'next_role':
            body['messages'][0]['role'] = 'assistant'
        else:
            assert edit == 'none'
        response = BytesIO(raw)
        response.status, response.headers = 200, Message()
        response.headers['Content-Type'] = 'application/json'
        return response

    api.opener.open.side_effect = after_encoding
    try:
        result = api.preflight(body, include_prompt=sent['include_prompt'],
                               include_token_ids=sent['include_token_ids'])
        assert result == plan
        outcome = 'accepted'
    except client.ProtocolError as exc:
        outcome = str(exc)
    api.opener.open.assert_called_once()
    return outcome


report = {}
for name, row in [('single',single), ('pair',pair), ('pdf',pdf)]:
    for edit in ['none','model','drop_model'] + (['change_type'] if name=='pdf' else ['remove_part','next_role']):
        report[name+'/'+edit] = read(row,row,edit)
for label, request, reply in [('pair_to_single',pair,single),('single_to_pair',single,pair),
                              ('pair_to_pdf',pair,pdf),('pdf_to_pair',pdf,pair)]:
    for edit in ('none', 'reuse'):
        report[label+'/'+edit] = read(request,reply,edit)
for name, row in [('single',single), ('pair',pair), ('pdf',pdf)]:
    request = deepcopy(row)
    request['request']['request']['model']='replaced/voice'
    for edit in ['none','reuse','drop_model']:
        report[name+'_wrong_alias/'+edit]=read(request,row,edit)
print(json.dumps(report, indent=2))
