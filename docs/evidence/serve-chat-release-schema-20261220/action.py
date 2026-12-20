"""One independent process per explicit action. No credentials in output."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from tools.examples import response_project_receipt as app


def emit(**row):
    print(json.dumps(row), flush=True)


def main():
    os.umask(0o077)
    cfg = json.load(sys.stdin)
    action = cfg['action']
    operation = Path(cfg['path'])
    client = app.chat_client.ChatClient(cfg['url'], api_key=cfg['token'], ca_file=cfg['ca'], timeout=42)
    original_open, original_read, original_save = client.opener.open, app._read_revision, app._save
    calls = []
    original_lookup = client.recover_stored_completion

    def recover(*args, **kwargs):
        answer = original_lookup(*args, **kwargs)
        assert answer.finish_reason == 'stop' and answer.message.get('refusal') is None
        content = answer.message['content']
        assert app.chat_client.load_json(content, exact_numbers=True) == {'publication_revision': 794}
        emit(content=content, response=answer.id, finish=answer.finish_reason)
        return answer

    client.recover_stored_completion = recover

    def send(req, timeout):
        assert req.get_method() == 'POST' and req.full_url == cfg['url'] + '/chat/completions'
        body = json.loads(req.data)
        tool = body['stream']
        lookup = body.pop('q4t_replay_only', False)
        expected = {'drop': 2, 'commit': 1, 'resume': 1, 'local': 0}[action]
        assert len(calls) < expected and lookup is (action != 'drop')
        assert tool is (action == 'drop' and not calls)
        intent = app._load(operation/'intent')
        expected_body = intent['call']['body'] if tool else app._load(operation/'result')['body']
        key = req.get_header('Idempotency-key')
        assert key == (intent['call']['key'] if tool else intent['answer_key'])
        assert app.store.digest(body) == app.store.digest(expected_body)
        assert intent['answer_format'] == 'json_schema'
        assert ('response_format' in body) is not tool
        if not tool:
            assert body['tool_choice'] == 'none'
            assert body['messages'][-2]['role'] == 'tool'
            assert json.loads(body['messages'][-2]['content']) == {'publication_revision': 794}
            assert body['response_format'] == dict(type='json_schema', json_schema=dict(
                name='release', strict=True, schema=dict(type='object', required=['publication_revision'],
                    properties={'publication_revision': {'type': 'integer'}}, additionalProperties=False)))
        calls.append(key)
        reply = original_open(req, timeout=timeout)
        emit(request='tool' if tool else 'answer', lookup=lookup, http=reply.status, format=body.get('response_format'),
             key=sha256(key.encode()).hexdigest(), body=app.store.digest(body))
        assert reply.status == 200
        if action == 'drop' and not tool:
            os._exit(74)  # Headers received, body deliberately unread.
        return reply

    def read(intent):
        assert action == 'drop'
        source = original_read(intent)
        emit(read=source)
        return source

    def save(path, data):
        if path.name == 'final' and action == 'commit':
            emit(before_final=data['history'])
            os._exit(74)
        original_save(path, data)

    app._save, app._read_revision = save, read
    client.opener.open = send
    job = app.ChatReleaseLookup(operation, client, structured=True, **cfg['config'])
    proof = (job.start if action == 'drop' else job.resume)(capabilities=cfg['caps'])
    assert action in ('resume', 'local')
    emit(proof=proof)


if __name__ == '__main__':
    main()
