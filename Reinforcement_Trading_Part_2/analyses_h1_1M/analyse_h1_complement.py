# Lecture seule : politique à plat, split des coûts, checkpoints retenus, taille des logits.  N'entraîne rien.
import os, sys
from pathlib import Path
if __name__ == "__main__":
    code, R = sys.argv[1:3]
    sys.path.insert(0, code); os.chdir(code)
    import numpy as np, pandas as pd, torch, ablation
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
    sp, sl = CFG.spread_bps, 2 * CFG.slippage_bps
    print("part des couts proportionnels : spread", round(100*sp/(sp+sl),1), "% slippage", round(100*sl/(sp+sl),1), "%  commission en R a 50 $ de risque", CFG.commission_per_trade/50)
    for k, (tr, va, te) in enumerate(folds, start=1):
        print(f"\nFOLD {k} train {tr.index.min().date()}->{tr.index.max().date()} val {va.index.min().date()}->{va.index.max().date()} test {te.index.min().date()}->{te.index.max().date()}")
        for nm, d in (("train", tr), ("val", va), ("test", te)):
            c = d["Close"]; print(f"  {nm}: buy&hold {100*(c.iloc[-1]/c.iloc[0]-1):+.1f}% ATR/prix {100*(d['atr']/c).mean():.3f}%")
        ms = train_ppo._slice_m1_for_decision_window(m1, va)
        env = train_ppo.build_env(va, ms, cols).env
        env.reset(); tot = 0.; done = False
        while not done:
            _, r, a, b, _ = env.step(np.array([0, 0, 0])); tot += r; done = a or b
        print("  politique toujours a plat, val : recompense", tot, "trades", len(env.trades), "equity", env.equity)
        e = pd.read_csv(Path(R) / "base" / "sliding" / f"fold_{k}" / "eval_logs" / "consistency_evals.csv")
        el = e[e.eligible]
        b = el.loc[el.score.idxmax()] if len(el) else None
        print("  checkpoints", len(e), "eligibles", len(el), "retenu au pas", None if b is None else int(b.timesteps), None if b is None else (round(b.train_eval_r,1), round(b.val_r,1), round(b.score,1)), "etapes eligibles", el.timesteps.tolist())
        print("  val_r par etape, debut/milieu/fin", e.val_r.iloc[[0, len(e)//2, -1]].round(1).tolist(), "train", e.train_eval_r.iloc[[0, len(e)//2, -1]].round(1).tolist())
        fd = Path(R) / "base" / "sliding" / f"fold_{k}"
        finals = sorted(fd.glob("ppo_*seed42.zip"))
        for nom, zp, vz in (("retenu", fd/"best_model"/"best_model.zip", fd/"best_model"/"best_model_vecnorm.pkl"), ("final", finals[0], sorted(fd.glob("ppo_*_vecnorm.pkl"))[0])):
            model = PPO.load(zp, device="cpu")
            vn = VecNormalize.load(str(vz), DummyVecEnv([lambda: train_ppo.build_env(va, ms, cols)])); vn.training = False
            d = va.iloc[::5]; X = np.zeros((len(d), len(cols)+6), dtype=np.float32); X[:, :len(cols)] = np.nan_to_num(d[cols].to_numpy(np.float32))
            with torch.no_grad():
                dist = model.policy.get_distribution(torch.as_tensor(vn.normalize_obs(X)))
                parts = dist.distribution
                ent = dist.entropy().numpy()
                probs = [c.probs.numpy() for c in parts]
                logits = [c.logits.numpy() for c in parts]
            print(f"  {nom}: entropie moy {ent.mean():.3f} (max 3.584); proba moy direction a plat/long/court {np.round(probs[0].mean(0),3).tolist()} stop {np.round(probs[1].mean(0),3).tolist()} objectif {np.round(probs[2].mean(0),3).tolist()}; proba max moy direction {probs[0].max(1).mean():.3f}; ecart-type logits entre options {np.mean([l.std(1).mean() for l in logits]):.3f}; part a plat sans hasard {100*(probs[0].argmax(1)==0).mean():.0f}%")
        if k == 1:
            print("  reglages: lr", model.learning_rate if not callable(model.learning_rate) else "lineaire", "lr debut", CFG.ppo_learning_rate, "clip", CFG.ppo_clip_range, "target_kl", model.target_kl, "n_steps", model.n_steps, "n_envs", model.n_envs, "batch", model.batch_size, "epochs", model.n_epochs, "ent", model.ent_coef, "vf", model.vf_coef, "normalize_advantage", model.normalize_advantage, "gamma", model.gamma, "gae", model.gae_lambda, "ortho_init", model.policy.ortho_init, "net", CFG.ppo_net_arch)
            print("  norm_obs", vn.norm_obs, "clip_obs", vn.clip_obs, "ret_var moyenne", float(np.sqrt(vn.ret_rms.var)) if hasattr(vn,'ret_rms') else None)
