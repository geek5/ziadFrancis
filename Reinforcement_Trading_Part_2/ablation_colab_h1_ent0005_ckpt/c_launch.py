import os, subprocess
os.makedirs("/content/p2/ablation", exist_ok=True)
cmd = "; ".join(f"/content/v/bin/python run_seed.py {s} > ablation/{s}.log 2>&1" for s in (42, 101, 202, 303))
p = subprocess.Popen(["bash", "-c", cmd], cwd="/content/p2", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env=dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1"))
print("PID", p.pid)
