import re,glob,subprocess
print(subprocess.run("date -u +%H:%M; free -m | sed -n 2p",shell=True,capture_output=True,text=True).stdout)
for n in ['lr3e4','ent005']:
    try: s=open(f'/content/p2/ablation/{n}.log',errors='replace').read()
    except: continue
    print(n,[l.strip()[:90] for l in s.splitlines() if l.startswith('PPO reg')][:1],'Traceback',s.count('Traceback'))
    for i,fb in enumerate(re.split(r'Fold \d/3',s)[1:],1):
        cur={};rows=[]
        for line in fb.splitlines():
            m=re.match(r'\|\s+(\w+)\s+\|\s+([-\de.+]+)\s+\|',line)
            if m: cur[m.group(1)]=m.group(2)
            if line.startswith('---') and 'total_timesteps' in cur: rows.append(cur);cur={}
        if len(rows)<2: continue
        print(' fold',i,'n',len(rows))
        for r in rows[1::max(1,len(rows)//6)]+rows[-1:]:
            print('  ',r.get('total_timesteps'),'rew',r.get('ep_rew_mean'),'ent',r.get('entropy_loss'),'kl',r.get('approx_kl'),'clip',r.get('clip_fraction'),'ev',r.get('explained_variance'),'lr',r.get('learning_rate'),'fps',r.get('fps'))
        k=[float(r['approx_kl']) for r in rows if 'approx_kl' in r]; print('   klmax',round(max(k),4),'kl>0.05:',sum(x>0.05 for x in k),'BEST',fb.count('BEST'),[l[:84] for l in fb.splitlines() if l.startswith('[')][-1:], [l.strip()[:80] for l in fb.splitlines() if 'TEST:' in l])
