#!/bin/bash
# File : base phl fvg en H1 (2014) une fois terminée l'ablation PID 81596.
cd /Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2 || exit 1
while kill -0 81596 2>/dev/null; do /bin/sleep 30; done
export PYTHONUNBUFFERED=1
exec ~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 150000 2014-01-01 base phl fvg >> ablation/run_mac.log 2>&1
