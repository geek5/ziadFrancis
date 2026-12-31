# Lecture seule : rejoue les checkpoints encore sauvegardés (meilleur et final de chaque fold) et applique la règle du rendement réalisé.
import os, sys
from pathlib import Path
if __name__ == "__main__":
    code, racine = sys.argv[1:3]
    sys.path.insert(0, code); os.chdir(code)
    import numpy as np, pandas as pd, ablation
    from config import CFG
    CFG.dukascopy_dir = Path("/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m")
    CFG.start_date = "2014-01-01"; CFG.sliding_step_months = 12
    CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups, CFG.use_context_features = ablation.RUNS["base"]
    import train_ppo
    from data_loader import make_sliding_folds
    from stable_baselines3 import PPO
    from stable_baselines3.common.vec_env import DummyVecEnv, VecNormalize
    m1, feat, cols = train_ppo._load_decision_features()
    feat = train_ppo._compact_features(feat, cols)
    dev = feat.iloc[:int(len(feat) * (CFG.train_frac + CFG.val_frac))]
    folds = make_sliding_folds(dev, train_years=CFG.sliding_train_years, val_months=CFG.sliding_val_months, test_months=CFG.sliding_test_months, step_months=CFG.sliding_step_months, embargo_bars=CFG.split_embargo_bars)
    DD = 0.8
    def jouer(model, vn, d):
        env = train_ppo.build_env(d, train_ppo._slice_m1_for_decision_window(m1, d), cols).env
        o, _ = env.reset(); fini = False; eq = [env.equity]
        while not fini:
            a = model.predict(vn.normalize_obs(o), deterministic=True)[0]
            o, _, t, tr, _ = env.step(a); eq.append(env.equity); fini = t or tr
        e = pd.Series(eq); dd = float(((e - e.cummax()) / e.cummax()).min() * -100)
        return (env.equity / env.initial_equity - 1) * 100, dd, len(env.trades)
    S = {"42": "ablation_colab_h1_ent0005/ent005", "101": "ablation_colab_h1_ent0005_seeds/101", "202": "ablation_colab_h1_ent0005_seeds/202", "303": "ablation_colab_h1_ent0005_seeds/303"}
    res = []
    for g, rel in S.items():
        base = Path(racine) / rel
        resume = pd.read_csv(base / "sliding_walk_forward_summary.csv")
        for k, (tr, va, te) in enumerate(folds, start=1):
            fd = base / "sliding" / f"fold_{k}"
            cand = {}
            if (fd / "best_model" / "best_model.zip").exists():
                cand["meilleur"] = (fd / "best_model" / "best_model.zip", fd / "best_model" / "best_model_vecnorm.pkl")
            z = sorted(fd.glob("ppo_*.zip"))
            cand["final"] = (z[0], sorted(fd.glob("ppo_*_vecnorm.pkl"))[0])
            lig = {}
            for nom, (zp, vp) in cand.items():
                model = PPO.load(zp, device="cpu")
                vn = VecNormalize.load(str(vp), DummyVecEnv([lambda: train_ppo.build_env(va, train_ppo._slice_m1_for_decision_window(m1, va), cols)])); vn.training = False
                rt, dt, nt = jouer(model, vn, tr.iloc[-len(va):]); rv, dv, nv = jouer(model, vn, va); re, de, ne = jouer(model, vn, te)
                mt, mv = rt / 0.5, rv / 0.5
                lig[nom] = dict(graine=g, fold=k, ckpt=nom, ret_train=round(rt, 2), ret_val=round(rv, 2), ret_test=round(re, 2), trades_test=ne, score=round(min(mt - DD * dt, mv - DD * dv), 2), eligible=bool(mt > 0 and mv > 0 and nt >= 5 and nv >= 5))
            el = [v for v in lig.values() if v["eligible"]]
            choix = max(el, key=lambda v: v["score"])["ckpt"] if el else "final"
            ancien = "meilleur" if "meilleur" in lig else "final"
            for v in lig.values():
                v["ancien"] = v["ckpt"] == ancien; v["nouveau"] = v["ckpt"] == choix; v["resume_test"] = round(float(resume.test_return_pct.iloc[k - 1]), 2); res.append(v)
            print(g, k, "ancien", ancien, lig[ancien]["ret_test"], "(resume", round(float(resume.test_return_pct.iloc[k - 1]), 2), ") nouveau", choix, lig[choix]["ret_test"], {n: (v["ret_val"], v["ret_train"], v["score"], v["eligible"]) for n, v in lig.items()}, flush=True)
    r = pd.DataFrame(res)
    a, n = r[r.ancien], r[r.nouveau]
    print("\nMoyenne test : ancien", round(a.ret_test.mean(), 2), "nouveau", round(n.ret_test.mean(), 2), "| folds positifs", int((a.ret_test > 0).sum()), int((n.ret_test > 0).sum()), "| folds ou le choix change", int((n.ckpt.values != a.ckpt.values).sum()), "| ecart max replay/resume", float((a.ret_test - a.resume_test).abs().max()))
    print(n.groupby("graine").ret_test.mean().round(2).to_dict(), a.groupby("graine").ret_test.mean().round(2).to_dict())
