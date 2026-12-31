import os, subprocess
os.makedirs("/content/p2/ablation", exist_ok=True)
cmd = ("/content/v/bin/python run_variant.py lr3e4 0.0003 constant 0.03 > ablation/lr3e4.log 2>&1; "
       "/content/v/bin/python run_variant.py ent005 0.00006 linear 0.005 > ablation/ent005.log 2>&1")
p = subprocess.Popen(["bash", "-c", cmd], cwd="/content/p2", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env=dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1"))
print("PID", p.pid)
