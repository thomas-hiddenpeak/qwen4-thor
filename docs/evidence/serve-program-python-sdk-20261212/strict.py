"""Validate the captured programmatic response and journal in the selected Python SDK."""
import copy
import gzip
import json
from pathlib import Path
import sys

import openai
from openai.types.responses import Response, ResponseStreamEvent, response_output_item
from pydantic import TypeAdapter, ValidationError

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_responses.program_client import ProgramResponse, ProgramStreamEvent


def check(resource_type, event_type, response, frames):
    resource = TypeAdapter(resource_type)
    events = TypeAdapter(event_type)
    resource_ok = True
    try:
        value = resource.validate_json(json.dumps(response), strict=True)
        assert value.id == response['id']
        child, = [item for item in value.output if item.type == 'code_interpreter_call']
        assert child.outputs[0].logs.strip() and child.id.startswith('ci_p_')
    except ValidationError:
        resource_ok = False
    failed = []
    for i, frame in enumerate(frames):
        try:
            value = events.validate_json(json.dumps(frame), strict=True)
            assert value.type == frame['type'] and value.sequence_number == i
        except ValidationError as error:
            failed.append(dict(sequence=i, event=frame['type'],
                               error_types=sorted({e['type'] for e in error.errors(include_input=False)})))
    return dict(resource=resource_ok, frames_accepted=len(frames)-len(failed), rejected=failed)


def main():
    raw = json.loads(gzip.decompress((HERE.parent/'serve-program-python-20261212'/
                                      'execution-wire.json.gz').read_bytes()))
    response = json.loads(raw['stored'])
    frames = [json.loads(line[6:]) for line in raw['replay'].splitlines() if line.startswith('data: ')]
    native = check(Response, ResponseStreamEvent, response, frames)
    shipped = check(ProgramResponse, ProgramStreamEvent, response, frames)
    # A program result without its parent call id must fail the shipped strict reader.
    corrupted = copy.deepcopy(response)
    result, = [item for item in corrupted['output'] if item['type'] == 'program_output']
    del result['call_id']
    try:
        TypeAdapter(ProgramResponse).validate_json(json.dumps(corrupted), strict=True)
    except ValidationError:
        invalid_result_rejected = True
    else:
        invalid_result_rejected = False
    print(json.dumps(dict(version=openai.__version__, declared_program_output=hasattr(response_output_item,'ProgramOutput'),
                          frames=len(frames), official=native, shipped=shipped,
                          missing_parent_call_rejected=invalid_result_rejected)))


if __name__ == '__main__':
    main()
