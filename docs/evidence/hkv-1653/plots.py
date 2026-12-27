"""Static report figures. Optional, requires Matplotlib and Noto Sans CJK."""
import os

from replay import ROOT, GIB, MIB
from evaluate import records

os.environ.setdefault('MPLCONFIGDIR', str(ROOT.parents[2]/'.q4t-work/hkv-1653/mpl'))
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt

navy, teal, rust, grey = '#173654', '#00766c', '#be501d', '#516781'
mpl.rcParams.update({'font.family':'Noto Sans CJK JP', 'font.size':11,
                     'text.color':navy, 'axes.labelcolor':grey,
                     'axes.spines.top':False,'axes.spines.right':False,
                     'axes.edgecolor':'#acbdcb','xtick.color':grey,
                     'ytick.color':grey, 'axes.unicode_minus':False})


def sheet(title, sub):
    f, ax = plt.subplots(2, 2, figsize=(13, 8.6))
    f.subplots_adjust(top=.81,bottom=.14,left=.09,right=.96,wspace=.28,hspace=.67)
    f.text(.055,.93,title,size=21,weight='bold')
    f.text(.055,.879,sub,color=grey,size=12)
    for a in ax.flat:
        a.set_axisbelow(True)
        a.grid(axis='y',color='#e0e9f0', lw=.8)
        a.tick_params(length=0,pad=6)
    return f,ax.flat


def heading(a, title, unit):
    a.set_title(title,loc='left',pad=13,weight='bold',size=13)
    a.set_ylabel(unit)


def storage():
    f, (a,b,c,d) = sheet('200K 单行回放    /    8 KiB 组读取能减少等待，热窗仍有代价',
        'Thor   ·   位置 204841   ·   每种回读方案 7 轮   ·   上排为 SSD 实测，下排右图为条件外推')
    rows = [r for r in records('frontier.csv') if r['pos']=='204841']
    for group, label, color, symbol in [('_32_0','32 KiB',rust,'s'),
                 ('_8_0','8 KiB',teal,'o'),('_8_8','8 KiB 跨一组',navy,'+')]:
        group_rows = [r for r in rows if r['case'].endswith(group)]
        x = [float(r['ram_model_B'])/GIB for r in group_rows]
        y = [float(r['burst_median_ms']) for r in group_rows]
        z = [float(r['read_B'])/MIB for r in group_rows]
        a.scatter(x,y,s=50,c=color,marker=symbol,label=label)
        b.scatter(x,z,s=50,c=color,marker=symbol)
    full = next(r for r in rows if r['window_MiB']=='resident')
    end = float(full['ram_model_B'])/GIB
    for ax in (a,b):
        ax.scatter([end],[0],s=46,c=grey,marker='D',label='全驻留参照')
        ax.set_ylim(bottom=-.06*ax.get_ylim()[1])
    a.legend(loc='upper right',frameon=False,fontsize=10)
    heading(a,'单层整批读完的中位时间','毫秒')
    heading(b,'单层本次传输量','MiB')
    for ax in (a,b):
        ax.set(xlim=(-.1,5),xticks=range(6),
               xlabel='目标 KV 与新增缓冲、元数据预算（GiB）')
    h = [r for r in rows if r['case'].endswith('_8_0')]
    d.scatter([float(r['ram_model_B'])/GIB for r in h],
              [100*float(r['serial_retention']) for r in h],color=teal,s=56)
    d.scatter([end],[100],s=46,c=grey,marker='D')
    d.axhline(90,color=rust,ls='--',lw=1.4)
    d.text(.1,91.8,'90% 参考线',color=rust,size=10)
    d.set(xlim=(-.1,5),xticks=range(6),ylim=(50,105),
          xlabel='目标 KV 与新增缓冲、元数据预算（GiB）')
    heading(d,'假设 12 层同形、串行读回  ·  8 KiB','吞吐保留率（%）')
    d.annotate('78.1%',(2.08,78.1),xytext=(6,-18),textcoords='offset points')
    d.annotate('91.4%',(4.08,91.4),xytext=(-38,9),textcoords='offset points')
    for unit, color, marker in [(8192,teal,'o'),(32768,rust,'s')]:
        trial = [r for r in records('ssd.csv') if r['case']==f'random_{unit}']
        c.scatter([float(r['io_p99_us']) for r in trial],
                  [float(r['mean_MB_s'])/1000 for r in trial],
                  c=color,s=50,marker=marker)
        for r in trial:
            c.annotate(r['qd'],(float(r['io_p99_us']),float(r['mean_MB_s'])/1000),
                xytext=(6, -10 if unit==8192 and r['qd']=='4' else -1),
                textcoords='offset points',fontsize=9,color=color)
    c.set(xlim=(0,800),ylim=(0,3.8),xlabel='单次 I/O p99（微秒），标注为队列深度')
    heading(c,'随机读取  ·  每档 512 次，16 MiB 地址区','GB/s')
    f.text(.055,.04,'数据来自 ssd.csv 和 frontier.csv。下排右图以历史无 MTP 的 58.79 ms 为参照，未计上传、同步或预取。没有 D3 在线 HTTP 测量。',size=10,color=grey)
    f.savefig(ROOT/'frontier.png',dpi=128)
    plt.close(f)


def context():
    f,(a,b,c,d)=sheet('32K 共享前缀    /    三个子请求少存两份，父请求仍决定峰值',
        '左上为历史代码请求长度推算，右上为容量情景。下排均为 10 月同版 HTTP 实测，未启用 D2 或 D3。')
    x = [r for r in records('d2.csv') if r['group']=='01-full-on'
         and r['case']=='repeat-code-32768']
    cap, parent, children, unique = [int(x[i][k])/GIB for i,k in [
        (0,'current_target_KV_B'),(0,'after_D2_target_B'),
        (1,'current_target_KV_B'),(1,'after_D2_target_B')]]
    children -= int(x[1]['idle_target_B'])/GIB
    v = [cap,parent,children,unique]
    a.bar(range(4),v,width=.64,color=[navy,grey,grey,teal])
    for i,n in enumerate(v):
        a.text(i,n+.29,f'{n:.2f}',ha='center')
    a.set(xticks=range(4),xticklabels=['现有四槽','父请求','三子请求','三子共享后'],ylim=(0,11))
    heading(a,'32K 公共前缀  ·  目标 KV 页预算','GiB')
    for w, color in [(1024,navy),(2048,teal)]:
        data=[r for r in records('prefill.csv') if r['tokens']=='262144'
              and r['window_MiB']==str(w)]
        bars=b.bar([i+(-.19 if w==1024 else .19) for i in range(3)],
                 [int(x['scan_once_per_chunk_B'])/GIB for x in data],width=.36,
                 color=color,label=f'{w//1024} GiB 热窗')
        b.bar_label(bars,fmt='%.1f',padding=3,size=10)
    b.set(xticks=range(3),xticklabels=['2048','4096','8192'],ylim=(0,315),
          xlabel='分块长度（token）')
    heading(b,'256K 容量  ·  每块各层冷区各扫一次','累计读量（GiB）')
    b.legend(frameon=False,fontsize=10)
    for run, label, color, off in [('oct_plain','无 MTP',navy,-.19),
                                    ('oct_k3','k3 + suffix',teal,.19)]:
        data=[r for r in records('http.csv') if r['run']==run and int(r['tier'])>=45056]
        for ax, fields in [(c,['ttft_s']), (d,['tpot_ms','itl_p95_ms','itl_p99_ms'])]:
            v=[float(r[k]) for k in fields for r in (data if ax==c else data[-1:])]
            bars=ax.bar([i+off for i in range(len(v))],v,width=.36,color=color,label=label)
            ax.bar_label(bars,fmt='%.1f',padding=3,size=10)
    c.set(xticks=[0,1],xticklabels=['45K','200K'],ylim=(0,320))
    c.legend(frameon=False,fontsize=10)
    d.set(xticks=range(3),xticklabels=['平均 TPOT','ITL p95','ITL p99'],ylim=(0,143))
    heading(c,'首 token 等待时间  ·  单路各 3 请求','秒')
    heading(d,'200K 输出节奏  ·  同色代表同一模式','毫秒')
    f.text(.055,.04,'数据来自 d2.csv、prefill.csv 和 http.csv。父请求在三个子请求之前结束。ITL 取自 EvalScope，MTP 批量发出 token 会拉长部分间隔。',size=10,color=grey)
    f.savefig(ROOT/'context.png',dpi=128)
    plt.close(f)


if __name__ == '__main__':
    storage()
    context()
