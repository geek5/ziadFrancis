#!/bin/bash
# Sous 2 Go libres : met en pause (SIGSTOP) tous les processus de l'env rl_part2.  Reprise : pkill -CONT -f rl_part2/bin/python
while true; do
  A=$(df -m /System/Volumes/Data | tail -1 | awk '{print $4}')
  if [ "$A" -lt 2048 ]; then
    pkill -STOP -f 'envs/rl_part2/bin/python'
    echo "$(date) PAUSE: ${A} Mo libres" >> "$(dirname "$0")/disk_guard.log"
    exit 0
  fi
  /bin/sleep 30
done
