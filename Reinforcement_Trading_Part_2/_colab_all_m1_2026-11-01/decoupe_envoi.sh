#!/bin/bash
# Compresse feat_all_M1.pkl, le découpe en morceaux de 60 Mo et les envoie sur la session Colab p2m1.
# Usage : ./decoupe_envoi.sh feat_all_M1.pkl   puis, sur Colab, c_relaunch.py recolle et vérifie le md5.
set -u
PKL="$1"
md5 -q "$PKL"
gzip -1 -c "$PKL" > "$PKL.gz"
T=$(mktemp -d); cd "$T" || exit 1
split -b 60m "$OLDPWD/$PKL.gz" part_ 2>/dev/null || split -b 60m "$PKL.gz" part_
fails=0
for f in part_*; do
  n=0
  until colab upload -s p2m1 "$f" "/content/$f" 2>&1 | grep -q Uploaded; do
    n=$((n+1)); [ $n -ge 3 ] && { echo "ECHEC $f"; fails=1; break; }
    /bin/sleep 5
  done
done
echo "fails=$fails"
