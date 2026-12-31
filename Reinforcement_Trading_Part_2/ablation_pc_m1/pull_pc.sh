#!/bin/bash
# Toutes les 30 min : copie les résultats M1 du PC (sans modèles) vers ce dossier.
cd "$(dirname "$0")" || exit 1
H=abdel@192.168.1.16
while true; do
  ssh -o BatchMode=yes -o ConnectTimeout=15 $H "tar -C E:/rl_part2/code/ablation -czf E:/rl_part2/res.tgz --exclude=*.zip --exclude=*.pkl --exclude=*.html ." >> pull.log 2>&1 \
    && scp -q -o BatchMode=yes "$H:E:/rl_part2/res.tgz" res.tgz.new >> pull.log 2>&1 && mv res.tgz.new res.tgz && tar xzf res.tgz 2>/dev/null
  echo "copie $(date)" >> pull.log
  [ "$(wc -l < all@M1/sliding_walk_forward_summary.csv 2>/dev/null || echo 0)" -gt 1 ] && { echo "fini $(date)" >> pull.log; exit 0; }
  /bin/sleep 1800
done
