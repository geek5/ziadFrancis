#!/bin/bash
# Écoute les tests p2h1t toutes les 5 min.  S'arrête à chaque événement : fold terminé, erreur, RAM basse, calcul arrêté, session injoignable.
cd "$(dirname "$0")" || exit 1
cat > .watch.py <<'PY'
import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; L=$(ls -t lr3e4.log ent005.log 2>/dev/null | head -1); echo "ACTIF $(ps -eo args | grep -c '^/content/v/bin/python run_variant')"; echo "FOLDS $(cat lr3e4.log ent005.log 2>/dev/null | grep -a -c 'fold [0-9] TEST')"; echo "ERREURS $(cat lr3e4.log ent005.log 2>/dev/null | grep -a -c Traceback)"; echo "DISPO $(free -m | awk 'NR==2{print $7}')"; echo "RUN $L"; grep -a -E 'fold [0-9] TEST' $L | tail -1 | sed 's/^ */DERNIER /'; echo "PAS $(grep -ao 'Fold [0-9]/3' $L | tail -1) $(grep -a total_timesteps $L | tail -1 | tr -d '| ')"; echo "ENTROPIE $(grep -a entropy_loss $L | tail -1 | tr -d '| ')"; echo "KL $(grep -a approx_kl $L | tail -1 | tr -d '| ')" """],capture_output=True,text=True,errors="replace").stdout)
PY
last="$(cat .watch.state 2>/dev/null)"; fail=0; zero=0
while true; do
  out=$(colab exec -s p2h1t -f .watch.py --timeout 90 2>&1 | grep -E '^(ACTIF|FOLDS|ERREURS|DISPO|RUN|DERNIER|PAS|ENTROPIE|KL) ')
  if ! echo "$out" | grep -q '^ACTIF'; then
    fail=$((fail+1)); if [ $fail -ge 3 ]; then date; echo "EVENEMENT session injoignable ou fermee"; colab sessions 2>&1 | grep -E '^\[p2h1t|No active'; exit 0; fi
  else
    fail=0
    state=$(echo "$out" | grep -E '^(FOLDS|ERREURS) ')
    act=$(echo "$out" | awk '/^ACTIF/{print $2}'); dispo=$(echo "$out" | awk '/^DISPO/{print $2}')
    if [ "${act:-0}" -eq 0 ]; then zero=$((zero+1)); else zero=0; fi
    if [ "$state" != "$last" ] || [ "$zero" -ge 2 ] || [ "${dispo:-9999}" -lt 1000 ]; then
      echo "$state" > .watch.state; date; echo "EVENEMENT"; echo "$out"; exit 0
    fi
  fi
  /bin/sleep 300
done
