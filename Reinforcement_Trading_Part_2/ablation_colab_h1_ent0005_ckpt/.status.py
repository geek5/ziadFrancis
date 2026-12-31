import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; ps -eo args | grep -c '^/content/v/bin/python run_seed'; grep -a -c 'fold [0-9] TEST' *.log; free -g | sed -n 2p; tar czf /content/res.tgz --exclude='*.html' . ; ls -la /content/res.tgz"""],capture_output=True,text=True,errors="replace").stdout)
