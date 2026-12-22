"""Run with -IBS in a fresh directory containing only the public archive."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from tools.examples.response_project_title import ProjectTitleMismatch, verified_project_title
from tools.serve_responses.stream_client import ResponseStreamProtocolError, ResponseStreamError

answers = {}
for scenario, sample in json.load(sys.stdin).items():
    try:
        answers[scenario] = verified_project_title(**sample)
    except ProjectTitleMismatch:
        answers[scenario] = 'mismatch'
    except (ResponseStreamProtocolError, ResponseStreamError):
        answers[scenario] = 'invalid'
for name, module in tuple(sys.modules.items()):
    if name.startswith('tools.') and getattr(module, '__file__', None):
        assert Path(module.__file__).resolve().is_relative_to(Path.cwd())
print(json.dumps(answers))
