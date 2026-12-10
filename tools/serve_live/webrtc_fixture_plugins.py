"""Stage the GStreamer libraries used by WebRTC audio fixtures."""
import os
from pathlib import Path
import sysconfig
import tempfile


CODEC_MODULES = {'OPUS': 'opus', 'PCMU': 'mulaw', 'PCMA': 'alaw'}


def software_plugins(directory, env, retained=None, codecs=('OPUS',), *, user_defaults=False):
    location = Path('/usr/lib') / sysconfig.get_config_var('MULTIARCH') / 'gstreamer-1.0'
    defaults = str(location)
    if user_defaults:
        data_home = Path(env.get('XDG_DATA_HOME') or Path.home() / '.local/share')
        defaults = os.pathsep.join((str(data_home / 'gstreamer-1.0/plugins'), defaults))
    system = env.get('GST_PLUGIN_SYSTEM_PATH_1_0', env.get('GST_PLUGIN_SYSTEM_PATH', defaults))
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
            if module == 'nice' and retained is not None:
                candidates.append(retained / name)
            source = next((path for path in candidates
                           if os.path.isfile(path) and os.access(path, os.R_OK)), None)
            if source is None:
                raise RuntimeError(f'WebRTC audio fixture requires {name}')
            (staged / name).symlink_to(source.resolve(strict=True))
        staged.rename(directory)
    env.update(GST_PLUGIN_PATH_1_0='', GST_PLUGIN_SYSTEM_PATH_1_0=str(directory))
