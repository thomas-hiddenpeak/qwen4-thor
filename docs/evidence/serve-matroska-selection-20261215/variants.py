from pathlib import Path
import subprocess
d=Path(__file__).resolve().parent
assert d.parent==Path.cwd()/'build'
f=Path('tests/fixtures/file_video').resolve()
i=d/'inputs'
out=d/'variants'
out.mkdir()
def alter(data, prior, after, at=0):
    assert len(prior)==len(after)
    pos=-1
    for n in range(at+1):
        pos=data.index(prior,pos+1)
    return data[:pos]+after+data[pos+len(prior):]
# The ffmpeg fixtures omit CRC. Replace only fixed-length TrackEntry fields.
first=(i/'first.mkv').read_bytes()
two=(i/'second.mkv').read_bytes()
lacing=b'\x9c\x81\x00'
disable=b'\xb9\x81\x00'
for src,target in [(first,'disabled-first'),(two,'disabled-second')]:
    assert src.count(lacing)==2
    (out/(target+'.mkv')).write_bytes(alter(src,lacing,disable,int(src==two)))
(out/'disabled-all.mkv').write_bytes(first.replace(lacing,disable))
(out/'bad-flag.mkv').write_bytes(alter(first,lacing,b'\xb9\x81\x02'))
(out/'duplicate-flag.mkv').write_bytes(alter(two,lacing,b'\x88\x81\x01'))
(out/'duplicate-number.mkv').write_bytes(alter(two,b'\xd7\x81\x02',b'\xd7\x81\x01'))
uid=b'\x73\xc5\x88'
for value,label in [(1,'duplicate-uid'),(0,'zero-uid'),(2**63+29,'large-uid')]:
    (out/(label+'.mkv')).write_bytes(alter(two,uid+(2).to_bytes(8,'big'),uid+value.to_bytes(8,'big')))
(out/'unknown-codec.mkv').write_bytes(alter(two,b'V_VP9',b'V_ZZZ'))
(out/'unknown-secondary.mkv').write_bytes(alter(first,b'V_VP9',b'V_ZZZ'))
subprocess.run(['ffmpeg','-nostdin','-v','error','-n','-i',f/'h264.mkv','-i',i/'blue.webm',
  '-map','0:v:0','-map','1:v:0','-c','copy','-map_metadata','-1','-fflags','+bitexact',
  '-disposition:0','default','-disposition:1','0','-write_crc32','0',out/'short.mkv'],check=True,timeout=12)
