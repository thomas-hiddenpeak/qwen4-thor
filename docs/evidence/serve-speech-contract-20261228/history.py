"""Recheck the original speech recordings and the later tool and message contracts."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
PRIOR = ROOT/'docs/evidence/serve-response-audio-reader-20261214'


def controls():
    # Keep the original samples and report the original expectations. Two
    # synthetic resources predate the required call, message and speaker IDs.
    sys.path.insert(0, str(PRIOR))
    try:
        spec = importlib.util.spec_from_file_location('audio_reader', PRIOR/'reader.py')
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
    finally:
        sys.path.pop(0)
    return reader


def verify(directory):
    reader = controls()
    rows = reader.cases()
    observed = reader.read(directory, 'before')
    assert len(rows) == 36
    assert {k for k in rows if rows[k]['valid'] != observed[k]} == {'tool-only', 'split-text'}
    enriched = deepcopy(rows)
    enriched['tool-only']['resource']['output'][0].update(
        id='fc_lookup', call_id='call_lookup', status='completed')
    _, reasoning, child = enriched['split-text']['resource']['output']
    reasoning.update(id='rs_r', status='completed', summary=[],
                     content=[dict(type='reasoning_text', text='consider')])
    child.update(id='msg_child', role='assistant', status='completed', agent=dict(agent_name='child'),
                 content=[dict(type='output_text', text='different', annotations=[])])
    reader.cases = lambda: deepcopy(enriched)
    # This also interrupts the 24-frame Thor stream at each position and
    # checks a same-ID lookup at each clean EOF in both readers.
    checked = reader.read(directory, 'after')
    assert sum(checked.values()) == 12 and len(checked) == 36
    print('36 original rows, two legacy shape failures, 36 current shapes, 24 interrupt and EOF positions')


if __name__ == '__main__':
    assert __debug__
    verify(ROOT/'tools/serve_responses')
