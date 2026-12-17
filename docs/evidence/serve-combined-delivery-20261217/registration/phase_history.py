"""Account for the single qualifying job using its measured time window."""
from datetime import datetime


def windows(phase, suite):
    dt = datetime.fromisoformat
    assert phase["checked"] and phase["attempt"] == 1
    assert suite["suite"] == "q4t_public_host_contracts"
    assert suite["failed"] == suite["skipped"] == 0
    assert suite["total"] == suite["passed"] > 4239
    assert suite["url"].startswith(phase["run"] + "/job/")
    start, end = dt(suite["job_started"]), dt(suite["job_completed"])
    assert (end - start).total_seconds() == suite["job_seconds"] > 0
    return ((start, end),)


def overlap_seconds(interval, jobs):
    return round(sum(max(0, (min(last, interval[1]) - max(first, interval[0])).total_seconds())
                     for first, last in jobs), 3)
