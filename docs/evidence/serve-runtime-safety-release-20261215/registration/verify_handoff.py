"""Verify the frozen release and the independent SDK replay performed during registration."""
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mkv_stream_matrix as stream
import registration_intervals


def main():
    runpy.run_path(str(HERE / "verify.py"), run_name="__main__")
    data = stream.read(stream.RESULT)
    stream.check(data)
    registration_intervals.verify()
    storage = stream.read(HERE / "offline-tests-retained.json")
    assert storage["previous"] == stream.digest((HERE / "storage-headroom.json").read_bytes())
    assert len(storage["members"]) == storage["sha256_verified"] == 3
    assert all(Path(path).parts[0] == "build" and Path(path).name == "http-tests"
               for path in storage["members"])
    print("Verified independent SDK replays for both sealed roles and the offline archive record.")


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit("No arguments expected")
    main()
