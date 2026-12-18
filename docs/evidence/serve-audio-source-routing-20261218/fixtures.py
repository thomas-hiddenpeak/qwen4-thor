"""Build only local audio fixtures. The runner does not launch ffmpeg."""
import hashlib,json,subprocess,pathlib,sys
here=pathlib.Path(__file__).resolve().parent
media=here/'media'
root=here.parents[1]
src=root/'tests/fixtures/asr/asr_zh.wav'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert sha(src)=='46dbc998c9d1d48111267c40741dd3200f2e5bcf4075f8c4c97f4451160dce50'
def enc(path,*opts):
    if path.exists():return
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-threads','1',*map(str,opts),'-map_metadata','-1','-threads','1','-bitexact',str(path)]
    subprocess.run(cmd,check=True,timeout=18)
def tag(s,footer=False):
    frame=b'TIT2'+len(s).to_bytes(4,'big')+b'\0\0'+s
    header=b'ID3\4\0'+bytes([16 if footer else 0,0,0,0,len(frame)])
    return header+frame+(b'3DI'+header[3:] if footer else b'')
import os, wave
plugins=here/'plugins'
plugins.mkdir(exist_ok=True)
for mod in ('coreelements','wavparse','audioconvert','lame','audioparsers','voaacenc','flac'):
    target=pathlib.Path('/usr/lib/aarch64-linux-gnu/gstreamer-1.0')/('libgst'+mod+'.so')
    assert target.is_file()
    if not (plugins/target.name).exists():(plugins/target.name).symlink_to(target)
env=dict(os.environ,GST_PLUGIN_SYSTEM_PATH_1_0=str(plugins),GST_PLUGIN_SYSTEM_PATH=str(plugins),
    GST_PLUGIN_PATH='',GST_PLUGIN_PATH_1_0='',GST_REGISTRY=str(here/'registry.bin'),GST_REGISTRY_1_0=str(here/'registry.bin'))
with wave.open(str(src),'rb') as f, wave.open(str(here/'padded.wav'),'wb') as dst:
    assert f.getsampwidth()==2 and f.getframerate()==16000 and f.getnchannels()==1
    dst.setparams(f.getparams())
    dst.writeframes(f.readframes(f.getnframes())+bytes(2*((-f.getnframes())%1024+2048)))
for ext,options in [('mp3',['lamemp3enc','!','mpegaudioparse']),
                    ('flac',['flacenc']),('aac',['voaacenc','!','aacparse','!','audio/mpeg,mpegversion=4,stream-format=adts'])]:
    path=media/('voice.'+ext)
    file=here/'padded.wav' if ext=='aac' else src
    cmd=['gst-launch-1.0','-q','-e','filesrc','location='+str(file),'!','wavparse','!','audioconvert','!',*options,'!','filesink','location='+str(path)]
    if not path.exists():subprocess.run(cmd,env=env,timeout=18,check=True)
    raw=path.read_bytes()
    assert not raw.startswith(b'ID3')
    (media/('tagged.'+ext)).write_bytes(tag(b'\0voice',True)+raw)
# A video pad preceding the actual audio will not cause premature rejection.
for fmt,v,a in [('webm','vp8.webm','tone.opus'),('mp4','h264.mp4','tone.m4a')]:
    enc(media/('movie.'+fmt),'-i',root/'tests/fixtures/file_video'/v,'-i',root/'tests/fixtures/file_audio'/a,
        '-map','0:v:0','-map','1:a:0','-c','copy')
# The first track must remain selected even when a later one is marked default.
enc(media/'two.mkv','-i',media/'voice.flac','-i',root/'tests/fixtures/file_audio/tone.flac',
    '-map','0:a:0','-map','1:a:0','-disposition:a:0','0','-disposition:a:1','default','-c','copy')
files=sorted(media.iterdir())
manifest=dict(source=sha(src),files={p.name:dict(bytes=p.stat().st_size,sha256=sha(p)) for p in files},
    plugin_hashes={p.name:sha(p) for p in plugins.iterdir()},fixture_muxer=subprocess.check_output(['ffmpeg','-version'],text=True).splitlines()[0])
(here/'fixtures.json').write_text(json.dumps(manifest,indent=2)+'\n')
