#!/bin/bash
# Toutes les 20 min : copie locale des résultats de la VM Colab p2h1s, modèles compris (la VM est éphémère).
cd "$(dirname "$0")" || exit 1
cat > .status.py <<'PY'
import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; ps -eo args | grep -c '^/content/v/bin/python run_seed'; grep -a -c 'fold [0-9] TEST' *.log; free -g | sed -n 2p; tar czf /content/res.tgz --exclude='*.html' . ; ls -la /content/res.tgz"""],capture_output=True,text=True,errors="replace").stdout)
PY
while true; do
  { date; colab exec -s p2h1s -f .status.py --timeout 120 2>&1 | grep -v 'colab\] \(A new\|Run\|To silence\)'; } >> pull.log
  colab download -s p2h1s /content/res.tgz res.tgz.new >> pull.log 2>&1 && [ -s res.tgz.new ] && mv res.tgz.new res.tgz && tar xzf res.tgz 2>/dev/null
  [ -f 303/sliding_walk_forward_summary.csv ] && { echo "fini $(date)" >> pull.log; exit 0; }
  /bin/sleep 1200
done
