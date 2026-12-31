#!/bin/bash
# Pause (SIGSTOP) de l'ablation si batterie <= PAUSE_AT % ou disque < 2 Go ; reprise (SIGCONT) si batterie >= RESUME_AT % et disque ok.
# Ne touche qu'aux processus ablation.py et à leurs workers de l'env rl_part2.  L'état « en pause » est le fichier $STATE.
PAUSE_AT=${PAUSE_AT:-20}; RESUME_AT=${RESUME_AT:-90}; INTERVAL=${INTERVAL:-60}
HERE="$(cd "$(dirname "$0")" && pwd)"
STATE=${STATE:-$HERE/battery_guard.state}; LOG=${LOG:-$HERE/battery_guard.log}
PY='^/Users/abdallah/miniconda3/envs/rl_part2/bin/python'
sig() { pkill "-$1" -f "$PY .*ablation\.py"; pkill "-$1" -f "$PY -B -c from multiprocessing"; }
while true; do
  B=$(pmset -g batt | grep -Eo '[0-9]+%' | head -1 | tr -d '%')
  D=$(df -m /System/Volumes/Data | tail -1 | awk '{print $4}')
  if [ -z "$B" ]; then B=100; fi
  if [ -f "$STATE" ]; then
    if [ "$B" -ge "$RESUME_AT" ] && [ "$D" -ge 2048 ]; then
      rm -f "$STATE"; sig CONT; echo "$(date '+%F %T') REPRISE batterie=$B% disque=${D}Mo" >> "$LOG"
    else
      sig STOP   # un processus lancé entre-temps est aussi mis en pause
    fi
  elif [ "$B" -le "$PAUSE_AT" ] || [ "$D" -lt 2048 ]; then
    touch "$STATE"; sig STOP; echo "$(date '+%F %T') PAUSE batterie=$B% disque=${D}Mo" >> "$LOG"
  fi
  [ -n "$ONCE" ] && exit 0
  /bin/sleep "$INTERVAL"
done
