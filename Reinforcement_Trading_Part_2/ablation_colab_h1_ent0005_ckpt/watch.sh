#!/bin/bash
# Écoute p2ck toutes les 5 min.  S'arrête à chaque événement : run terminé, erreur, RAM basse, calcul arrêté, session injoignable.
cd "$(dirname "$0")" || exit 1
cat > .watch.py <<'PY'
import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; L=$(ls -t 42.log 101.log 202.log 303.log 2>/dev/null | head -1); echo "ACTIF $(ps -eo args | grep -c '^/content/v/bin/python run_seed')"; echo "FINIS $(ls 42/sliding_walk_forward_summary.csv 101/sliding_walk_forward_summary.csv 202/sliding_walk_forward_summary.csv 303/sliding_walk_forward_summary.csv 2>/dev/null | wc -l)"; echo "ERREURS $(cat 42.log 101.log 202.log 303.log 2>/dev/null | grep -a -c Traceback)"; echo "DISPO $(free -m | awk 'NR==2{print $7}')"; echo "RUN $L $(grep -ao 'Fold [0-9]/3' $L | tail -1) $(grep -a total_timesteps $L | tail -1 | tr -d '| ')" """],capture_output=True,text=True,errors="replace").stdout)
PY
last="$(cat .watch.state 2>/dev/null)"; fail=0; zero=0
while true; do
  out=$(colab exec -s p2ck -f .watch.py --timeout 90 2>&1 | grep -E '^(ACTIF|FINIS|ERREURS|DISPO|RUN) ')
  if ! echo "$out" | grep -q '^ACTIF'; then
    fail=$((fail+1)); if [ $fail -ge 3 ]; then date; echo "EVENEMENT session injoignable ou fermee"; colab sessions 2>&1 | grep -E '^\[p2ck|No active'; exit 0; fi
  else
    fail=0
    state=$(echo "$out" | grep -E '^(FINIS|ERREURS) ')
    act=$(echo "$out" | awk '/^ACTIF/{print $2}'); dispo=$(echo "$out" | awk '/^DISPO/{print $2}')
    if [ "${act:-0}" -eq 0 ]; then zero=$((zero+1)); else zero=0; fi
    if [ "$state" != "$last" ] || [ "$zero" -ge 2 ] || [ "${dispo:-9999}" -lt 1000 ]; then
      echo "$state" > .watch.state; date; echo "EVENEMENT"; echo "$out"; exit 0
    fi
  fi
  /bin/sleep 300
done
