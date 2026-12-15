"""Run the entire native host registry under one CTest wall-clock budget."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SUMMARY = re.compile(rb'(\d+) tests, (\d+) passed, (\d+) failed, (\d+) skipped')
VERDICT = re.compile(rb'\[(PASS|SKIP|FAIL)\] ([a-zA-Z0-9_]+)(?::.*)?')


def partition(raw):
    names = raw.splitlines()
    if (not names or len(names) != len(set(names))
            or any(not re.fullmatch(rb'[a-zA-Z0-9_]+', name) for name in names)):
        raise ValueError('Expected a nonempty list of distinct native test names')
    groups = {'batch': [], 'other': []}
    for name in names:
        groups['batch' if name.startswith(b'batch_') else 'other'].append(name)
    return {label: group for label, group in groups.items() if group}


def check_output(label, names, lines):
    # Keep individual progress visible even if the outer CTest deadline fires.
    # Only the complete registry emits the single unprefixed summary.
    passed = []
    summaries = []
    invalid = False
    for line in lines:
        row = line.rstrip(b'\r\n')
        summary = SUMMARY.fullmatch(row)
        if summary:
            summaries.append(tuple(map(int, summary.groups())))
            line = f'[{label}] '.encode() + line
        else:
            match = VERDICT.fullmatch(row)
            if match:
                invalid |= match[1] != b'PASS' or bool(summaries)
                passed.append(match[2])
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()
    if invalid or passed != names or summaries != [(len(names), len(names), 0, 0)]:
        raise ValueError(f'{label}: native results do not match the registered list')
    return len(passed)


def run_group(binary, parent, label, names):
    # Use short sibling paths to retain the AF_UNIX path budget. Each process
    # owns its temporary files, child-worker accounting and fixture environment.
    folder = Path(tempfile.mkdtemp(dir=parent, prefix=label + '-'))
    manifest = folder / 'required.txt'
    manifest.write_bytes(b'\n'.join(names) + b'\n')
    environment = dict(os.environ, Q4T_TEST_OUTPUT_DIR=str(folder), TMPDIR=str(folder))
    with subprocess.Popen([binary, '--required-list', manifest], env=environment,
                          stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) as process:
        count = check_output(label, names, process.stdout)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, process.args)
    return count


def run(binary, parent):
    groups = partition(subprocess.check_output([binary, '--list']))
    with ThreadPoolExecutor(max_workers=2) as executor:
        work = [executor.submit(run_group, binary, parent, label, names)
                for label, names in groups.items()]
        count = sum(job.result() for job in work)
    print(f'{count} tests, {count} passed, 0 failed, 0 skipped', flush=True)


if __name__ == '__main__':
    executable, = sys.argv[1:]
    run(Path(executable).resolve(strict=True),
        Path(os.environ['Q4T_TEST_OUTPUT_DIR']).resolve(strict=True).parent)
