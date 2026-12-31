#!/bin/bash
# Écoute l'avancement Colab p2m1 toutes les 5 min.  S'arrête (et affiche) dès qu'il y a un événement :
# fold terminé, nouveau run, erreur, RAM basse, calcul arrêté, session injoignable.  À relancer après chaque événement.
cd "$(dirname "$0")" || exit 1
cat > .watch.py <<'PY'
import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; echo "ACTIF $(ps -eo args | grep -c '^/content/v/bin/python .*ablation')"; echo "RUNS $(grep -a '^==' run_colab.log | tr '\n' ' ')"; echo "FOLDS $(cat *@M1.log | grep -a -c 'fold [0-9] TEST')"; echo "ERREURS $(cat *.log | grep -a -c Traceback)"; echo "DISPO $(free -m | awk 'NR==2{print $7}')"; L=$(ls -t *@M1.log | head -1); grep -a -E 'fold [0-9] TEST' $L | tail -1 | sed 's/^ */DERNIER /'; echo "PAS $L $(grep -a -E 'Fold [0-9]/5' $L | grep -ao 'Fold [0-9]/5' | tail -1) $(grep -a total_timesteps $L | tail -1 | tr -d '| ')" """],capture_output=True,text=True,errors="replace").stdout)
PY
last="$(cat .watch.state 2>/dev/null)"; fail=0
while true; do
  out=$(colab exec -s p2m1 -f .watch.py --timeout 90 2>&1 | grep -E '^(ACTIF|RUNS|FOLDS|ERREURS|DISPO|DERNIER|PAS) ')
  if ! echo "$out" | grep -q '^ACTIF'; then
    fail=$((fail+1)); if [ $fail -ge 3 ]; then date; echo "EVENEMENT session injoignable ou fermee"; colab sessions 2>&1 | grep -E '^\[p2m1|No active'; exit 0; fi
  else
    fail=0
    state=$(echo "$out" | grep -E '^(RUNS|FOLDS|ERREURS) ')
    act=$(echo "$out" | awk '/^ACTIF/{print $2}'); dispo=$(echo "$out" | awk '/^DISPO/{print $2}'); err=$(echo "$out" | awk '/^ERREURS/{print $2}')
    if [ "$state" != "$last" ] || [ "${act:-0}" -eq 0 ] || [ "${dispo:-9999}" -lt 1000 ]; then
      echo "$state" > .watch.state; date; echo "EVENEMENT"; echo "$out"; exit 0
    fi
  fi
  /bin/sleep 300
done
