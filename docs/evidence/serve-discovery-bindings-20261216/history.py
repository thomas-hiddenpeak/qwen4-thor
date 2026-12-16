"""Exercise discovery with and without the recorded, now contradictory, context."""
import json
from pathlib import Path
import sys
from copy import deepcopy
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'docs/evidence').is_dir())
sys.path.insert(0, str(ROOT/'docs/evidence/serve-response-tool-discovery-20261214'))
import discovery


def cases():
    rows = discovery.matrix()
    original = rows['matched-client']
    assert original['valid'] and not original['events']
    assert not original['request'].get('previous_response_id')
    assert original['resource']['previous_response_id'] == rows['client-search']['resource']['id']
    rows['matching-context'] = deepcopy(original)
    rows['matching-context']['resource']['previous_response_id'] = None
    original['valid'] = False
    return rows


def run(directory):
    rows = cases()
    with patch.object(discovery, 'matrix', lambda: deepcopy(rows)):
        result = discovery.read(directory, 'after')
    assert result == {k:v['valid'] for k,v in rows.items()}
    return result


if __name__ == '__main__':
    results = [run(Path(d)) for d in sys.argv[1:]]
    assert results[0] == results[1]
    print(json.dumps(results[0], sort_keys=True, indent=2))
