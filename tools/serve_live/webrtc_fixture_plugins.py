"""Stage the GStreamer libraries used by WebRTC audio fixtures."""
import os
from pathlib import Path
import sysconfig
import tempfile


RETAINED_NICE = (Path(__file__).resolve().parents[2] /
                 '.q4t-work/serve-live-20261123/webrtc-media/deps/root/'
                 'usr/lib/aarch64-linux-gnu/gstreamer-1.0')
CODEC_MODULES = {'OPUS': 'opus', 'PCMU': 'mulaw', 'PCMA': 'alaw'}


def software_plugins(directory, env, retained=RETAINED_NICE, codecs=('OPUS',)):
    location = Path('/usr/lib') / sysconfig.get_config_var('MULTIARCH') / 'gstreamer-1.0'
    system = env.get('GST_PLUGIN_SYSTEM_PATH_1_0', env.get('GST_PLUGIN_SYSTEM_PATH', str(location)))
    extra = env.get('GST_PLUGIN_PATH_1_0', env.get('GST_PLUGIN_PATH', ''))
    roots = [Path(path) for group in (extra, system) for path in group.split(os.pathsep) if path]
    common = ('coreelements', 'app', 'audioconvert', 'audioresample', 'rtp',
              'rtpmanager', 'nice', 'dtls', 'srtp', 'sctp', 'webrtc')
    codec_modules = dict.fromkeys(CODEC_MODULES[codec] for codec in codecs)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temporary:
        staged = Path(temporary) / 'plugins'
        staged.mkdir(mode=0o700)
        for module in (*common, *codec_modules):
            name = f'libgst{module}.so'
            candidates = [root / name for root in roots]
            if module == 'nice':
                candidates.append(retained / name)
            source = next((path for path in candidates if path.is_file()), None)
            if source is None:
                raise RuntimeError(f'WebRTC audio fixture requires {name}')
            (staged / name).symlink_to(source.resolve(strict=True))
        staged.rename(directory)
    env.update(GST_PLUGIN_PATH_1_0='', GST_PLUGIN_SYSTEM_PATH_1_0=str(directory))
