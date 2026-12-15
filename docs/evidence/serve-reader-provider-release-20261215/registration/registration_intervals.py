"""Derive wall-clock intervals from immutable receipts, without rerunning any device command."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASK = HERE.parents[1] / "serve-reader-task-continuity-20261215"
MARKERS = (
    "maintenance/generations-apply.stdout",
    "maintenance/versions-apply.stdout",
    "maintenance/intents-apply.stdout",
    "maintenance/result.json",
    "publication/plan.json",
    "publication/publish.bound.stdout",
    "publication/version-prepare.bound.stdout",
    "publication/version-register.bound.stdout",
    "publication/status.bound.stdout",
    "publication/check.bound.stdout",
    "publication/publish-status.bound.stdout",
    "publication/version-status.bound.stdout",
    "publication/result.json",
)


def read(path):
    return json.loads(path.read_bytes())


def marker(path):
    stat = path.stat()
    return dict(utc=datetime.fromtimestamp(stat.st_mtime_ns / 1e9, timezone.utc).isoformat(),
                sha256=sha256(path.read_bytes()).hexdigest())


def summarize(receipt, markers):
    dt = datetime.fromisoformat
    delivery = receipt["delivery_timing"]
    registration = delivery["registration"]
    start = previous = dt(registration["start"])
    end = dt(registration["end"])
    intervals = {}
    for name in MARKERS:
        now = dt(markers[name]["utc"])
        assert previous <= now <= end and len(markers[name]["sha256"]) == 64
        intervals[name] = round((now - previous).total_seconds(), 3)
        previous = now
    intervals["lease_release"] = round((end - previous).total_seconds(), 3)
    assert abs(sum(intervals.values()) - registration["seconds"]) < 1
    replay = HERE / "project-stream-sdks.json"
    replayed = dt(markers["sdk"]["utc"])
    assert markers["sdk"]["sha256"] == sha256(replay.read_bytes()).hexdigest()
    ci = receipt["phase_host_suite"]
    task = read(TASK / "timing.json")
    managed = dt(delivery["managed"]["start"]), dt(delivery["managed"]["end"])
    migration = dt(task["start"]["utc"]), dt(task["end"]["utc"])
    assert managed[1] < migration[0] < migration[1] < start
    def overlap(interval):
        begin = max(dt(ci["job_started"]), interval[0])
        finish = min(dt(ci["job_completed"]), interval[1])
        return round(max(0, (finish - begin).total_seconds()), 3)
    assert overlap(managed) == delivery["managed_ci_overlap_seconds"]
    assert managed[1] <= replayed < start
    assert abs((migration[1] - migration[0]).total_seconds() - task["seconds"]) < .01
    return dict(seconds_since_previous_marker=intervals,
                parallel_device_seconds=round(overlap(managed) + overlap(migration), 3),
                managed_seconds_within_ci=overlap(managed),
                migration_seconds_within_ci=overlap(migration),
                sdk_receipt_written_during_ci=dt(ci["job_started"]) <= replayed <= dt(ci["job_completed"]))


def capture(root, sdk_result):
    markers = {name: marker(root / name) for name in MARKERS}
    markers["sdk"] = marker(sdk_result)
    return dict(markers=markers, summary=summarize(read(HERE.parent / "issued.json"), markers),
                basis="Local file modification times between lease endpoints. "
                      "Intervals include validation, waiting and subprocess overhead.")


def verify():
    proof = read(HERE / "registration-intervals.json")
    assert proof["summary"] == summarize(read(HERE.parent / "issued.json"), proof["markers"])


if __name__ == "__main__":
    verify()
