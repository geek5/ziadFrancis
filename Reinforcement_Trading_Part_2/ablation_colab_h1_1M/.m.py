import re
s=open('/content/p2/ablation/base.log',errors='replace').read()
for fb in re.split(r'Fold \d/3',s)[1:]:
    cur={};rows=[]
    for line in fb.splitlines():
        m=re.match(r'\|\s+(\w+)\s+\|\s+([-\de.+]+)\s+\|',line)
        if m: cur[m.group(1)]=m.group(2)
        if line.startswith('---') and 'total_timesteps' in cur: rows.append(cur);cur={}
    for r in [rows[len(rows)//2],rows[3*len(rows)//4],rows[-1]]:
        print(r.get('total_timesteps'),'rew',r.get('ep_rew_mean'),'ent',r.get('entropy_loss'),'kl',r.get('approx_kl'),'clip',r.get('clip_fraction'),'ev',r.get('explained_variance'))
    print('kl max',max(float(r.get('approx_kl',0)) for r in rows),'BEST',fb.count('BEST'),[l[:80] for l in fb.splitlines() if l.startswith('[')][-2:])
