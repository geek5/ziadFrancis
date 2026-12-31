# Calcule une fois les features all@M1 et les écrit au format compact (float32) pour Colab.
import sys, os, time, resource
from pathlib import Path
if __name__ == "__main__":
    code, out = sys.argv[1:3]
    sys.path.insert(0, code); os.chdir(code)
    import ablation
    from config import CFG
    CFG.decision_timeframe = "M1"
    CFG.dukascopy_dir = Path("/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m")
    CFG.start_date = "2012-01-01"; CFG.sliding_step_months = 12
    CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups, CFG.use_context_features = ablation.RUNS["all"]
    import train_ppo, pickle
    t = time.time()
    m1, feat, cols = train_ppo._load_decision_features()
    feat = train_ppo._compact_features(feat, cols)
    assert len(cols) == 77
    with open(out, "wb") as f:
        pickle.dump((feat, list(cols)), f, protocol=5)
    print("OK", feat.shape, f"{time.time()-t:.0f}s", "pic RSS Go", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/2**30, 1), flush=True)
