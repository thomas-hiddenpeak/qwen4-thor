"""Observe a single identified decoder worker stall and a new, independent call."""
import concurrent.futures
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import ssl
import tarfile
import time

from tools.evalscope import gpu_exclusive
from tools.serve_ops import diagnose, privacy


TARGET = 'constraint_step_timeout'
IDLE = ('structured_workers_active', 'structured_cleanup_pending',
        'structured_active', 'structured_preparing', 'active_chats')
COUNTERS = ('requests_total', 'requests_error_total', 'requests_success_total',
            'structured_workers_started_total', 'structured_workers_reaped_total',
            'structured_compile_timeouts_total')


def request_from_archive(origin):
    with tarfile.open(origin / 'capacity.wire.tar.gz') as source:
        wire = source.extractfile('fallback/light/http.json.gz').read()
    call = json.loads(gzip.decompress(wire))['dispatch']
    assert call['path'] == '/v1/responses' and call['method'] == 'POST'
    body = call['request']
    assert body['stream'] is False and body['temperature'] == 0
    assert body['tools'][1]['tools'][0]['name'] == 'read_project_record'
    return body


def post(port, certificate, key, body):
    context = ssl.create_default_context(cafile=certificate)
    conn = http.client.HTTPSConnection('127.0.0.1', port, context=context, timeout=40)
    try:
        conn.request('POST', '/v1/responses', body=json.dumps(body).encode(),
                     headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        response = conn.getresponse()
        raw = response.read(65537)
        assert len(raw) < 65537 and key.encode() not in raw
        return response.status, raw
    finally:
        conn.close()


def stall(model, model_start, exe, log, future):
    # No other business or control call is submitted during this window.
    until = time.monotonic() + 30
    while time.monotonic() < until and not future.done():
        events = privacy.read_log(log)['events']
        rows = [r for r in events if r['kind'] == 'request']
        if rows and rows[-1].get('stage') == 'decode' and rows[-1].get('event') == 'stage':
            assert sum(r.get('event') == 'begin' for r in rows) == 1
            assert not any(r.get('event') == 'end' for r in rows)
            assert any(r.get('stage') == 'grammar_compile' for r in rows)
            assert any(r.get('event') == 'admitted' for r in rows)
            records = gpu_exclusive.processes()
            assert model.poll() is None and records[model.pid]['start_ticks'] == model_start
            (pid, worker), = [(p, v) for p, v in records.items()
                              if v['ppid'] == model.pid and '--q4t-grammar-worker' in v['argv']]
            fd = os.pidfd_open(pid)
            try:
                current = gpu_exclusive.processes()[pid]
                assert current['start_ticks'] == worker['start_ticks']
                assert current['ppid'] == model.pid and '--q4t-grammar-worker' in current['argv']
                assert os.path.samefile(f'/proc/{pid}/exe', exe)
                assert os.path.samefile(f'/proc/{model.pid}/exe', exe)
                assert not future.done() and model.poll() is None
                start = time.monotonic_ns()
                signal.pidfd_send_signal(fd, signal.SIGSTOP)
            finally:
                os.close(fd)
            for _ in range(100):
                stat = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
                assert int(stat[19]) == worker['start_ticks'] and int(stat[1]) == model.pid
                if stat[0] == 'T':
                    return start, dict(model_pid=model.pid, model_start=model_start, pid=pid,
                                       worker_start=worker['start_ticks'], stage='decode',
                                       decode_ms=rows[-1]['elapsed_ms'], stopped=True)
                time.sleep(.002)
            raise RuntimeError('worker stop was not observed')
        time.sleep(.005)
    raise RuntimeError('decode was not observed before the request ended')


def validate_failure(status, raw):
    body = json.loads(raw)
    assert status == 503 and body['error']['code'] == TARGET
    assert not any(k in body for k in ('output', 'choices', 'usage'))
    return body


def drained(get, port, proc):
    until = time.monotonic() + 6
    while time.monotonic() < until:
        assert proc.poll() is None
        code, raw = get(port, '/metrics')
        assert code == 200
        fields = dict(line.rsplit(' ', 1) for line in raw.decode().splitlines()
                      if line.startswith('q4t_'))
        row = {k: int(fields['q4t_' + k]) for k in (*IDLE, *COUNTERS)}
        if (not any(row[k] for k in IDLE) and
                row['structured_workers_started_total'] == row['structured_workers_reaped_total']):
            assert get(port, '/readyz')[0] == 200
            return row
        time.sleep(.05)
    raise RuntimeError('model did not drain')


def exercise(origin, get, save, proc, exe, op, front, cert, key, dest):
    body = request_from_archive(origin)
    model_start = gpu_exclusive.processes()[proc.pid]['start_ticks']
    initial = drained(get, op, proc)
    assert not any(initial.values())
    log = dest / 'model.log'
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        submitted = pool.submit(post, front, cert, key, body)
        start, proof = stall(proc, model_start, exe, log, submitted)
        save(dest / 'stop.json', proof)
        status, raw = submitted.result(timeout=18)
        elapsed = (time.monotonic_ns() - start) / 1e6
    (dest / 'failure.wire').write_bytes(raw)
    save(dest / 'http.json', dict(status=status, stop_to_reply_ms=elapsed))
    validate_failure(status, raw)
    metrics = drained(get, op, proc)
    assert metrics['requests_total'] == metrics['requests_error_total'] == 1
    assert not metrics['requests_success_total'] and not metrics['structured_compile_timeouts_total']
    assert metrics['structured_workers_reaped_total'] == 1
    current = gpu_exclusive.processes().get(proof['pid'], {})
    assert current.get('start_ticks') != proof['worker_start']
    return dict(stop=proof, stop_to_reply_ms=elapsed, initial=initial, failed=metrics,
                status=status, code=TARGET, body_sha256=hashlib.sha256(raw).hexdigest())


def postcheck(report, get, proc, op, folder):
    final = drained(get, op, proc)
    assert final['requests_error_total'] == 1 and final['requests_success_total'] == 2
    assert final['requests_total'] == 3 and final['structured_workers_reaped_total'] > 1
    assert final['structured_compile_timeouts_total'] == 0
    assert gpu_exclusive.processes()[proc.pid]['start_ticks'] == report['stop']['model_start']
    projection = privacy.read_log(folder / 'model.log')
    assert not projection['tail_only'] and not projection['omitted_older_events']
    finding = diagnose.structured_log_errors(projection)
    assert finding == dict(request_ends={TARGET: 1}, http_errors={TARGET: 1},
                           current_process_proven=False)
    rows = [r for r in projection['events'] if r.get('event') == 'end']
    assert [r['reason'] for r in rows] == [TARGET, 'completed', 'completed']
    assert all(r['released'] for r in rows)
    return dict(report, final=final, same_model=True, observed=finding,
                released=[r['released'] for r in rows])
