"""Read a known conversation follow-up and verify its recorded tool input before delivery."""
from copy import deepcopy

from . import stream_client as responses
from . import write_client as pages


def _owner(item):
    value = responses._field(item, 'conversation')
    return value if isinstance(value, str) else responses._field(value, 'id')


def _reader(client):
    # Keep a private SDK view throughout the read, including page boundaries.
    if (not isinstance(client.api_key, str) or not client.api_key or
            any(getattr(client, attr, None) is not None for attr in
                ('_api_key_provider', '_workload_identity_auth', '_provider'))):
        raise ValueError('Expected a static SDK client for this operation')
    scoped = client.with_options(max_retries=0)
    if scoped is client or any(getattr(scoped, k, None) != getattr(client, k, None)
                               for k in ('api_key', 'base_url', 'project', 'organization')):
        raise ValueError('Expected a private SDK copy for the same operation')
    return scoped


class _Followup:
    """No partial progress escapes an interrupted read."""

    def __init__(self, parent, results, submitted, *, request, response_id, followup_id,
                 before, submission_targets, tool_history, beta=False, limit=100, max_pages=41):
        self.rid = followup_id
        self.error = responses.ResponseStreamProtocolError('Unverified conversation tool input', self.rid)
        if (not isinstance(parent, dict) or not isinstance(request, dict) or not isinstance(submitted, dict)
                or not isinstance(before, dict) or set(before) != {'conversation', 'items'}
                or not isinstance(before['items'], list) or not before['items']
                or not isinstance(submission_targets, dict) or submission_targets.keys() - {'call_ids', 'stored_items'}
                or not isinstance(submitted.get('input'), list) or not submitted['input']
                or not responses._application_id(followup_id) or not followup_id.startswith('resp_') or len(followup_id) <= 5
                or response_id == followup_id or parent.get('id') != response_id
                or type(beta) is not bool or type(limit) is not int or not 1 <= limit <= 100
                or type(max_pages) is not int or not 1 <= max_pages <= 4096):
            raise self.error
        self.count = len(before['items']) + len(submitted['input'])
        if self.count > min(4096, limit * max_pages):
            raise self.error
        self.pages = (self.count + limit - 1) // limit
        self.owner = before['conversation']
        if (not responses._application_id(self.owner) or 'extra_body' in request or
                any(_owner(source) != self.owner for source in (parent, request, submitted)) or
                submitted.get('previous_response_id') is not None):
            raise self.error
        if responses._result_owner(submitted.get('conversation'), self.rid) != self.owner:
            raise self.error
        self.body = responses._stored_request(submitted, self.rid)
        self.before = deepcopy(before)
        self.proof = deepcopy(submission_targets)
        self.parent, self.results = deepcopy(parent), deepcopy(results)
        self.options = dict(request=deepcopy(request), response_id=response_id, tool_history=deepcopy(tool_history))
        self.beta, self.limit = beta, limit
        self.ids, self.outputs = [], []
        self._check_prefix()

    def _check_prefix(self):
        # Never identify a turn by a suffix of a newly read history. Bind its
        # entire pre-write snapshot, including the calls of the known parent.
        prefix = self.before['items']
        if not all(isinstance(r, dict) and responses._application_id(r.get('id')) for r in prefix):
            raise self.error
        if len({r['id'] for r in prefix}) != len(prefix):
            raise self.error
        rows = responses.response_tool_outputs(self.parent, self.results, **self.options)
        keys = self.proof.get('call_ids')
        if (not isinstance(keys, list) or len(keys) != len(rows) or len(keys) != len(self.body['input'])
                or not all(isinstance(k, str) for k in keys) or set(keys) != {r['call_id'] for r in rows}):
            raise self.error
        # This composition handles the immediate next turn. Account for
        # every earlier input and output; a concurrent append changes the boundary.
        history = self.options['tool_history']
        inherited = history.get('inherited') if isinstance(history, dict) else None
        if not isinstance(inherited, dict) or inherited.get('conversation') != self.owner:
            raise self.error
        inputs = responses._tool_inputs(self.options['request'], history, self.rid)
        parent_rows = [*inputs, *self.parent['output']]
        if len(parent_rows) != len(prefix):
            raise self.error
        for original, saved in zip(parent_rows, prefix):
            if not isinstance(original, dict) or original.get('id') not in (None, saved['id']):
                raise self.error
            kind = original.get('type', 'message')
            if kind != saved.get('type'):
                raise self.error
            if kind in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output'):
                current = dict(original, id=saved['id'])
                current.setdefault('status', 'completed')
                if not responses._write_value_matches(saved, current):
                    raise self.error

    def request(self):
        return dict(response_id=self.rid, tool_history=deepcopy(dict(inherited=self.before)), beta=self.beta)

    def page(self, reply):
        if (responses._field(reply, 'id') != self.rid or _owner(reply) != self.owner
                or responses._field(reply, 'status') != 'completed'):
            raise self.error
        return dict(processed_ids=list(self.ids), order='asc', limit=self.limit, beta=self.beta)

    def accept(self, page):
        prefix = self.before['items']
        if len(page['data']) != min(self.limit, self.count - len(self.ids)):
            raise self.error
        for row in page['data']:
            index = len(self.ids)
            if index < len(prefix):
                if not responses._write_value_matches(row, prefix[index]):
                    raise self.error
            else:
                self.outputs.append(row)
            self.ids.append(row['id'])
        if page['has_more'] != (len(self.ids) < self.count):
            raise self.error
        if page['has_more']:
            return False
        responses.verified_response_tool_submission(
            self.parent, self.results, self.body, **self.options,
            submission_targets=dict(self.proof, resolved_items=self.outputs))
        return True


def read_tool_followup(client, parent, results, submitted, **options):
    """GET only. Use the same static owner and saved endpoint for every read."""
    check = _Followup(parent, results, submitted, **options)
    scoped = _reader(client)
    reply = responses.retrieve_stored_response(scoped, check.body, **check.request())
    for _ in range(check.pages):
        page = pages.read_response_input_page(scoped, check.rid, **check.page(reply))
        if check.accept(page):
            return reply
    raise check.error


async def read_tool_followup_async(client, parent, results, submitted, **options):
    """No polling, implicit retry, generation, execution or cursor publication."""
    check = _Followup(parent, results, submitted, **options)
    scoped = _reader(client)
    reply = await responses.retrieve_stored_response_async(scoped, check.body, **check.request())
    for _ in range(check.pages):
        page = await pages.read_response_input_page_async(scoped, check.rid, **check.page(reply))
        if check.accept(page):
            return reply
    raise check.error
