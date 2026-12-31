#!/bin/bash
# Fin de la file M15 -> attend au moins 15 Go libres -> base et all en M1 depuis 2012, 500 000 pas par fold.
cd /Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2 || exit 1
while kill -0 "$(cat ablation/queue_m15.pid)" 2>/dev/null; do /bin/sleep 30; done
until [ "$(df -g /System/Volumes/Data | tail -1 | awk '{print $4}')" -ge 15 ]; do /bin/sleep 60; done
export PYTHONUNBUFFERED=1
exec ~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 500000 2012-01-01 base@M1 all@M1 >> ablation/run_mac.log 2>&1
