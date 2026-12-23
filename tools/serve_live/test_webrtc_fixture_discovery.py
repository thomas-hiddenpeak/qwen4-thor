"""Check discovery at the standalone WebRTC audio acceptance entry point."""
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import unittest

from tools.serve_live.webrtc_fixture_plugins import software_plugins


ROOT = Path(__file__).resolve().parents[2]
COMMON = ('coreelements', 'app', 'audioconvert', 'audioresample', 'opus', 'rtp',
          'rtpmanager', 'nice', 'dtls', 'srtp', 'sctp', 'webrtc')


class WebRtcFixtureDiscovery(unittest.TestCase):
    def setUp(self):
        build = ROOT / 'build'
        build.mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=build)
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def test_selected_codecs_and_search_precedence(self):
        extra, system, retained = (self.work / d for d in ('extra', 'system', 'retained'))
        for directory in (extra, system, retained):
            directory.mkdir()
        for name in (*COMMON, 'alaw', 'mulaw', 'videotestsrc'):
            source = retained if name == 'nice' else system
            (source / f'libgst{name}.so').touch()
        custom = extra / 'libgstopus.so'
        custom.touch()
        env = {'GST_PLUGIN_PATH': str(extra), 'GST_PLUGIN_SYSTEM_PATH': str(system)}
        staged = self.work / 'plugins'
        software_plugins(staged, env, retained, ('OPUS', 'PCMU', 'PCMU'))
        self.assertEqual({p.name for p in staged.iterdir()},
                         {f'libgst{name}.so' for name in (*COMMON, 'mulaw')})
        self.assertEqual((staged / custom.name).resolve(), custom)
        self.assertEqual((staged / 'libgstnice.so').resolve(), retained / 'libgstnice.so')
        self.assertEqual(env['GST_PLUGIN_PATH_1_0'], '')
        self.assertEqual(env['GST_PLUGIN_SYSTEM_PATH_1_0'], str(staged))

    def test_missing_codec_preserves_existing_discovery(self):
        system = self.work / 'system'
        system.mkdir()
        for name in COMMON:
            (system / f'libgst{name}.so').touch()
        env = {'GST_PLUGIN_PATH_1_0': '', 'GST_PLUGIN_SYSTEM_PATH_1_0': str(system)}
        initial = dict(env)
        with self.assertRaisesRegex(RuntimeError, 'requires libgstalaw.so'):
            software_plugins(self.work / 'plugins', env, system, ('OPUS', 'PCMA'))
        self.assertEqual(env, initial)
        self.assertEqual(list(self.work.iterdir()), [system])

    def test_user_defaults_and_explicit_empty_system_path(self):
        data_home = self.work / 'data'
        user = data_home / 'gstreamer-1.0/plugins'
        user.mkdir(parents=True)
        for name in COMMON:
            (user / f'libgst{name}.so').touch()
        env = {'XDG_DATA_HOME': str(data_home)}
        staged = self.work / 'plugins'
        software_plugins(staged, env, user_defaults=True)
        self.assertTrue(all(p.resolve().parent == user for p in staged.iterdir()))
        # A versioned empty system path overrides the user and legacy roots.
        blocked = {'XDG_DATA_HOME': str(data_home), 'GST_PLUGIN_SYSTEM_PATH': str(user),
                   'GST_PLUGIN_SYSTEM_PATH_1_0': ''}
        with self.assertRaisesRegex(RuntimeError, 'requires libgstcoreelements.so'):
            software_plugins(self.work / 'disabled', blocked, user_defaults=True)
        (user / 'libgstnice.so').unlink()
        blocked['GST_PLUGIN_PATH_1_0'] = str(user)
        with self.assertRaisesRegex(RuntimeError, 'requires libgstnice.so'):
            software_plugins(self.work / 'missing-nice', blocked, user_defaults=True)

    def test_unreadable_search_entries_fall_back_to_readable_plugins(self):
        private, partial, system = (self.work / name for name in ('private', 'partial', 'system'))
        for root in (private, partial, system):
            root.mkdir()
        for name in COMMON:
            (system / f'libgst{name}.so').touch()
        denied = partial / 'libgstopus.so'
        denied.touch(mode=0)
        private.chmod(0)
        self.addCleanup(private.chmod, 0o700)
        if os.access(private, os.X_OK) or os.access(denied, os.R_OK):
            self.skipTest('requires an unprivileged identity')
        env = {'GST_PLUGIN_PATH_1_0': os.pathsep.join((str(private), str(partial))),
               'GST_PLUGIN_SYSTEM_PATH_1_0': str(system)}
        staged = self.work / 'plugins'
        software_plugins(staged, env)
        self.assertEqual({p.resolve() for p in staged.iterdir()}, set(system.iterdir()))

    def test_cold_cli_only_probes_selected_audio_plugins(self):
        python = Path('/usr/bin/python3')
        if not python.is_file() or subprocess.run([
                python, '-c', "import gi; gi.require_version('GstWebRTC', '1.0')"],
                capture_output=True).returncode:
            self.skipTest('requires the GStreamer WebRTC bindings')
        system = Path('/usr/lib') / sysconfig.get_config_var('MULTIARCH') / 'gstreamer-1.0'
        extra = os.environ.get('GST_PLUGIN_PATH_1_0', os.environ.get('GST_PLUGIN_PATH', ''))
        roots = [Path(p) for p in extra.split(os.pathsep) if p] + [system]
        work = self.work
        plugins = work / 'offered'
        plugins.mkdir()
        for name in (*COMMON, 'alaw', 'mulaw', 'videotestsrc'):
            library = 'libgst' + name + '.so'
            source = next((root / library for root in roots if (root / library).is_file()), None)
            if source is None:
                self.skipTest('requires ' + library)
            (plugins / library).symlink_to(source)
        # Observe the registry at the first worker launch. The probe exits
        # before a peer or network interface is needed.
        worker = work / 'audio-probe'
        worker.write_text(
            f'#!{sys.executable}\n'
            'import json, os\n'
            'from pathlib import Path\n'
            'registry = Path(os.environ["GST_REGISTRY_1_0"])\n'
            'blob = registry.read_bytes()\n'
            'names = ("opus", "alaw", "mulaw", "videotestsrc")\n'
            'found = [n for n in names if ("libgst"+n+".so").encode() in blob]\n'
            'Path(__file__).with_suffix(".json").write_text(json.dumps(found))\n')
        worker.chmod(0o700)
        caller = work / 'caller-registry.bin'
        env = dict(os.environ, GST_PLUGIN_PATH_1_0='',
                   GST_PLUGIN_SYSTEM_PATH_1_0=str(plugins), GST_REGISTRY_1_0=str(caller))
        probe = worker.with_suffix('.json')
        for frozen in (False, True):
            with self.subTest(frozen=frozen):
                if frozen:
                    caller.write_bytes(b'caller-owned registry')
                probe.unlink(missing_ok=True)
                result = subprocess.run([
                    python, '-B', ROOT / 'tools/serve_live/webrtc_media_acceptance.py',
                    '--worker', worker, '--codec', 'PCMA', '--output', work / 'result.json'],
                    env=dict(env, GST_REGISTRY_UPDATE='no' if frozen else 'yes'),
                    capture_output=True, text=True, timeout=20)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(probe.is_file(), result.stderr)
                self.assertEqual(json.loads(probe.read_text()), ['opus', 'alaw'])
                if frozen:
                    self.assertEqual(caller.read_bytes(), b'caller-owned registry')
                else:
                    self.assertFalse(caller.exists())


if __name__ == '__main__':
    unittest.main()
