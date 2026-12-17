"""Verify the frozen release and the independent SDK replay of the sealed project queries."""
from hashlib import sha256
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project_stream_matrix as stream
import registration_intervals


def main():
    runpy.run_path(str(HERE / "verify.py"), run_name="__main__")
    data = stream.read(stream.RESULT)
    stream.check(data)
    registration_intervals.verify()
    record = stream.read(HERE.parent / "issued.json")
    from tools.ci.release_conditions import match
    prior = stream.read(HERE.parents[1] / "serve-storage-guard-release-20261216/issued.json")
    before = stream.read(HERE / "condition-match.json")
    assert before["issued_revision"] is None
    rows = stream.read(HERE / "queue-before.json")
    audited = match(rows, prior, HERE, issued=record)
    assert audited == dict(before, issued_revision=794)
    assert len(audited["groups"]) == 3 and len(audited["source_receipts"]) == 93
    storage = record["operator_storage"]
    assert storage["archived_closed_files"] == 258
    assert storage["restore_samples"] == 3 and storage["freed_bytes"] == 168878080
    assert storage["service_continuity"] and storage["availability_checked"]
    assert len(storage["receipt"]) == 64
    assert storage["available_bytes"] >= storage["minimum_bytes"] == 12 * 1024**3
    later = storage["subsequent_storage_record"]
    path = HERE / "storage-headroom.json"
    assert later["sha256"] == sha256(path.read_bytes()).hexdigest()
    combined = stream.read(path)
    batches = combined["records"]
    assert combined["disjoint_names"] and len(batches) == 3
    assert batches[0]["receipt"] == storage["receipt"] != batches[1]["receipt"]
    assert all(row["service_continuity"] and row["all_members_sha256_verified"] for row in batches)
    assert [row["archived_closed_files"] for row in batches] == [258, 212, 130]
    assert combined["total_files"] == 600 and combined["restore_samples"] == 9
    assert all(row["restore_samples"] == 3 for row in batches)
    assert combined["available_bytes"] >= combined["minimum_bytes"] == storage["minimum_bytes"]
    total = sum(row["freed_bytes"] for row in batches)
    assert total == later["total_net_freed_bytes"] == combined["total_net_freed_bytes"] == 368332800
    print("Verified six SDK releases, both stopped packages and three disjoint closed-file archives.")


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit("No arguments expected")
    main()
