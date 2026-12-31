import os, subprocess
os.makedirs("/content/p2/ablation", exist_ok=True)
log = open("/content/p2/ablation/run_colab.log", "a")
p = subprocess.Popen(["/content/v/bin/python", "ablation.py", "/content/data/1m", "1000000", "2014-01-01", "base"],
                     cwd="/content/p2", stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                     env=dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1"))
print("PID", p.pid)
