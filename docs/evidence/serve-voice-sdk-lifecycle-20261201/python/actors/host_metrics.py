"""Passive procfs observations; each optional source can be absent independently."""
from datetime import datetime, timezone
from pathlib import Path
import time
def lines(path):
    try:return path.read_text().splitlines()
    except OSError:return []
def memory(path,names):
    data={}
    for line in lines(path):
        key,sep,value=line.partition(':')
        if sep and key in names:data[key]=int(value.split()[0])*1024
    return data
def snapshot(pid):
    vm={k:int(n) for k,n in (l.split() for l in lines(Path('/proc/vmstat'))) if k.startswith(('compact_','allocstall','pgscan_direct','oom_kill'))}
    return dict(utc=datetime.now(timezone.utc).isoformat(),monotonic=time.monotonic(),host=memory(Path('/proc/meminfo'),{'MemTotal','MemAvailable','MemFree','CmaFree','CmaTotal','Cached','AnonPages','Shmem','Dirty','SUnreclaim','Unevictable','SwapFree'}),vm=vm,buddy=lines(Path('/proc/buddyinfo')),pressure=lines(Path('/proc/pressure/memory')),
                model=memory(Path('/proc')/str(pid)/'status',{'VmRSS','RssFile','RssAnon','VmLck','VmPin'}) if pid else {})
