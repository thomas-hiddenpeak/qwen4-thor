"""Check that the evidence reader refuses relaxed admission and unsafe cleanup."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify


def reject(check, row):
    try:
        check(row)
    except AssertionError:
        return
    raise AssertionError("altered receipt accepted")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    for row in verify.read(verify.HERE / "capacity.json")["rows"]:
        verify.check_admission(row)
        samples = list(row["available"])
        times = row["sample_offsets_us"]
        reject(verify.check_admission, dict(row, available=samples[-3:], sample_offsets_us=times[:3],
                                          wait_span_seconds=round(times[2] / 1e6, 3)))
        reject(verify.check_admission, dict(row, sample_offsets_us=[0, 999999, *times[2:]]))
        samples[-3] = row["threshold"] - 1
        reject(verify.check_admission, dict(row, available=samples))
        reject(verify.check_admission, dict(row, threshold=row["threshold"] - 1))
        reject(verify.check_admission, dict(row, wait_span_seconds=120,
                                          sample_offsets_us=[*times[:-1], 120_000_000]))
        for phase in ("before_metadata", "before_allocations", "before_ready"):
            copy = deepcopy(row)
            check = copy["memory"]["checks"][phase]
            check["observed_available_bytes"] = check["required_bytes"] - 1
            reject(verify.check_admission, copy)
        reject(verify.check_quota, dict(row["quota"], pending_bytes=1))
    print("Refused nine invalid conditions for each of four runs.")
