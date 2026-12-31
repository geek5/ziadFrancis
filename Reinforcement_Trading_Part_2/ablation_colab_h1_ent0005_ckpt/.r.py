import pandas as pd,os,subprocess
os.chdir('/content/p2/ablation')
for g in ['42','101','202','303']:
    p=f'{g}/sliding_walk_forward_summary.csv'
    if not os.path.exists(p): continue
    s=pd.read_csv(p)
    print(g,'moy',round(s.test_return_pct.mean(),2),'PF',round(s.test_profit_factor.mean(),2),'R',round(s.test_avg_r.mean(),3),'val',round(s.val_return_pct.mean(),2),'tr',int(s.test_n_trades.sum()),'sh',round(s.test_sharpe.mean(),2))
    for k,x in enumerate(s.itertuples(),1):
        c=pd.read_csv(f'{g}/sliding/fold_{k}/eval_logs/consistency_evals.csv'); e=c[c.eligible]
        ch=f"pas {int(e.loc[e.score.idxmax()].timesteps)} ({len(e)}/20 eligibles)" if len(e) else 'REPLI modele final (0/20)'
        print(f' f{k} test {x.test_return_pct:+.2f} PF {x.test_profit_factor:.2f} tr {int(x.test_n_trades)} val {x.val_return_pct:+.2f} {ch} best_dir={os.path.exists(f"{g}/sliding/fold_{k}/best_model/best_model.zip")}')
print(subprocess.run("for s in 42 101 202 303; do [ -f $s.log ] && { echo $s; grep -a entropy_loss $s.log | tail -1 | tr -d '| '; }; done",shell=True,capture_output=True,text=True).stdout)
