"""Un test de réglage PPO sur base H1, sans modifier le code du projet.
    python run_variant.py <nom> <learning_rate> <linear|constant> <ent_coef>
Mêmes données, folds, graine et budget que base à 1 million de pas."""
import sys
from pathlib import Path

if __name__ == "__main__":
    name, lr, schedule, ent = sys.argv[1], float(sys.argv[2]), sys.argv[3], float(sys.argv[4])
    import ablation
    from config import CFG
    CFG.dukascopy_dir = Path("/content/data/1m")
    CFG.start_date = "2014-01-01"
    CFG.sliding_step_months = 12
    CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups, CFG.use_context_features = ablation.RUNS["base"]
    CFG.ppo_learning_rate, CFG.ppo_lr_schedule, CFG.ppo_ent_coef = lr, schedule, ent
    import train_ppo
    train_ppo.train_sliding_walk_forward(total_timesteps=1_000_000, out_dir=f"ablation/{name}", n_envs=4)
