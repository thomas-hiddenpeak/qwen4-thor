"""Original VP9 blue to red video and two alternatives in each order."""
from pathlib import Path
import subprocess
import sys
root=Path.cwd()
d=Path(__file__).resolve().parent
assert d.parent==root/'build'
f=root/'tests/fixtures/file_video'
out=d/'inputs'
raw=d/'blue.rgb'
raw.write_bytes(b''.join(bytes(c)*(96*64) for c in [(0,0,255)]*6+[(255,0,0)]*6))
def call(cmd):
    subprocess.run(cmd,cwd=out,check=True,capture_output=True,timeout=30)
call(['gst-launch-1.0','-q','filesrc','location='+str(raw),'blocksize=18432','!',
      'rawvideoparse','format=rgb','width=96','height=64','framerate=2/1','!',
      'videoconvert','!','video/x-raw,format=I420','!','vp9enc','threads=1',
      'deadline=1000000','keyframe-max-dist=1','!','webmmux','!',
      'filesink','location=blue.webm'])
def mux(name,sources,selected,live=False):
    cmd=['ffmpeg','-hide_banner','-nostdin','-v','error','-n','-fflags','+bitexact']
    for s in sources:cmd+=['-i',str(s)]
    for i in range(len(sources)):cmd+=['-map',str(i)+':0']
    cmd+=['-c','copy','-map_metadata','-1','-fflags','+bitexact']
    for i in range(len(sources)):cmd+=['-disposition:'+str(i),'default' if i in selected else '0']
    if live:cmd+=['-live','1']
    call(cmd+['-write_crc32','0',name])
for name,select in [('first',[0]),('second',[1]),('both',[0,1]),('neither',[])]:
    mux(name+'.mkv',[f/'transition.mkv','blue.webm'],select)
mux('audio-first.mkv',[f/'audio-only.mkv',f/'transition.mkv','blue.webm'],[0,2])
mux('live.webm',[f/'transition-vp8.webm','blue.webm'],[1],True)
mux('one.mkv',['blue.webm'],[])
mux('red.mkv',[f/'transition.mkv'],[0])
mux('blue-first.mkv',['blue.webm',f/'transition.mkv'],[1])
