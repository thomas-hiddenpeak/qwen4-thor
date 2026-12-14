"""Observe our own three live children during isolated CPU-only calls."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
engine, deps, work = [Path(arg).resolve(strict=True) for arg in sys.argv[1:4]]
sys.path[:0] = [str(ROOT), str(deps/'sip-media/deps/root/usr/lib/python3/dist-packages')]
os.environ.update(CUDA_VISIBLE_DEVICES='', MALLOC_ARENA_MAX='2', TMPDIR=str(work),
                  Q4T_SIP_WORKER=str(engine/'q4t-live-sip'),
                  Q4T_SIP_MEDIA_WORKER=str(engine/'q4t-sip-media'))
if '--standalone' in sys.argv:
    os.environ.pop('MALLOC_ARENA_MAX')
from tools.serve_live import webrtc_media_acceptance as rtc, test_sip_dialog, test_sip_media
from tools.serve_live.webrtc_fixture_plugins import software_plugins, CODEC_MODULES

names = ('q4t-live-sip', 'q4t-sip-media', 'q4t-live-webrtc')
rows, watches = [], []


def observe(child, row):
    base = Path('/proc') / str(child.pid)
    for _ in range(12000):
        if child.returncode is not None:
            return
        try:
            status = (base/'status').read_text()
            limits = (base/'limits').read_text()
        except (FileNotFoundError, ProcessLookupError):
            return
        if 'VmPeak:' not in status:
            return
        found = re.search(r'^Max address space\s+(\w+)\s+(\w+)', limits, re.M)
        if found:
            row['last_limits'] = list(found.groups())
        for k in ('VmPeak', 'VmHWM', 'Threads'):
            value = re.search(r'^' + k + r':\s+(\d+)', status, re.M)
            if value:
                row[k] = max(row.get(k, 0), int(value[1]))
        row['samples'] += 1
        time.sleep(.005)


class Observed(subprocess.Popen):
    def kill(self):
        for _, child, row in watches:
            if self is child:
                row['fixture_kill'] = True
        super().kill()

    def __init__(self, args, *rest, **options):
        super().__init__(args, *rest, **options)
        if isinstance(args, (tuple, list)) and Path(args[0]).name in names:
            row = dict(pid=self.pid, role=Path(args[0]).name, samples=0)
            rows.append(row)
            thread = threading.Thread(target=observe, args=(self, row), daemon=True)
            watches.append((thread, self, row))
            thread.start()


def main():
    result = dict(binaries={name: sha256((engine/name).read_bytes()).hexdigest() for name in names},
                  arenas=os.environ.get('MALLOC_ARENA_MAX'))
    nice = deps/'webrtc-media/deps/root/usr/lib/aarch64-linux-gnu/gstreamer-1.0'
    with tempfile.TemporaryDirectory(dir=work) as stage:
        software_plugins(Path(stage)/'plugins', os.environ, retained=nice, codecs=tuple(CODEC_MODULES))
        os.environ.update(GST_REGISTRY_1_0=str(Path(stage)/'gst.bin'), GST_REGISTRY_UPDATE='yes')
        rtc.Gst.init(None)
        with patch.object(subprocess, 'Popen', Observed):
            suite = unittest.TestSuite([test_sip_dialog.DialogTest('test_call_answer_ack_secure_audio_and_carrier_hangup')])
            if '--full' in sys.argv:
                suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(test_sip_media.MediaTest))
            outcome = unittest.TextTestRunner(verbosity=2).run(suite)
            assert outcome.wasSuccessful() and not outcome.skipped
            result['sip_tests'] = outcome.testsRun
            result['rtc'] = [rtc.exchange(str(engine/'q4t-live-webrtc'), codec)
                             for codec in (tuple(CODEC_MODULES) if '--full' in sys.argv else ('OPUS',))]
    for thread, child, row in watches:
        thread.join(2)
        assert not thread.is_alive() and child.poll() is not None
        row['exit'] = child.returncode
    assert {row['role'] for row in rows} == set(names)
    result['workers'] = rows
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
