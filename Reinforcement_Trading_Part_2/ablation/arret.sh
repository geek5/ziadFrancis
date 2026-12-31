#!/bin/bash
# Arrête la reprise, le garde-fou et tous les calculs d'ablation du Mac.
pkill -f 'ablation/reprise.sh'; pkill -f 'ablation/battery_guard.sh'
P='^/Users/abdallah/miniconda3/envs/rl_part2/bin/python'
pkill -9 -f "$P .*ablation\.py"; pkill -9 -f "$P -B -c from multiprocessing"
rm -f "$(cd "$(dirname "$0")" && pwd)/battery_guard.state"
