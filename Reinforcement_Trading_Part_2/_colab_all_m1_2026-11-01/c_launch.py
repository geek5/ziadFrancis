import os, subprocess
os.makedirs("/content/p2/ablation", exist_ok=True)
log = open("/content/p2/ablation/run_colab.log", "a")
p = subprocess.Popen(["/content/v/bin/python", "ablation.py", "/content/data/1m", "500000", "2012-01-01", "base@M1", "all@M1"],
                     cwd="/content/p2", stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                     env=dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1"))
print("PID", p.pid)
