"""Mix prior HTTPS lookups and single-field changes to native append receipts."""
from copy import deepcopy
from pathlib import Path
import json
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-stored-write-client-20261217'


def mutations():
    program = dict(type='program', caller_id='other')
    for name, changes in {
        'direct': [(0, 'caller', program), (1, 'caller', program), (0, 'async', False),
                   (0, 'async', 1), (0, 'async', None), (0, 'status', 'incomplete'),
                   (1, 'status', 'in_progress'), (1, 'name', 'write'), (0, 'namespace', 'other')],
        'program': [(0, 'caller.caller_id', 'other'), (1, 'caller', dict(type='direct'))],
        'implicit': [(1, 'call_id', 'other'), (1, 'call_id', None), (1, 'call_id', ''),
                     (1, 'namespace', 'bad'), (0, 'caller', program)],
        'parallel': [(2, 'call_id', 'one'), (3, 'call_id', 'two')],
        'mixed': [(2, 'call_id', 'two'), (3, 'call_id', 'one')],
        'status': [(0, 'status', 'completed')],
        'custom': [(0, 'status', 'completed'), (1, 'created_by', 'other'),
                   (0, 'caller', program), (1, 'caller', program), (0, 'input', 'other')],
        'array': [(1, 'output.0.text', '43')],
        'file': [(0, 'content.0.file_id', 'file_b'), (0, 'content.0.file_data', 'Qg==')],
        'bytes': [(0, 'content.0.filename', 'b.txt'), (0, 'content.0.file_data', 'Qg==')],
        'image_file': [(0, 'content.0.file_id', 'file_b'), (0, 'content.0.detail', 'low')],
        'hidden': [(0, 'content.0.image_url', 'private'), (0, 'content.0.detail', 'high'),
                   (1, 'content.0.logprobs', [1]), (1, 'content.0.annotations.0.index', True)],
        'visible': [(0, 'content.0.image_url', None), (0, 'content.0.image_url', 'other'),
                    (1, 'content.0.logprobs.0.bytes.0', 66), (1, 'content.0.logprobs', []),
                    (1, 'content.0.annotations.0.file_id', 'file_b')],
        'scores': [(0, 'content.0.image_url', 'other'), (1, 'content.0.logprobs.0.logprob', -1)],
        'default': [(0, 'content.0.logprobs', None)],
        'history': [(0, 'call_id', None)],
        'ref': [(1, 'call_id', 'other')],
        'existing': [(1, 'call_id', '')],
        'late': [(3, 'call_id', 'one')],
        'explicit_program': [(1, 'caller', program)],
        'custom_parent': [(0, 'caller.caller_id', 'bad')],
        'async_false': [(0, 'async', 0), (0, 'async', True)],
        'approval': [(0, 'server_label', 'other'), (1, 'approve', True), (1, 'approve', 0),
                     (1, 'approval_request_id', 'wrong'), (1, 'request_id', 'wrong')],
        'mcp': [(0, 'tools.0.name', 'write'), (1, 'output', 'changed'), (1, 'status', 'failed')],
        'search': [(0, 'execution', 'server'), (0, 'arguments', {'q': 'wrong'}),
                   (1, 'tools.0.output_schema.type', 'null'), (1, 'tools.0.strict', False)],
        'declare': [(0, 'tools.0.name', 'other'), (0, 'tools.0.parameters', {})],
        'private': [(0, 'tools.0.headers', {'X-Test': 'public-fixture'}),
                    (0, 'tools.0.authorization', 'fixture'), (0, 'tools.0.server_url', 'https://other.invalid/')],
        'sandbox': [(0, 'tools.0.container.network_policy.domain_secrets', [{'value': 'fixture'}]),
                    (0, 'tools.0.container.network_policy.allowed_domains.0', 'other.invalid')],
        'shell': [(0, 'action.commands.0', 'other'), (0, 'action.timeout_ms', 1),
                  (1, 'output.0.outcome.exit_code', False), (1, 'output.0.stdout', 'wrong')],
        'patch': [(0, 'operation.path', 'other'), (1, 'status', 'completed'), (1, 'output', 'wrong')],
        'local': [(0, 'action.env.LANG', 'en'), (1, 'call_id', ''), (1, 'output', 'wrong')],
        'program_run': [(0, 'code', 'other'), (0, 'fingerprint', 'bad'), (1, 'result', 'wrong')],
        'reason': [(0, 'encrypted_content', 'opaque')],
        'reason_full': [(0, 'encrypted_content', None)],
        'screen': [(0, 'output.image_url', 'bad'), (0, 'acknowledged_safety_checks', [])],
        'screen_full': [(0, 'output.image_url', 'bad')],
        'code': [(0, 'outputs', []), (0, 'container_id', 'bad')],
        'code_full': [(0, 'outputs.0.logs', '8'), (0, 'code', 'other')],
        'search_files': [(0, 'results', []), (0, 'queries.0', 'bad')],
        'search_files_full': [(0, 'results.0.file_id', 'file_b')],
        'web': [(0, 'action.sources', []), (0, 'action.query', 'bad')],
        'web_full': [(0, 'action.sources.0.url', 'https://other.invalid')],
        'local_history': [(0, 'output', 'wrong'), (0, 'call_id', None)],
        'code_history': [(0, 'code', 'other'), (0, 'outputs', 'oops')],
        'seal': [(0, 'error.content.code', 'approved'), (1, 'encrypted_content', 'bad')],
    }.items():
        for index, field, value in changes:
            yield name, index, field, value


def matrix(native):
    data = runpy.run_path(str(PRIOR/'cases.py'))['cases']()
    rows = data['rows']
    assert len(rows) == 40
    valid = {}
    for name, r in native['records'].items():
        if r['replay'] is None:
            continue
        assert r['write'] == r['replay'] and r['write']['status'] == 200
        item = dict(name='native-'+name, path=r['path'], key=r['key'], body=r['body'],
                    reply=r['replay']['value'], status=200, expect='ok')
        valid[name] = item
        rows.append(item)
    for n, (name, i, field, value) in enumerate(mutations()):
        row = deepcopy(valid[name])
        obj = row['reply']['data'][i]
        *keys, last = field.split('.')
        for k in keys:
            obj = obj[int(k) if k.isdigit() else k]
        obj[int(last) if last.isdigit() else last] = value
        assert json.dumps(row['reply']) != json.dumps(valid[name]['reply'])
        row.update(name=f'change-{n}-{name}-{i}-{field}', expect='protocol')
        rows.append(row)
    return data
