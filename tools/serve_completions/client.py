"""Aggregate a q4t Completions response after a single SDK write."""
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
import math
import re
from typing import Optional

from tools.serve_responses.write_client import _parse_object, _response_text, _result_request

_COLUMNS = ('tokens', 'token_logprobs', 'top_logprobs', 'text_offset')


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _count(n):
    return type(n) is int and 0 <= n < 1 << 53


def _text(s):
    if not isinstance(s, str):
        return False
    s.encode('utf-8')  # Reject unpaired surrogates in JSON escapes.
    return True


def _tokens(row):
    return isinstance(row, list) and all(map(_count, row))


@dataclass(frozen=True)
class _Plan:
    model: str
    request_id: Optional[str]
    prompts: list
    n: int
    limit: int
    echo: bool
    stream: bool
    usage: bool
    scores: bool
    minimum: int
    exact: bool
    maximum: int


def _plan(body):
    _check(isinstance(body, dict) and _text(body.get('model')) and body['model'], 'Missing model')
    prompt, options = body.get('prompt'), body.get('stream_options')
    prompts = ['' if prompt is None else prompt]
    if prompt is not None and not _text(prompt) and not _tokens(prompt):
        _check(isinstance(prompt, list) and (all(map(_text, prompt)) or all(map(_tokens, prompt))),
               'Invalid prompt')
        prompts = prompt
    size = len(prompts)
    limit = 16 if body.get('max_tokens') is None else body['max_tokens']
    echo = False if body.get('echo') is None else body['echo']
    request_id, cancel = body.get('request_id'), body.get('cancel_token')
    if 'request_id' in body or 'cancel_token' in body:
        _check(_text(request_id) and re.fullmatch(r'(?!(?:chat)?cmpl-auto-)[A-Za-z0-9_-]{1,128}', request_id)
               and _text(cancel) and re.fullmatch('[0-9a-f]{64}', cancel), 'Invalid completion credentials')
    n = 1 if body.get('n') is None else body['n']
    candidates = n if body.get('best_of') is None else body['best_of']
    stream = False if body.get('stream') is None else body['stream']
    scores = body.get('logprobs')
    _check(_count(n) and n > 0 and _count(candidates) and n <= candidates and size * candidates <= 128
           and _count(limit) and limit < 1 << 31 and type(echo) is bool
           and (body.get('best_of') is None or candidates <= 20)
           and type(stream) is bool and (not stream or candidates == n)
           and (options is None or (stream and isinstance(options, dict)
                                    and type(options.get('include_usage', False)) is bool))
           and (scores is None or (_count(scores) and scores <= 5)), 'Invalid completion options')
    # An empty document needs a seed. FIM uses three special tokens before
    # counting the suffix. Only raw IDs without a suffix give an exact cost.
    exact = body.get('suffix') is None and all(isinstance(p, list) for p in prompts)
    lengths = [len(p) if isinstance(p, list) else 0 for p in prompts]
    minimum = sum(max(1, n) if body.get('suffix') is None else 3 + n for n in lengths)
    return _Plan(body['model'], request_id, prompts, n, limit, echo, stream,
                 (options or {}).get('include_usage', False), scores is not None,
                 minimum, exact, size * candidates * limit)


def _events(source):
    data, done = [], False
    for line in source.replace('\r\n', '\n').replace('\r', '\n').split('\n')[:-1]:
        if not line and not data:
            continue
        _check(not done, 'Data after DONE')
        if line.startswith(':'):
            continue
        if line:
            _check(line.startswith('data:'), 'Invalid completion SSE field')
            data.append(line[5:].removeprefix(' '))
        else:
            value = '\n'.join(data)
            data = []
            if value == '[DONE]':
                done = True
            else:
                yield _parse_object(value)
    _check(done and not data, 'Missing DONE')
    _check(source.endswith(('\n', '\r')), 'Data after DONE')


def _usage(value, plan):
    _check(isinstance(value, dict)
           and all(_count(value.get(k)) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens'))
           and value['prompt_tokens'] >= plan.minimum
           and (not plan.exact or value['prompt_tokens'] == plan.minimum)
           and value['completion_tokens'] <= plan.maximum
           and value['total_tokens'] == value['prompt_tokens'] + value['completion_tokens'],
           'Invalid completion usage')
    return {k: value[k] for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}


def _score(n):
    _check(type(n) in (int, Decimal) and n <= 0, 'Invalid completion probability')
    try:
        result = float(n)
    except OverflowError:
        raise ValueError('Invalid completion probability') from None
    _check(math.isfinite(result) and (result or not n), 'Invalid completion probability')
    return result


def _append_scores(row, scores):
    _check(isinstance(scores, dict) and all(isinstance(scores.get(k), list)
           and len(scores[k]) == len(scores['tokens']) for k in _COLUMNS), 'Logprob lengths')
    if row['logprobs'] is None:
        row['logprobs'] = {k: [] for k in _COLUMNS}
    result = row['logprobs']
    for token, value, top, offset in zip(*(scores[k] for k in _COLUMNS), strict=True):
        _check(_text(token) and _count(offset)
               and (not result['text_offset'] or offset >= result['text_offset'][-1]),
               'Invalid completion token')
        if value is None:
            _check(top is None, 'Unexpected top logprobs')
        else:
            _check(isinstance(top, dict) and token in top and all(map(_text, top)), 'Invalid top logprobs')
            value = _score(value)
            top = {k: _score(v) for k, v in top.items()}
        for k, part in zip(_COLUMNS, (token, value, top, offset), strict=True):
            result[k].append(part)


def _collect(source, plan):
    size, stream, include = len(plan.prompts) * plan.n, plan.stream, plan.usage
    rows, result, usage = {}, {}, None
    for part in _events(source) if stream else [_parse_object(source)]:
        _check(part.get('object') == 'text_completion' and part.get('model') == plan.model
               and (plan.request_id is None or part.get('id') == plan.request_id)
               and _text(part.get('id')) and part['id'] and _count(part.get('created'))
               and isinstance(part.get('choices'), list) and 'error' not in part,
               'Invalid completion identity')
        if not result:
            result = {key: part[key] for key in ('id', 'model', 'object', 'created')}
        _check(part['id'] == result['id'] and part['created'] == result['created'],
               'Completion identity changed')
        _check(usage is None, 'Chunk after aggregate usage')
        if not stream:
            usage = _usage(part.get('usage'), plan)
        elif not part['choices']:
            _check(include and len(rows) == size and all(v['finish_reason'] for v in rows.values()),
                   'Unexpected or early usage')
            usage = _usage(part.get('usage'), plan)
            continue
        else:
            _check(part.get('usage', False) is None if include else 'usage' not in part,
                   'Invalid chunk usage')
        for row in part['choices']:
            _check(isinstance(row, dict) and _count(row.get('index')) and row['index'] < size
                   and _text(row.get('text')) and 'logprobs' in row and 'finish_reason' in row
                   and (stream or row['index'] == len(rows)), 'Invalid choice')
            index, finish = row['index'], row['finish_reason']
            target = rows.get(index, dict(index=index, text=[], logprobs=None, finish_reason=None))
            _check(target['finish_reason'] is None, 'Choice after finish')
            if row['logprobs'] is not None:
                _check(plan.scores, 'Unexpected logprobs')
                _append_scores(target, row['logprobs'])
            elif plan.scores:
                _check(stream and index not in rows and not row['text'] and finish is None,
                       'Missing logprobs')
            target['text'].append(row['text'])
            _check((stream and finish is None) or finish in ('stop', 'length', 'content_filter'),
                   'Invalid finish reason')
            target['finish_reason'] = finish
            rows[index] = target
    _check(len(rows) == size and all(v['finish_reason'] for v in rows.values()), 'Incomplete choices')
    _check(not include or usage, 'Missing aggregate usage')
    result['choices'] = [rows[i] for i in range(size)]
    for row in result['choices']:
        row['text'] = ''.join(row['text'])
        prompt = plan.prompts[row['index'] // plan.n]
        if plan.echo and isinstance(prompt, list) and prompt:
            continue  # No local token decoder.
        prefix = prompt if plan.echo and prompt else ''
        exact = not plan.limit or (usage and not usage['completion_tokens'])
        _check(row['text'] == prefix if exact else row['text'].startswith(prefix),
               'Completion text disagrees with prompt or budget')
    if usage:
        result['usage'] = usage
    return result


def _reply(result, plan):
    media = 'text/event-stream' if plan.stream else 'application/json'
    return _collect(_response_text(result, media), plan)


def create_completion(client, request: dict) -> dict:
    """Return a complete JSON or aggregated SSE result. Do not retry on failure."""
    body = deepcopy(request)
    plan = _plan(body)
    return _reply(_result_request(client, '/completions', body), plan)


async def create_completion_async(client, request: dict) -> dict:
    """Asynchronous counterpart for AsyncOpenAI."""
    body = deepcopy(request)
    plan = _plan(body)
    return _reply(await _result_request(client, '/completions', body), plan)
