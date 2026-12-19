"""Read-only screen for the NVML cgroup limit API, never a service admission test."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.serve_audit.creation_recovery_matrix import EVIDENCE, bound_record, require

LIMITS = ('nvmlDeviceGetMemoryLimits_v1', 'nvmlDeviceSetMemoryLimits_v1')
EXIT = {'L2_REQUIRED': 0, 'PREREQUISITES_MISSING': 2, 'UNKNOWN': 3}


def counterexamples():
    """Read frozen observations. These are separate scopes, not additive charges."""
    imports = bound_record(EVIDENCE, 'serve-mps-import-20261214', 'observations.json')
    server = bound_record(EVIDENCE, 'serve-mps-server-custody-20261213', 'summary.json')
    driver = bound_record(EVIDENCE, 'serve-mps-driver-budget-20261213', 'summary.json')
    return {
        'import_observed_delta_mib_by_client_limit_mib':
            {str(run['limit_mib']): run['change_mib'] for run in imports},
        'idle_server_process_bytes': server['private_server_process_bytes'],
        'second_context_debit_bytes': driver['context_debit_bytes'],
        'private_driver_leaf_oom': driver['domain_oom_only_in_private_driver_leaf'],
    }


def capture(*cmd):
    # No dlopen, driver initialization, device query or privilege escalation.
    return subprocess.run(cmd, check=True, timeout=5, capture_output=True, text=True,
                          env={'LC_ALL': 'C'}).stdout


def nvml_path(cache):
    names = {m[1] for line in cache.splitlines() if
             (m := re.fullmatch(r'\s*libnvidia-ml\.so\.1\s+\([^)]+\)\s+=>\s+(/.+)', line))}
    require(len(names) == 1, 'Expected one system NVML library in the loader cache')
    return names.pop()


def exports(table):
    symbols = set()
    for line in table.splitlines():
        fields = line.split()
        if (len(fields) >= 8 and fields[3] == 'FUNC' and fields[4] in ('GLOBAL', 'WEAK')
                and fields[5] in ('DEFAULT', 'PROTECTED') and fields[6].isdecimal()):
            symbols.add(fields[7].split('@@')[0])
    require({'nvmlInit_v2', 'nvmlDeviceGetMemoryInfo_v2'} <= symbols,
            'Cannot identify the system NVML dynamic symbol table')
    return symbols


def platform_inputs():
    library = nvml_path(capture('/sbin/ldconfig', '-p'))
    symbols = exports(capture('/usr/bin/readelf', '--dyn-syms', '--wide', library))
    header = Path('/usr/local/cuda/include/cuda.h').read_text()
    versions = re.findall(r'^#define[ \t]+CUDA_VERSION[ \t]+(\d+)[ \t]*$', header, re.M)
    require(len(versions) == 1, 'CUDA toolkit version unknown')
    mountinfo = Path('/proc/self/mountinfo').read_text().splitlines()
    mounts = [line.split(' - ', 1)[1].split()[0] for line in mountinfo
              if line.split()[4] == '/sys/fs/cgroup']
    require(len(mounts) == 1, 'Cannot identify the cgroup mount')
    controllers = (Path('/sys/fs/cgroup/cgroup.controllers').read_text().split()
                   if mounts[0] == 'cgroup2' else [])
    return dict(library=library, symbols=symbols, toolkit=int(versions[0]),
                filesystem=mounts[0], controllers=controllers)


def screen(*, library, symbols, toolkit, filesystem, controllers):
    missing = [name for name in LIMITS if name not in symbols]
    if toolkit < 13040:
        missing.append('CUDA toolkit >= 13.4')
    if filesystem != 'cgroup2':
        missing.append('cgroup v2 at /sys/fs/cgroup')
    # No dmem does not exclude the driver's internal backend.
    return dict(status='PREREQUISITES_MISSING' if missing else 'L2_REQUIRED',
                nvml=library, cuda_header_version=toolkit, cgroup_filesystem=filesystem,
                root_controllers=controllers, missing=missing)


def report():
    try:
        result = screen(**platform_inputs())
        result['historical_examples'] = counterexamples()
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError) as exc:
        result = dict(status='UNKNOWN', reason=str(exc))
    result['aggregate_limit_verified'] = False
    result['device_accessed'] = False
    return result


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    output = report()
    print(json.dumps(output, indent=2))
    sys.exit(EXIT[output['status']])
