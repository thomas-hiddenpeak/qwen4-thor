"""Compare the predecessor and current handoff at the public dispatch boundary."""
from pathlib import Path
import json
import sys
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),sys.argv[1]]
from replay import samples
import stream_client as reader


def main(root, current):
    results = {}
    for name, row in samples(root).items():
        options = dict(request=row['request'])
        if current:
            options.update(tool_history=row['history'])
        trace = row['steps'][3][1]
        valid = [json.loads(line[5:]) for line in trace.splitlines() if line.startswith('data:')][-1]['response']
        invalid = json.loads(row['steps'][1][1])
        for label, value in [('good',valid),('bad',invalid)]:
            try:
                invocation, = reader.response_client_calls(value, **options)
                assert invocation['name']=='read_project_record'
                result = json.loads(invocation['arguments'])['path']
            except reader.ResponseStreamProtocolError as exc:
                assert row['reason'] in str(exc)
                result = 'rejected'
            results.setdefault(name,{})[label] = result
    return results


if __name__=='__main__':
    print(json.dumps(main(Path(sys.argv[2]),sys.argv[3]=='current'),indent=2))
