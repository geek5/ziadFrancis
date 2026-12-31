"""Test B (ent_coef 0,005, taux d'origine) sur base H1 avec une autre graine, sans modifier le code du projet.
    python run_seed.py <graine>"""
import sys
from pathlib import Path

if __name__ == "__main__":
    seed = int(sys.argv[1])
    import ablation
    from config import CFG
    CFG.dukascopy_dir = Path("/content/data/1m")
    CFG.start_date = "2014-01-01"
    CFG.sliding_step_months = 12
    CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups, CFG.use_context_features = ablation.RUNS["base"]
    CFG.ppo_ent_coef = 0.005
    assert CFG.checkpoint_metric == "realized_return"
    print(f"GRAINE {seed} ent_coef {CFG.ppo_ent_coef} lr {CFG.ppo_learning_rate} {CFG.ppo_lr_schedule} metrique {CFG.checkpoint_metric}", flush=True)
    import train_ppo
    train_ppo.train_sliding_walk_forward(total_timesteps=1_000_000, seed=seed, out_dir=f"ablation/{seed}", n_envs=4)
