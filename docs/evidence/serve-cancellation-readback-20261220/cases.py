"""Build cancel/GET pairs from archived job resources without writing anything."""
from pathlib import Path
import gzip
import json

ROOT = Path(__file__).resolve().parent.parent
BETA = ROOT / 'serve-sdk-beta-recovery-20261219'
ORIGINS = {
    'batch': 'serve-batch-write-recovery-20261217/wire.json.gz',
    'evals': 'serve-eval-write-recovery-20261217/wire.json.gz',
    'thread': 'serve-assistant-search-citations-20261213/wire.json.gz',
    'vector': 'serve-vector-batch-presentation-20261130/capacity.json',
}
ROUTES = {
    'batch': ('/v1/batches/{batch_id}', None, 'batch_id', 'cancelling'),
    'evals': ('/v1/evals/{eval_id}/runs/{run_id}', 'eval_id', 'run_id', 'queued'),
    'thread': ('/v1/threads/{thread_id}/runs/{run_id}', 'thread_id', 'run_id', 'requires_action'),
    'vector': ('/v1/vector_stores/{vector_store_id}/file_batches/{batch_id}', 'vector_store_id',
               'batch_id', 'in_progress'),
}


def resources():
    def load(key):
        data = (ROOT / ORIGINS[key]).read_bytes()
        return json.loads(gzip.decompress(data) if key != 'vector' else data)
    stream = load('thread')['after']['stream']
    thread = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith('data: {')][-1]
    return dict(batch=json.loads(load('batch')['final.wire']), evals=json.loads(load('evals')['run-final.wire']),
                thread=thread, vector=load('vector')['roles']['primary']['sdk']['terminal'])


def fixtures():
    cases = []
    for label, row in resources().items():
        route, parent, leaf, active = ROUTES[label]
        cancelled = 'canceled' if label == 'evals' else 'cancelled'
        target = route.format(**{leaf: row['id']}, **({parent: row[parent]} if parent else {})) + '/cancel'
        assert row['status'] == (cancelled if label == 'vector' else 'completed')

        def add(name, resource, state, fault=200):
            cases.append(dict(name=label + '/' + name, group=label, target=target, reply=resource, fault=fault,
                              state=state, parent=row[parent] if parent else None, id=row['id'],
                              beta='assistants=v2' if label in ('thread', 'vector') else None))

        add('original', row, 'cancelled' if label == 'vector' else 'other_terminal')
        # Derived records test just the status projection. Do not fabricate
        # timestamps, job output, file contents or execution evidence.
        identity = {key: row[key] for key in ('object', 'id', parent) if key}
        stopped = dict(identity, status=cancelled)
        add('cancelled', stopped, 'cancelled')
        for fault in (202, 206):
            add(str(fault), stopped, 'reject', fault)
        for field in stopped:
            key = '\\u%04x' % ord(field[0]) + field[1:]
            add('duplicate-' + field, stopped, 'reject')
            cases[-1]['wire'] = '{"' + key + '":"other",' + json.dumps(stopped)[1:]
        add('pending', dict(identity, status=active), 'pending')
        add('failed', dict(identity, status='failed'), 'other_terminal')
        add('id', dict(stopped, id='other'), 'reject')
        add('object', dict(stopped, object='other'), 'reject')
        add('status', dict(stopped, status='cancelled' if label == 'evals' else 'canceled'), 'reject')
        add('missing', identity, 'reject')
        if parent:
            add('parent', dict(stopped, **{parent: row[parent] + '_other'}), 'reject')
            add('no-parent', {k: v for k, v in stopped.items() if k != parent}, 'reject')
        if label == 'vector':
            add('singular', dict(stopped, object='vector_store.file_batch'), 'cancelled')
        for fault in (307, 308, 404, 429, 503, 'lost'):
            add(str(fault), dict(error=dict(message='fixture')), 'unknown', fault)
    return cases
