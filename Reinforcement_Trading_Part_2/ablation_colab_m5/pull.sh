#!/bin/bash
# Toutes les 20 min : état de la VM Colab p2m5 et copie locale des résultats (la VM est éphémère).
cd "$(dirname "$0")" || exit 1
cat > .status.py <<'PY'
import subprocess
print(subprocess.run(["bash","-c",r"""cd /content/p2/ablation; pgrep -fc 'ablation.py'; grep -a '^==' run_colab.log | tr '\n' ' '; echo; L=$(ls -t *.log | grep -v run_colab | head -1); echo $L; grep -a -E '^── Fold' $L | cut -c1-16 | tail -1; grep -a total_timesteps $L | tail -1; grep -a -c Traceback $L; free -g | sed -n 2p; tar czf /content/res.tgz --exclude='*.zip' --exclude='*.pkl' --exclude='*.html' . ; ls -la /content/res.tgz"""],capture_output=True,text=True).stdout)
PY
while true; do
  { date; colab exec -s p2m5 -f .status.py --timeout 120 2>&1 | grep -v 'colab\] \(A new\|Run\|To silence\)'; } >> pull.log
  colab download -s p2m5 /content/res.tgz res.tgz.new >> pull.log 2>&1 && [ -s res.tgz.new ] && mv res.tgz.new res.tgz && tar xzf res.tgz 2>/dev/null
  [ -f all@M15/sliding_walk_forward_summary.csv ] && { echo "fini $(date)" >> pull.log; exit 0; }
  /bin/sleep 1200
done
