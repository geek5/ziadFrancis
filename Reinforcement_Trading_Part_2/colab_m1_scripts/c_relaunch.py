import os, subprocess, hashlib
print(subprocess.run("cd /content && cat part_* > feat_all_M1.pkl.gz && gunzip -f feat_all_M1.pkl.gz && rm -f part_* && ls -la feat_all_M1.pkl", shell=True, capture_output=True, text=True))
def md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
a, b = md5("/content/feat_all_M1.pkl"), md5("/content/p2/train_ppo.py")
print(a, b)
if a == "e1e47f168c719090c333da80644c5f6f" and b == "a7f282afe0ea93bc2e4b0a7e6b65e7e3":
    log = open("/content/p2/ablation/run_colab.log", "a")
    p = subprocess.Popen(["/content/v/bin/python", "ablation.py", "/content/data/1m", "500000", "2012-01-01", "all@M1"],
                         cwd="/content/p2", stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                         env=dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1", P2_FEATURE_CACHE="/content/feat_all_M1.pkl"))
    print("PID", p.pid)
else:
    print("MD5 DIFFERENT, rien lance")
