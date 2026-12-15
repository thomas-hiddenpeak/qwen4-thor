"""Replay recorded Chat replies with their submitted controls and isolated mutations."""
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
THINK = HERE.parent / 'serve-thinking-budget-http-20261103/execution-boundary/business/candidate-mtp'
PREDICT = HERE.parent / 'serve-prediction-20261108/business-01'
DRIVER = HERE.parent / 'serve-chat-structured-receipt-20261215'
BUDGETS = ('one-hidden', 'sixteen', 'project-read', 'project-answer', 'zero', 'null-budget')
PREDICTIONS = ('exact-json', 'exact-sse', 'mismatch')


def files(label):
    if label in BUDGETS:
        return THINK / (label+'-request.json'), THINK / (label+'-wire.bin')
    return PREDICT / (label+'.request.json'), PREDICT / (label+'.wire')


def cases():
    for label in BUDGETS + PREDICTIONS:
        request, wire = files(label)
        body = json.loads(request.read_bytes())
        # Earlier SDK fixtures saved the SDK kwargs and trace header separately.
        body.update(body.pop('extra_body', {}))
        assert set(body.pop('extra_headers', {})) <= {'X-Request-Id'}
        raw = wire.read_bytes().decode()
        mime = 'text/event-stream' if body['stream'] else 'application/json'

        def case(name, expected='invalid', content=raw, **overrides):
            return dict(label=label+'_'+name, body=dict(body, **overrides),
                        raw=content, mime=mime, expected=expected)

        yield case('original', 'ok')
        if label in PREDICTIONS:
            yield case('disabled', prediction=None)
            clean = raw.replace('"accepted_prediction_tokens"', '"omitted_accepted"').replace(
                '"rejected_prediction_tokens"', '"omitted_rejected"')
            assert clean != raw
            yield case('missing', content=clean)
        else:
            yield case('other', thinking_token_budget=15)
            if body.get('thinking_token_budget') is not None:
                yield case('null', thinking_token_budget=None)
                clean = raw.replace('"q4t_thinking_budget"', '"omitted_budget"')
                assert clean != raw
                yield case('missing', content=clean)
            if label in ('sixteen', 'project-read', 'zero', 'null-budget'):
                yield case('hidden', include_reasoning=False)
                yield case('alias', reasoning_field='reasoning' if label == 'null-budget'
                           else 'reasoning_content')


def journal(reader, bind):
    from dataclasses import asdict
    sys.path[:0] = [str(reader), str(HERE.parents[2] / 'tools/examples')]
    import test_tool_recovery as fixtures
    assert Path(fixtures.recovery.__file__).parent == reader == Path(fixtures.client.__file__).parent
    results = {}
    for row in cases():
        if not row['label'].startswith('project-read_'):
            continue
        test = fixtures.RecoveryContracts()
        test.setUp()
        try:
            raw = row['raw'].encode()
            parsed = fixtures.client.read_sse(io.BytesIO(raw))
            assert parsed.id.startswith('chatcmpl-auto-')
            if bind:
                # Only this private journal projection uses a caller-owned ID.
                # Keep the original automatic ID as a separate refusal control.
                target = test.request['request_id']
                raw = raw.replace(json.dumps(parsed.id).encode(), json.dumps(target).encode())
                rebound = fixtures.client.read_sse(io.BytesIO(raw))
                assert asdict(rebound) == dict(asdict(parsed), id=target)
                parsed = rebound
            test.request.update(row['body'], messages=test.history, request_id=parsed.id)
            test.submitted()
            (test.directory / 'round-00-wire.bin').write_bytes(raw)
            test.save('round-00-response.json', asdict(parsed))
            outcome = test.inspect()
            results[row['label']] = [outcome['state'], len(outcome.get('pending_tool_calls', []))]
        finally:
            assert test.doCleanups()
    return results


if __name__ == '__main__':
    if sys.argv[1] == '--fixtures':
        result = list(cases())
    elif '--journal' in sys.argv:
        result = journal(Path(sys.argv[1]).resolve(), '--keep-auto' not in sys.argv)
    else:
        sys.argv.append('--fixtures')
        with contextlib.redirect_stdout(io.StringIO()):
            driver = runpy.run_path(str(DRIVER / 'replay.py'))
        assert Path(driver['chat'].__file__).parent == Path(sys.argv[1]).resolve()
        result = {r['label']: driver['replay'](r) for r in cases()}
    print(json.dumps(result, indent=2))
