#!/bin/bash
# Reprise automatique : attend que la batterie autorise le calcul, puis fvg H1 -> correctif -> M15 -> M1 (si 15 Go libres).
# Les runs déjà terminés sont sautés par ablation.py.
cd /Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2 || exit 1
PY=/Users/abdallah/miniconda3/envs/rl_part2/bin/python
DATA="/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m"
export PYTHONUNBUFFERED=1
ablation/battery_guard.sh & GUARD=$!
trap 'kill $GUARD 2>/dev/null' EXIT
/bin/sleep 3
wait_ok() { while [ -f ablation/battery_guard.state ]; do /bin/sleep 30; done; }
wait_ok
"$PY" ablation.py "$DATA" 150000 2014-01-01 fvg >> ablation/run_mac.log 2>&1
wait_ok
mkdir -p _backup_before_perf_2026-10-31
for f in env_bracket.py config.py train_ppo.py ablation.py; do
  if [ "$(md5 -q "$f")" != "$(md5 -q "_perf_patch_2026-10-31/$f")" ]; then
    cp -p "$f" _backup_before_perf_2026-10-31/ || exit 2
    cp "_perf_patch_2026-10-31/$f" "$f" || exit 3
  fi
done
echo "correctif de vitesse installé $(date)" >> ablation/run_mac.log
"$PY" ablation.py "$DATA" 150000 2012-01-01 base@M15 context@M15 session@M15 all@M15 >> ablation/run_mac.log 2>&1
until [ "$(df -g /System/Volumes/Data | tail -1 | awk '{print $4}')" -ge 15 ]; do /bin/sleep 60; done
wait_ok
"$PY" ablation.py "$DATA" 500000 2012-01-01 base@M1 all@M1 >> ablation/run_mac.log 2>&1
echo "reprise terminée $(date)" >> ablation/run_mac.log
