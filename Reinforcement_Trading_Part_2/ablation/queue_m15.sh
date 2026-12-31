#!/bin/bash
# Fin de la file H1 (PID 47541) -> installe le correctif de vitesse (avec sauvegarde) -> M15 depuis 2012.
cd /Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2 || exit 1
while kill -0 47541 2>/dev/null; do /bin/sleep 30; done
mkdir -p _backup_before_perf_2026-10-31
for f in env_bracket.py config.py train_ppo.py ablation.py; do
  cp -p "$f" _backup_before_perf_2026-10-31/ || exit 2
  cp "_perf_patch_2026-10-31/$f" "$f" || exit 3
  [ "$(md5 -q "$f")" = "$(md5 -q "_perf_patch_2026-10-31/$f")" ] || exit 4
done
echo "correctif de vitesse installé $(date)" >> ablation/run_mac.log
export PYTHONUNBUFFERED=1
exec ~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 150000 2012-01-01 base@M15 context@M15 session@M15 all@M15 >> ablation/run_mac.log 2>&1
