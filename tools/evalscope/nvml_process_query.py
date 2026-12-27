"""Compute PID queries with an externally supervised deadline.

No CUDA context, cached result, CLI fallback, or error-to-empty conversion.
The worker reports each API boundary so a timeout identifies the pending call.
"""
import argparse
import json
import math
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time


def compute_processes(nvml, call):
    pids = set()
    memory = []
    count = call('device_count', nvml.nvmlDeviceGetCount)
    if count <= 0:
        raise RuntimeError('no visible NVML devices')
    for index in range(count):
        handle = call(f'handle[{index}]', nvml.nvmlDeviceGetHandleByIndex,
                      index)
        processes = call(f'compute_v3[{index}]',
                         nvml.nvmlDeviceGetComputeRunningProcesses_v3,
                         handle)
        pids.update(int(process.pid) for process in processes)
        for process in processes:
            used = getattr(process, 'usedGpuMemory', None)
            # NVML_VALUE_NOT_AVAILABLE and absent fields are unknown.
            if type(used) is not int or used < 0 or used >= 2**63:
                used = None
            memory.append(dict(device=index, pid=int(process.pid),
                               used_bytes=used))
    return count, sorted(pids), memory


def worker(request_id):
    def emit(**fields):
        print(json.dumps(dict(request_id=request_id,
                              monotonic=time.monotonic(), **fields)), flush=True)

    def call(name, function, *args):
        emit(event='begin', api=name)
        start = time.monotonic()
        value = function(*args)
        emit(event='end', api=name, seconds=time.monotonic() - start)
        return value

    initialized = False
    failure = None
    shutdown_failure = None
    count = pids = memory = None
    try:
        emit(event='begin', api='import_pynvml')
        import pynvml as nvml
        emit(event='end', api='import_pynvml')
        call('init', nvml.nvmlInit)
        initialized = True
        count, pids, memory = compute_processes(nvml, call)
    except Exception as error:
        failure = dict(type=type(error).__name__, message=str(error),
                       nvml_code=getattr(error, 'value', None))
        # Preserve an observed device failure even if shutdown later stalls.
        emit(event='failure', error=failure)
    finally:
        if initialized:
            try:
                call('shutdown', nvml.nvmlShutdown)
            except Exception as error:
                shutdown_failure = dict(type=type(error).__name__,
                    message=str(error), nvml_code=getattr(error, 'value', None))
                emit(event='failure', error=shutdown_failure)
                failure = failure or shutdown_failure
    emit(event='result', status='ERROR' if failure else 'OK', error=failure,
         shutdown_error=shutdown_failure,
         device_count=count, pids=None if failure else pids,
         process_memory=None if failure else memory)
    return 1 if failure else 0


def observed_errors(stdout, request_id):
    """Read complete records only; a killed worker may leave a partial line."""
    failures = []
    for line in stdout.splitlines(keepends=True):
        if not line.endswith('\n'):
            continue
        row = json.loads(line)
        if type(row) is not dict or row.get('request_id') != request_id:
            raise ValueError('invalid partial worker identity')
        if row.get('event') == 'failure':
            failures.append(row['error'])
    if len(failures) > 2:
        raise ValueError('too many worker failures')
    return failures


def checked_sample(final):
    pids = final['pids']
    if (type(final['device_count']) is not int or
            final['device_count'] <= 0 or not isinstance(pids, list) or
            any(type(pid) is not int or pid <= 0 for pid in pids)):
        raise ValueError('invalid successful result')
    memory = final.get('process_memory')
    if memory is not None:
        seen = set()
        for row in memory:
            key = (row['device'], row['pid'])
            used = row['used_bytes']
            if (type(row['device']) is not int or
                    not 0 <= row['device'] < final['device_count'] or
                    type(row['pid']) is not int or row['pid'] not in pids or
                    key in seen or (used is not None and
                    (type(used) is not int or not 0 <= used < 2**63))):
                raise ValueError('invalid process memory record')
            seen.add(key)
        if {row['pid'] for row in memory} != set(pids):
            raise ValueError('incomplete process memory records')
    return dict(pids=sorted(set(pids)), device_count=final['device_count'],
                process_memory=memory)


def supervise(command, request_id, timeout, *, on_worker=None):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('timeout must be finite and positive')
    start = time.monotonic()
    result = dict(status='ERROR', pids=None, request_id=request_id)
    process = subprocess.Popen(command, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    result['worker_pid'] = process.pid
    try:
        if on_worker is not None:
            on_worker(process)
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()  # Only the direct, owned query worker; no descendants.
        try:
            stdout, stderr = process.communicate(timeout=1)
            result['status'] = 'TIMEOUT'
        except subprocess.TimeoutExpired as error:
            # Do not block indefinitely waiting on an uninterruptible driver.
            result.update(status='CLEANUP_FAILED', error='worker not reaped')
            stdout = error.output or ''
            stderr = error.stderr or ''
            process.stdout.close()
            process.stderr.close()
        result.update(stdout=stdout.decode(errors='replace')
                      if isinstance(stdout, bytes) else stdout,
                      stderr=stderr.decode(errors='replace')
                      if isinstance(stderr, bytes) else stderr,
                      seconds=time.monotonic() - start,
                      returncode=process.returncode)
        try:
            result['observed_errors'] = observed_errors(result['stdout'], request_id)
        except (ValueError, KeyError, TypeError) as error:
            # Keep TIMEOUT/CLEANUP_FAILED as well as protocol corruption.
            result['protocol_error'] = str(error)
        return result
    except BaseException:
        process.kill()
        try:
            process.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            process.stdout.close()
            process.stderr.close()
        raise
    result.update(stdout=stdout, stderr=stderr, returncode=process.returncode,
                  seconds=time.monotonic() - start)
    try:
        result['observed_errors'] = observed_errors(stdout, request_id)
        events = [json.loads(line) for line in stdout.splitlines()]
        if not events or any(e.get('request_id') != request_id for e in events):
            raise ValueError('missing or mismatched request identity')
        finals = [e for e in events if e.get('event') == 'result']
        if len(finals) != 1 or finals[0] is not events[-1]:
            raise ValueError('missing, duplicate or nonterminal result')
        final = finals[0]
        if final['status'] == 'ERROR':
            if process.returncode != 1:
                raise ValueError('invalid failed result exit code')
            result['error'] = final.get('error')
            result['shutdown_error'] = final.get('shutdown_error')
            return result
        if process.returncode != 0 or final['status'] != 'OK':
            raise ValueError('invalid successful result')
        result.update(status='OK', **checked_sample(final))
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        result.update(status='PROTOCOL_ERROR', error=str(error))
    return result


def query(timeout=5, *, on_worker=None):
    request_id = secrets.token_hex(16)
    return supervise([sys.executable, '-B', str(Path(__file__).resolve()),
                      '--worker', request_id], request_id, timeout,
                     on_worker=on_worker)


def session_worker(fd):
    """Service exactly one fresh compute snapshot per supervisor request."""
    with socket.socket(fileno=fd) as peer, peer.makefile('rb') as commands:
        initialized = False
        try:
            while True:
                # The operation and nonce have fixed widths. EOF closes a lease
                # whose supervisor exited without sending an explicit shutdown.
                command = commands.read(33)
                if not command:
                    return 0
                if len(command) != 33 or command[:1] not in (b'Q', b'X'):
                    return 1
                request_id = command[1:].decode('ascii')

                def reply(**fields):
                    data = json.dumps(dict(request_id=request_id, **fields)).encode()
                    peer.sendall(len(data).to_bytes(4, 'big') + data)

                def call(name, function, *args):
                    reply(event='begin', api=name)
                    return function(*args)

                try:
                    if command[:1] == b'X':
                        if initialized:
                            initialized = False
                            call('shutdown', nvml.nvmlShutdown)
                        reply(event='result', status='OK')
                        return 0
                    if not initialized:
                        reply(event='begin', api='import_pynvml')
                        import pynvml as nvml
                        call('init', nvml.nvmlInit)
                        initialized = True
                    count, pids, memory = compute_processes(nvml, call)
                    reply(event='result', status='OK', device_count=count,
                          pids=pids, process_memory=memory, monotonic=time.monotonic())
                except Exception as error:
                    reply(event='result', status='ERROR', error=dict(
                        type=type(error).__name__, message=str(error),
                        nvml_code=getattr(error, 'value', None)))
                    return 1
        finally:
            if initialized:
                nvml.nvmlShutdown()


def receive_frame(peer, deadline):
    def read(size):
        data = bytearray()
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('NVML response deadline reached')
            peer.settimeout(remaining)
            part = peer.recv(size - len(data))
            if not part:
                raise EOFError('NVML session worker exited')
            data.extend(part)
        return data

    size = int.from_bytes(read(4), 'big')
    if not 0 < size <= 4 << 20:
        raise ValueError('invalid NVML session response size')
    return json.loads(read(size))


def fresh_sample(row, calls, first):
    sample = checked_sample(row)
    prefix = ['import_pynvml', 'init'] if first else []
    count = sample['device_count']
    if len(calls) != len(prefix) + 1 + 2 * count:
        raise ValueError('incomplete fresh NVML query')
    expected = prefix + ['device_count']
    for index in range(count):
        expected.extend((f'handle[{index}]', f'compute_v3[{index}]'))
    if calls != expected or not isinstance(sample['process_memory'], list):
        raise ValueError('incomplete fresh NVML query')
    return sample


def verify_lease_samples(receipt, samples):
    """Replay a complete, unrotated strict lease including worker shutdown."""
    if (receipt.get('status') != 'COMPLETED' or receipt.get('child_returncode') != 0
            or receipt.get('compute_backend') != 'nvml' or not samples):
        raise ValueError('incomplete strict NVML lease')
    if 'nvml_worker_lifetime' not in receipt:
        if 'nvml_session' in receipt or any(
                row.get('status') != 'OK' or row.get('returncode') != 0 or
                'worker_lifetime' in row for row in samples):
            raise ValueError('incomplete one-shot NVML sample')
        return
    session = receipt['nvml_session']
    pid = session['worker_pid']
    if (receipt['nvml_worker_lifetime'] != 'lease' or type(pid) is not int or
            pid <= 0 or session['status'] != 'OK' or
            session['worker_reaped'] is not True or session['worker_returncode'] != 0
            or session['queries'] != len(samples) or session['completed_queries'] != len(samples)):
        raise ValueError('incomplete NVML worker lifetime')
    ids = set()
    for index, row in enumerate([*samples, session['shutdown']]):
        last = index == len(samples)
        nonce = row['request_id']
        if (row['worker_lifetime'] != 'lease' or row['worker_pid'] != pid
                or row['operation'] != ('shutdown' if last else 'query')
                or row['status'] != 'OK' or not isinstance(nonce, str)
                or len(nonce) != 32 or any(c not in '0123456789abcdef' for c in nonce)
                or nonce in ids):
            raise ValueError('invalid lease-scoped NVML sample identity')
        ids.add(nonce)
        if not last:
            fresh_sample(row, row['api_calls'], index == 0)
        elif row['api_calls'] != ['shutdown']:
            raise ValueError('missing NVML shutdown')


class LeaseSession:
    """Own the NVML handle in a killable process for a single strict lease."""

    def __init__(self, timeout=5):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('timeout must be finite and positive')
        self.timeout = timeout
        self.queries = 0
        self.completed = 0
        self.failed = False
        self.peer, child = socket.socketpair()
        try:
            self.process = subprocess.Popen(
                [sys.executable, '-B', str(Path(__file__).resolve()),
                 '--session-worker-fd', str(child.fileno())],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, pass_fds=(child.fileno(),))
        except BaseException:
            self.peer.close()
            raise
        finally:
            child.close()

    def exchange(self, operation):
        request_id = secrets.token_hex(16)
        start = time.monotonic()
        calls = []
        row = dict(status='ERROR', pids=None, worker_lifetime='lease',
                   operation=operation, worker_pid=self.process.pid,
                   request_id=request_id, api_calls=calls)
        try:
            self.peer.settimeout(self.timeout)
            verb = b'Q' if operation == 'query' else b'X'
            self.peer.sendall(verb + request_id.encode('ascii'))
            while True:
                msg = receive_frame(self.peer, start + self.timeout)
                if not isinstance(msg, dict) or msg.get('request_id') != request_id:
                    raise ValueError('mismatched NVML session response')
                if msg.get('event') == 'begin':
                    if not isinstance(msg.get('api'), str):
                        raise ValueError('invalid NVML session call')
                    calls.append(msg['api'])
                    continue
                if msg.get('event') != 'result':
                    raise ValueError('invalid NVML session reply')
                if msg.get('status') == 'ERROR':
                    row['error'] = msg['error']
                    break
                if msg.get('status') != 'OK':
                    raise ValueError('invalid NVML session result')
                if operation == 'query':
                    observed = msg['monotonic']
                    if (type(observed) not in (int, float) or
                            not start <= observed <= time.monotonic()):
                        raise ValueError('NVML observation outside its query')
                    row.update(fresh_sample(msg, calls, self.completed == 0),
                               monotonic=observed)
                elif calls != (['shutdown'] if self.completed else []):
                    raise ValueError('incomplete NVML shutdown')
                row['status'] = 'OK'
                break
        except TimeoutError as error:
            row.update(status='TIMEOUT', error=str(error))
        except (OSError, EOFError, KeyError, ValueError, TypeError, AttributeError) as error:
            row.update(status='PROTOCOL_ERROR', error=str(error))
        row['seconds'] = time.monotonic() - start
        return row

    def query(self):
        if self.failed:
            raise RuntimeError('NVML session already failed')
        self.queries += 1
        self.failed = True
        row = self.exchange('query')
        if row['status'] == 'OK':
            self.completed += 1
            self.failed = False
        return row

    def close(self):
        shutdown = None
        try:
            if not self.failed:
                shutdown = self.exchange('shutdown')
        finally:
            self.peer.close()
            try:
                if shutdown is None or shutdown['status'] != 'OK':
                    self.process.kill()
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
        code = self.process.returncode
        ok = shutdown is not None and shutdown['status'] == 'OK' and code == 0
        state = 'ABORTED' if self.failed and code is not None else 'ERROR'
        return dict(status='OK' if ok else state, shutdown=shutdown,
                    worker_pid=self.process.pid, worker_returncode=code,
                    worker_reaped=code is not None, queries=self.queries,
                    completed_queries=self.completed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', help=argparse.SUPPRESS)
    parser.add_argument('--timeout', type=float, default=5)
    parser.add_argument('--session-worker-fd', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.session_worker_fd is not None:
        return session_worker(args.session_worker_fd)
    if args.worker:
        return worker(args.worker)
    result = query(args.timeout)
    print(json.dumps(result), flush=True)
    return 0 if result['status'] == 'OK' else 1


if __name__ == '__main__':
    sys.exit(main())
