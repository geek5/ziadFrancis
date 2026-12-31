#!/usr/bin/env bash
# Crée les deux envs conda du projet (un par partie, dépendances incompatibles)
# puis lance un test d'exécution rapide de chaque partie.
#
#   bash setup_envs.sh          # création / mise à jour des envs + tests
#   bash setup_envs.sh --no-test
#   bash setup_envs.sh --recreate   # supprime puis recrée les envs (après un échec d'installation)
#
# Part 1 → env rl_part1 (Python 3.12, ancien gym + pandas_ta via le fork pandas-ta-openbb)
# Part 2 → env rl_part2 (Python 3.11, gymnasium + stable-baselines3)
# Versions figées pour fonctionner aussi sur Mac Intel : torch 2.2.2 (dernière roue macOS x86_64),
# numpy<2, stable-baselines3 2.4.1 (voir les commentaires des environment.yml).
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
P1="$ROOT/ReinforcementTrading_Part_1"
P2="$ROOT/Reinforcement_Trading_Part_2"

RUN_TESTS=1; RECREATE=0
for arg in "$@"; do
  case "$arg" in
    --no-test)  RUN_TESTS=0 ;;
    --recreate) RECREATE=1 ;;
    *) echo "Option inconnue : $arg (options : --no-test, --recreate)"; exit 1 ;;
  esac
done

if command -v mamba >/dev/null 2>&1; then CONDA=mamba
elif command -v conda >/dev/null 2>&1; then CONDA=conda
else echo "conda/mamba introuvable : installer Miniforge (https://github.com/conda-forge/miniforge)"; exit 1; fi

make_env() {  # $1 = nom, $2 = environment.yml
  if [[ $RECREATE == 1 ]] && conda env list | awk '{print $1}' | grep -qx "$1"; then
    echo "== Suppression de $1"; conda env remove -n "$1" -y
  fi
  if conda env list | awk '{print $1}' | grep -qx "$1"; then
    echo "== Mise à jour de $1"; $CONDA env update -n "$1" -f "$2" --prune
  else
    echo "== Création de $1"; $CONDA env create -f "$2"
  fi
  conda run -n "$1" python -m ipykernel install --user --name "$1" --display-name "Python ($1)"
}

make_env rl_part1 "$P1/environment.yml"
make_env rl_part2 "$P2/environment.yml"

[[ $RUN_TESTS == 0 ]] && exit 0
export MPLBACKEND=Agg   # pas de fenêtre plt.show() bloquante pendant les tests

echo; echo "===== Test Part 1 ====="
cd "$P1"
time conda run --no-capture-output -n rl_part1 python train_agent.py | grep -v '^|' | tail -n 3
time conda run --no-capture-output -n rl_part1 python test_agent.py | tail -n 3
unset MPLBACKEND        # le notebook doit garder le backend inline pour produire les images
time conda run --no-capture-output -n rl_part1 jupyter nbconvert --to notebook --execute visual_checks.ipynb \
  --output visual_checks.ipynb --ExecutePreprocessor.kernel_name=rl_part1
export MPLBACKEND=Agg

echo; echo "===== Test Part 2 (1 an de données, sans walk-forward) ====="
cd "$P2"
time conda run --no-capture-output -n rl_part2 python -c "
from config import CFG; CFG.max_days_for_demo = 365
import run_pipeline; run_pipeline.main()" | tail -n 5
time conda run --no-capture-output -n rl_part2 python -c "
from config import CFG; CFG.max_days_for_demo = 365
import train_ppo
if __name__ == '__main__':
    train_ppo.train(total_timesteps=20_000, eval_freq=10_000, out_dir='models_smoke', n_envs=1)" | grep -v '^|' | tail -n 8

echo; echo "OK. Activer : conda activate rl_part1  /  conda activate rl_part2"
