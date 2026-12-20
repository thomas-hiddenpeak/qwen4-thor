"""Project decisions require full terminals even where readers permit projections."""
from pathlib import Path
import json
import sys
sys.path.insert(0, str(Path.cwd()))
from tools.examples.test_response_project_receipt import ReleaseLookup, ResponsesRecoveryTests, lookup, without_tool


def check(manual, kind):
    case = (ReleaseLookup if manual else ResponsesRecoveryTests)()
    case.setUp()
    try:
        raw = case.resource if manual else case.api.call
        call = without_tool(raw, kind if kind in ('failed', 'incomplete') else 'cancelled')
        if kind in ('failed', 'incomplete'):
            for key in ('created_at', 'error', 'incomplete_details', 'completed_at'):
                call.pop(key, None)
        elif kind == 'omitted':
            del call['output']
        else:
            call['output'] = dict(null=None, object={}, number=1, text='',
                                  invalid=[None], missing=[{}], typeless=[{'type':''}],
                                  unknown=[dict(type='foreign')], bad_message=[dict(type='message')],
                                  bad_reasoning=[dict(type='reasoning')])[kind]
        results = []
        for initial in (True, False):
            try:
                if manual:
                    case.dispatch(call if initial else raw)
                elif initial:
                    case.api.call = call
                    case.job().start(capabilities=case.caps)
                else:
                    case.api.call = raw
                    case.resume()
                results.append('ok')
            except Exception as exc:
                results.append(lookup.release_lookup_error_code(exc) or type(exc).__name__)
            if initial:
                state = sorted(p.name for p in case.root.iterdir())
        return dict(manual=manual, mutation=kind, results=results, initial=state, reads=case.read.call_count)
    finally:
        case.doCleanups()


print(json.dumps([check(manual, kind) for manual in (True, False)
                  for kind in ('omitted','null','object','number','text','invalid','missing','typeless','unknown',
                               'bad_message','bad_reasoning','incomplete','failed')]))
