import subprocess, os
env = dict(os.environ, MPLBACKEND="Agg")
cmd = r'''
mkdir -p /content/p2 /content/data && tar xzf /content/p2_code.tgz -C /content/p2 && tar xzf /content/_xau_1m.tgz -C /content/data 2>/dev/null
ls /content/data/1m/*.csv | wc -l
uv python install 3.11 2>&1 | tail -1 | cut -c1-60
uv venv --python 3.11 /content/v 2>&1 | tail -1
uv pip install --python /content/v/bin/python --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match "torch==2.2.2+cpu" "numpy==1.26.4" "pandas==2.3.3" "gymnasium==1.0.0" "stable-baselines3==2.4.1" "plotly>=5.18" "nbformat>=5.9" "tqdm>=4.66" "scikit-learn>=1.3" 2>&1 | tail -1
/content/v/bin/python -c "import sys,torch,numpy,pandas,gymnasium,stable_baselines3 as s;print(sys.version.split()[0],'torch',torch.__version__,'numpy',numpy.__version__,'pandas',pandas.__version__,'gym',gymnasium.__version__,'sb3',s.__version__)"
nproc; free -g | sed -n 2p
cd /content/p2; md5sum *.py
'''
r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env); print(r.stdout[-3000:]); print("ERR", r.returncode, r.stderr[-300:])
code = r"""
import sys
from pathlib import Path
sys.path.insert(0, ".")
import ablation
from config import CFG
from data_loader import load_m1, resample_ohlcv
from features import prepare_feature_frame
CFG.dukascopy_dir = Path("/content/data/1m"); CFG.start_date, CFG.end_date = "2023-01-01", "2023-03-31"; CFG.decision_timeframe = "M1"
dec = resample_ohlcv(load_m1(CFG), CFG.pandas_tf)
for name, exp in dict(base=25, all=77).items():
    CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups, CFG.use_context_features = ablation.RUNS[name]
    feat, cols = prepare_feature_frame(dec, warmup_bars=CFG.warmup_bars, atr_period=CFG.atr_period, rsi_period=CFG.rsi_period)
    print(name, "attendu", exp, "obtenu", len(cols), "OK" if len(cols) == exp else "ECHEC")
"""
r = subprocess.run(["/content/v/bin/python", "-c", code], capture_output=True, text=True, env=env, cwd="/content/p2"); print(r.stdout[-500:]); print("ERR", r.returncode, r.stderr[-300:])
