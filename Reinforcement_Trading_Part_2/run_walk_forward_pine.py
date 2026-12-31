"""Walk-forward glissant complet sur XAUUSD M1 Dukascopy, features d'origine + Protected H/L + Pine."""
import sys
from pathlib import Path
from config import CFG
CFG.dukascopy_dir = Path(sys.argv[1])
CFG.sliding_step_months = int(sys.argv[3]) if len(sys.argv) > 3 else 12
import train_ppo
if __name__ == "__main__":
    train_ppo.train_sliding_walk_forward(total_timesteps=int(sys.argv[2]), out_dir="models_pine", n_envs=4)
