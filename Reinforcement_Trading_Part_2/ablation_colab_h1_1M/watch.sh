#!/bin/bash
# Écoute l'avancement Colab p2h1 toutes les 5 min.  S'arrête (et affiche) dès qu'il y a un événement :
# fold terminé, erreur, RAM basse, calcul arrêté, session injoignable.  À relancer après chaque événement.
cd "$(dirname "$0")" || exit 1
cat > .watch.py <<'PY'
import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; L=base.log; echo "ACTIF $(ps -eo args | grep -c '^/content/v/bin/python .*ablation')"; echo "FOLDS $(grep -a -c 'fold [0-9] TEST' $L)"; echo "ERREURS $(grep -a -c Traceback $L)"; echo "DISPO $(free -m | awk 'NR==2{print $7}')"; grep -a -E 'fold [0-9] TEST' $L | tail -1 | sed 's/^ */DERNIER /'; echo "PAS $(grep -ao 'Fold [0-9]/3' $L | tail -1) $(grep -a total_timesteps $L | tail -1 | tr -d '| ')"; echo "ENTROPIE $(grep -a entropy_loss $L | tail -1 | tr -d '| ')"; echo "KL $(grep -a approx_kl $L | tail -1 | tr -d '| ')" """],capture_output=True,text=True,errors="replace").stdout)
PY
last="$(cat .watch.state 2>/dev/null)"; fail=0
while true; do
  out=$(colab exec -s p2h1 -f .watch.py --timeout 90 2>&1 | grep -E '^(ACTIF|FOLDS|ERREURS|DISPO|DERNIER|PAS|ENTROPIE|KL) ')
  if ! echo "$out" | grep -q '^ACTIF'; then
    fail=$((fail+1)); if [ $fail -ge 3 ]; then date; echo "EVENEMENT session injoignable ou fermee"; colab sessions 2>&1 | grep -E '^\[p2h1|No active'; exit 0; fi
  else
    fail=0
    state=$(echo "$out" | grep -E '^(FOLDS|ERREURS) ')
    act=$(echo "$out" | awk '/^ACTIF/{print $2}'); dispo=$(echo "$out" | awk '/^DISPO/{print $2}')
    if [ "$state" != "$last" ] || [ "${act:-0}" -eq 0 ] || [ "${dispo:-9999}" -lt 1000 ]; then
      echo "$state" > .watch.state; date; echo "EVENEMENT"; echo "$out"; exit 0
    fi
  fi
  /bin/sleep 300
done
