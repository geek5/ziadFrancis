# Lecture seule : rejoue les modèles sauvegardés et décompose la récompense.  N'entraîne rien, n'écrit rien dans le projet.
import os, re, sys
from pathlib import Path
if __name__ == "__main__":
    code, R = sys.argv[1:3]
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
    print("cols", len(cols), "folds", len(folds), "couts bps", CFG.spread_bps, CFG.slippage_bps, "comm", CFG.commission_per_trade, "hold", CFG.holding_penalty, "mtm", CFG.reward_mtm_weight)

    def rollout(d, policy, rng_seed, n_ep=1, ep_steps=None, rand_start=False):
        ms = train_ppo._slice_m1_for_decision_window(m1, d)
        mon = train_ppo.build_env(d, ms, cols, randomize_start=rand_start, episode_steps=ep_steps)
        env = mon.env
        T = []; tot = dict(reward=0., realized=0., mtm=0., hold=0., steps=0)
        for ep in range(n_ep):
            obs, _ = env.reset(seed=rng_seed + ep)
            done = False
            while not done:
                a = policy(obs)
                eq0, pos0 = env.equity, None
                obs, r, term, trunc, _ = env.step(a)
                real = (env.equity - eq0) / max(eq0 * env.risk_fraction, 1e-12)
                hold = env.holding_penalty if env.position.direction != 0 else 0.0
                tot["reward"] += r; tot["realized"] += real; tot["hold"] += hold; tot["mtm"] += r - real + hold; tot["steps"] += 1
                done = term or trunc
            T.append(env.trade_log())
        tr = pd.concat(T, ignore_index=True) if T else pd.DataFrame()
        if len(tr):
            sp = CFG.spread_bps / 1e4; sl = CFG.slippage_bps / 1e4
            risk = (tr.units * (tr.entry_price - tr.sl).abs()).replace(0, np.nan)
            tr["cost_r"] = (tr.units * tr.entry_price * (sp + 2 * sl) + CFG.commission_per_trade) / risk
            tr["net_r"] = tr.r_mult; tr["gross_r"] = tr.r_mult + tr.cost_r
        return tot, tr, env

    def show(name, tot, tr, n_ep=1):
        k = 2048 / max(tot["steps"], 1)
        s = f"{name:28s} rew/2048={tot['reward']*k:8.1f} realise={tot['realized']*k:8.1f} mtm={tot['mtm']*k:6.2f} hold={-tot['hold']*k:6.3f} trades/2048={len(tr)*k:7.1f}"
        if len(tr):
            s += f" brut/trade={tr.gross_r.mean():+.3f} cout/trade={tr.cost_r.mean():.3f} net/trade={tr.net_r.mean():+.3f} brutTot/2048={tr.gross_r.sum()*k:7.1f} coutTot/2048={tr.cost_r.sum()*k:7.1f} gagnants={100*(tr.net_r>0).mean():.0f}%"
        print(s, flush=True)

    for k, (tr_, va, te) in enumerate(folds, start=1):
        fd = Path(R) / "base" / "sliding" / f"fold_{k}" / "best_model"
        model = PPO.load(fd / "best_model.zip", device="cpu")
        dummy = DummyVecEnv([lambda: train_ppo.build_env(va, train_ppo._slice_m1_for_decision_window(m1, va), cols)])
        vn = VecNormalize.load(str(fd / "best_model_vecnorm.pkl"), dummy); vn.training = False
        rs = np.random.default_rng(k)
        unif = lambda o: np.array([rs.integers(3), rs.integers(3), rs.integers(4)])
        sto = lambda o: model.predict(vn.normalize_obs(o), deterministic=False)[0]
        det = lambda o: model.predict(vn.normalize_obs(o), deterministic=True)[0]
        print(f"\n=== FOLD {k} test {te.index.min().date()} -> {te.index.max().date()} val {va.index.min().date()} -> {va.index.max().date()}")
        show("hasard uniforme, train", *rollout(tr_, unif, 10, 5, 2048, True)[:2])
        show("modele+hasard, train", *rollout(tr_, sto, 20, 5, 2048, True)[:2])
        show("modele sans hasard, train", *rollout(tr_.iloc[-len(va):], det, 30)[:2])
        for nm, d in (("val", va), ("test", te)):
            tot, t, env = rollout(d, det, 40)
            show(f"modele sans hasard, {nm}", tot, t)
            ret = 100 * (env.equity / env.initial_equity - 1)
            c = d["Close"]; a = d["atr"]
            print(f"   rendement {ret:+.2f}% marche: buy&hold {100*(c.iloc[-1]/c.iloc[0]-1):+.1f}% ATR/prix {100*(a/c).mean():.3f}% max_baisse_prix {100*(c/c.cummax()-1).min():.1f}%")
            if len(t):
                g = t.groupby("direction").agg(n=("net_r","size"), r=("net_r","mean"), brut=("gross_r","mean"))
                print("   par direction", g.round(3).to_dict("index"))
                print("   sorties", t.groupby("exit_reason").net_r.agg(["size","mean"]).round(2).to_dict("index"))
                print("   stop moyen", t.sl_atr_mult.mean().round(2), "objectif moyen", t.tp_r_bracket.mean().round(2), "barres en trade", t.bars_in_trade.mean().round(1))

    print("\n=== POLITIQUE : par quart d'entrainement, journal base.log")
    s = open(Path(R) / "base.log", errors="replace").read()
    for k, fb in enumerate(re.split(r"Fold \d/3", s)[1:], start=1):
        cur = {}; rows = []
        for line in fb.splitlines():
            m = re.match(r"\|\s+(\w+)\s+\|\s+([-\de.+]+)\s+\|", line)
            if m: cur[m.group(1)] = float(m.group(2))
            if line.startswith("---") and "total_timesteps" in cur: rows.append(cur); cur = {}
        df = pd.DataFrame(rows).dropna(subset=["approx_kl"])
        df["q"] = pd.qcut(df.total_timesteps, 4, labels=False)
        print("fold", k); print(df.groupby("q")[["learning_rate","approx_kl","clip_fraction","entropy_loss","policy_gradient_loss","value_loss","explained_variance","loss"]].mean().round(6).to_string())
        print(" dernieres", df[["total_timesteps","learning_rate","approx_kl","clip_fraction"]].tail(3).values.tolist())
