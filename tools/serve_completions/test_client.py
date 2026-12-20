import json
import unittest

from tools.serve_completions.client import _collect, _plan


def chunk(*indices, usage=None):
    item = dict(id='cmpl-1', model='alias', created=1, object='text_completion', choices=[
        dict(text='中 data: [DONE]', index=i, logprobs=None, finish_reason='stop') for i in indices])
    if usage is not None:
        item['usage'] = usage
    return item


USAGE = dict(prompt_tokens=2, completion_tokens=2, total_tokens=4)


def wire(*records):
    return ''.join('data: '+json.dumps(c, ensure_ascii=False)+'\r\n\r\n' for c in records)+'data: [DONE]\n\n'


class CompletionTest(unittest.TestCase):
    def test_prompt_multiplicity(self):
        for prompt in (None, 'x', [], [3, 7], ['x'], [[]]):
            plan = _plan(dict(model='alias', n=None, best_of=None, stream=None, prompt=prompt))
            usage = dict(USAGE, prompt_tokens=1, total_tokens=3) if not prompt or prompt == [[]] else USAGE
            data = chunk(0, usage=usage)
            self.assertEqual(_collect(json.dumps(data), plan), data)
        for prompt in (['', 'b'], [[], [5]]):
            plan = _plan(dict(model='alias', prompt=prompt, n=2, best_of=3))
            self.assertEqual(len(_collect(json.dumps(chunk(*range(4), usage=USAGE)), plan)['choices']), 4)
            for indices in ((0, 1), (0, 1, 3, 2), range(6)):
                with self.assertRaises(ValueError):
                    _collect(json.dumps(chunk(*indices, usage=USAGE)), plan)

    def test_request_binding(self):
        plan = _plan(dict(model='alias', request_id='cmpl-1', cancel_token='0'*64,
                          prompt=['甲', '乙'], n=2, echo=True, max_tokens=0))
        data = chunk(0, 1, 2, 3, usage=dict(USAGE, completion_tokens=0, total_tokens=2))
        for row in data['choices']:
            row['text'] = plan.prompts[row['index'] // 2]
        self.assertEqual(_collect(json.dumps(data), plan), data)
        for bad in (dict(data, id='other'), dict(data, usage=USAGE)):
            with self.assertRaises(ValueError):
                _collect(json.dumps(bad), plan)
        data['choices'][2]['text'] = '甲'
        with self.assertRaises(ValueError):
            _collect(json.dumps(data), plan)
        with self.assertRaises(ValueError):
            _collect(json.dumps(chunk(0, usage=USAGE)), _plan(dict(model='alias', prompt=[3])))

    def test_event_boundary(self):
        plan = _plan(dict(model='alias', stream=True, prompt=['a', 'b']))
        source = wire(chunk(1), chunk(0))
        result = _collect(': comment\r\n\r\n'+source, plan)
        self.assertEqual(result, chunk(0, 1))
        for broken in (source.rstrip(), source+'data: x', source+'data: [DONE]\n\n',
                       wire(chunk(1)), wire(chunk(1), chunk(0), chunk(0)),
                       wire(chunk(0), chunk(1), chunk(usage=USAGE))):
            with self.assertRaises(ValueError):
                _collect(broken, plan)

    def test_aggregate_usage(self):
        plan = _plan(dict(model='alias', stream=True, stream_options={'include_usage': True}))
        data = dict(chunk(0), usage=None)
        end = chunk(usage=USAGE)
        self.assertEqual(_collect(wire(data, end), plan), chunk(0, usage=USAGE))
        for broken in (wire(data), wire(data, end, end), wire(data, dict(end, id='cmpl-2')),
                       wire(data, dict(end, usage=dict(USAGE, total_tokens=2))), wire(chunk(0), end)):
            with self.assertRaises(ValueError):
                _collect(broken, plan)

    def test_exact_fields(self):
        plan = _plan(dict(model='alias'))
        raw = json.dumps(chunk(0, usage=USAGE))
        for bad in ('true', '1e-400', 'false', '"0"', '0,"in\\u0064ex":0'):
            with self.assertRaises(ValueError):
                _collect(raw.replace('"index": 0', '"index": '+bad), plan)

    def test_invalid_plan(self):
        for invalid in (dict(prompt=[1, 'a']), dict(prompt=[True]), dict(n=True), dict(n=129),
                        dict(n=3, best_of=2), dict(best_of=2, stream=True), dict(stream=0),
                        dict(stream=True, stream_options={'include_usage': None})):
            with self.assertRaises(ValueError):
                _plan(dict(model='alias', **invalid))
