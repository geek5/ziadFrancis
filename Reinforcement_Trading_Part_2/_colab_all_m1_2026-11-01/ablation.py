"""Ablation : un walk-forward glissant par famille de features, pour voir lesquelles apportent quelque chose.

Runs (même budget, même graine, mêmes folds) :
  base      : les 25 features d'origine
  phl       : base + Protected Highs & Lows (6)
  context   : base + features de contexte (12, context_features.py)
  <groupe>  : base + une seule famille Pine (fvg, ob, session, structure, turtle, rsi, vwap, price_action)
  all       : base + Protected H/L + toutes les familles Pine + contexte (77)

Chaque run tourne dans un processus séparé (config propre).  Résultat : ablation/ablation_summary.csv
(moyennes sur les fenêtres de TEST hors échantillon) ; détail par fold dans ablation/<run>/.

    python ablation.py <dossier XAUUSD/1m> [pas_par_fold=150000] [debut=2014-01-01]
    python ablation.py <dossier> 150000 2014-01-01 base fvg     # seulement certains runs
    python ablation.py <dossier> 150000 2012-01-01 base@M5 all@M15   # autre timeframe de décision

Attention : une seule graine par run.  Sur 3 fenêtres de test, l'écart entre deux graines d'un même run peut être
aussi grand que l'écart entre deux runs ; un groupe n'« apporte quelque chose » que s'il bat la base nettement
et sur la plupart des folds.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd

GROUPS = ["fvg", "ob", "session", "structure", "turtle", "rsi", "vwap", "price_action"]
# nom : (Protected H/L, Pine, groupes Pine, contexte)
RUNS = {"base": (False, False, None, False), "phl": (True, False, None, False),
        **{g: (False, True, (g,), False) for g in GROUPS}, "context": (False, False, None, True),
        "all": (True, True, None, True)}
OUT = Path("ablation")
# Checkpoints notés par fold, par timeframe (défaut de train_ppo : 20, soit un tous les 25 000 pas à 150 000 pas).
# En M1 chaque notation rejoue environ 350 000 barres (train + val).
TARGET_EVALS = {"M1": 4}


def run_one(name, data_dir, steps, start):
    # « run@TF » : même jeu de features sur un autre timeframe de décision (M1, M5, M15, H1…).
    feat_set, _, tf = name.partition("@")
    phl, pine, groups, ctx = RUNS[feat_set]
    from config import CFG
    if tf:
        CFG.decision_timeframe = tf
        CFG.post_training_chart = False
    CFG.dukascopy_dir = Path(data_dir)
    CFG.start_date = start
    CFG.sliding_step_months = 12
    CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups = phl, pine, groups
    CFG.use_context_features = ctx
    import train_ppo
    train_ppo.train_sliding_walk_forward(total_timesteps=steps, out_dir=str(OUT / name), n_envs=4,
                                         target_evals_per_fold=TARGET_EVALS.get(tf, 20))


def summarize():
    rows = []
    names = sorted(p.parent.name for p in OUT.glob("*/sliding_walk_forward_summary.csv"))
    for name in names:
        f = OUT / name / "sliding_walk_forward_summary.csv"
        s = pd.read_csv(f)
        if s.empty:
            continue
        rows.append(dict(run=name, folds=len(s), test_return_mean=s.test_return_pct.mean(),
                         test_return_sum=s.test_return_pct.sum(), folds_positive=int((s.test_return_pct > 0).sum()),
                         test_pf_mean=s.test_profit_factor.mean(), test_sharpe_mean=s.test_sharpe.mean(),
                         test_avg_r=s.test_avg_r.mean(), test_trades=s.test_n_trades.sum(),
                         val_return_mean=s.val_return_pct.mean()))
    df = pd.DataFrame(rows)
    if len(df) and "base" in set(df.run):
        df["vs_base_return"] = df.test_return_mean - float(df.loc[df.run == "base", "test_return_mean"].iloc[0])
    df.to_csv(OUT / "ablation_summary.csv", index=False)
    return df


if __name__ == "__main__":
    if sys.argv[1] == "--one":
        run_one(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5])
        sys.exit(0)
    data_dir = sys.argv[1]
    steps = int(sys.argv[2]) if len(sys.argv) > 2 else 150_000
    start = sys.argv[3] if len(sys.argv) > 3 else "2014-01-01"
    names = sys.argv[4:] or list(RUNS)
    OUT.mkdir(exist_ok=True)
    for name in names:
        if (OUT / name / "sliding_walk_forward_summary.csv").exists():
            print(f"== {name} : déjà fait", flush=True)
            continue
        print(f"== {name}", flush=True)
        with open(OUT / f"{name}.log", "w") as log:
            subprocess.run([sys.executable, __file__, "--one", name, data_dir, str(steps), start],
                           stdout=log, stderr=subprocess.STDOUT, check=False)
        print(summarize().round(2).to_string(index=False), flush=True)
