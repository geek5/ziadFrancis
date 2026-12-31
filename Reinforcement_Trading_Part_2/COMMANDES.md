# Commandes de l'ablation

Comment lancer, suivre et arrêter les entraînements sur le Mac, le PC et Colab. État au 2026-10-31.

**Règle n° 1 : une seule file à la fois par machine, et jamais le même run sur deux machines.**

| Machine | Dossier | Rôle actuel |
|---|---|---|
| Mac | `/Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2` | Ablation H1 (sauf `fvg`), copies de résultats |
| PC Windows | `E:\rl_part2` | Arrêté le 31 octobre, plus aucun calcul |
| Colab, session `p2m1` | `/content/p2` | Tout est terminé : M5, `fvg` H1, M15 (`p2m5`, fermée) et M1 (`p2m1`). Résultats sur le Mac |

## 1. Principe

```bash
python ablation.py <dossier_data> <pas_par_fold> <date_debut> <run1> <run2> ...
```

Sans liste de runs, les 12 runs tournent en H1.

| Run | Features | Ce qui est activé |
|---|---|---|
| `base` | 25 | Features d'origine |
| `phl` | 31 | + Protected Highs & Lows |
| `fvg` | 33 | + Fair Value Gaps, iFVG, BAG |
| `ob` | 29 | + order blocks |
| `session` | 30 | + hauts et bas Asie et Londres, sweeps |
| `structure` | 28 | + MSS, turtle soup |
| `turtle` | 30 | + Donchian, NR7 |
| `rsi` | 28 | + RSI : croisement, moyenne, divergence |
| `vwap` | 28 | + VWAP, volume relatif |
| `price_action` | 28 | + second entry, position de la barre, choc |
| `context` | 37 | + veille et semaine précédente, ADX, efficiency ratio, régime de vol, niveaux ronds |
| `all` | 77 | Tout ce qui précède |

**Timeframe :** H1 par défaut. Le suffixe `@M1`, `@M5` ou `@M15` le change : `base@M15`, `all@M1`.

**Reprise :** un run qui a déjà `ablation/<run>/sliding_walk_forward_summary.csv` est sauté. On peut donc relancer la même commande sans risque. Un run interrompu repart du début.

**Résultats**
- `ablation/<run>/sliding_walk_forward_summary.csv` : une ligne par fold.
- `ablation/ablation_summary.csv` : une ligne par run.

| Colonne | Sens |
|---|---|
| `test_return_mean` | Rendement moyen sur les fenêtres de test, en %. Le chiffre principal |
| `test_return_sum` | Somme des rendements de test |
| `folds_positive` | Nombre de folds de test gagnants |
| `test_pf_mean` | Profit factor moyen. Au-dessus de 1, le run gagne |
| `test_sharpe_mean` | Sharpe moyen |
| `test_avg_r` | Gain moyen par trade, en multiples du risque |
| `test_trades` | Nombre total de trades de test |
| `val_return_mean` | Rendement moyen sur la validation |
| `vs_base_return` | Écart de rendement avec le run `base` (H1) |

Une seule graine par run : un petit écart entre deux runs ne prouve rien. La base H1 varie déjà jusqu'à 6,68 points sur un fold entre deux machines.

## 2. Mac

```bash
cd /Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2
```

Environnement : `~/miniconda3/envs/rl_part2/bin/python`.

Les données sont dans `/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m`.

### Exemples

En H1 :
```bash
~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 150000 2014-01-01 fvg
```

En M15 :
```bash
~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 150000 2012-01-01 base@M15 all@M15
```

En M1 :
```bash
~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 500000 2012-01-01 base@M1 all@M1
```

**Le correctif de vitesse n'est pas installé sur le Mac.** Sans lui, M15, M5 et M1 sont très lents. Installe-le avant de lancer ces échelles (section 6), ou passe par `reprise.sh`.

### En arrière-plan

```bash
nohup ~/miniconda3/envs/rl_part2/bin/python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 150000 2014-01-01 fvg >> ablation/run_mac.log 2>&1 < /dev/null &
```

### Avec le garde-fou batterie

```bash
nohup ablation/reprise.sh > ablation/reprise.out 2>&1 < /dev/null &
```

`reprise.sh` démarre le garde-fou, installe le correctif de vitesse avec sauvegarde, puis lance `base@M1` et `all@M1` à 500 000 pas par fold, s'il y a au moins 15 Go libres.

**Ne le lance pas tant que le PC fait le M1.** Sinon, le même calcul tourne deux fois.

`ablation/battery_guard.sh` :
- **Pause :** batterie à 20 % ou moins, ou moins de 2 Go libres.
- **Reprise :** batterie à 90 % ou plus, et au moins 2 Go libres.
- **Fréquence :** toutes les 60 secondes.
- **Méthode :** les processus sont gelés (`SIGSTOP`) puis relancés (`SIGCONT`), sans être tués. Une extinction du Mac fait quand même perdre le fold en cours.
- **État :** le fichier `ablation/battery_guard.state` veut dire « en pause ».

Pour changer les seuils sur un lancement :
```bash
RESUME_AT=50 PAUSE_AT=15 nohup ablation/reprise.sh > ablation/reprise.out 2>&1 < /dev/null &
```

Pour les changer durablement, modifie la ligne 4 de `battery_guard.sh`.

### Suivre

```bash
tail -f ablation/run_mac.log
```
```bash
cat ablation/battery_guard.log
```
```bash
pmset -g batt
```
```bash
ps axo pid,state,pcpu,command | grep '[a]blation.py'
```

Dans `ps`, l'état `T` veut dire « en pause ».

### Arrêter

```bash
ablation/arret.sh
```

Arrête la file, le garde-fou et les calculs d'ablation, et supprime `battery_guard.state`. Les runs terminés restent, le fold en cours est perdu. Après `arret.sh`, relancer `reprise.sh` démarre tout de suite si la batterie est au-dessus de 20 %.

## 3. PC Windows

```bash
ssh abdel@192.168.1.16
```

Le shell par défaut est `cmd`. Dans `E:\rl_part2` : `code\` (le projet), `data\1m\` (les données), `venv\` (Python 3.11).

### État actuel

**Rien ne tourne sur le PC :** le M1 a été déplacé sur Colab. Le code et les résultats restent dans `E:\rl_part2`. La coupure de dimanche est annulée.

- `code\ablation\_interrompu_2026-10-31\` : le `base@M1` arrêté au fold 5, avec ses 4 folds terminés.
- `mem_guard.ps1` : à relancer avec tout long calcul. Si la RAM libre reste sous 1 Go pendant 3 minutes, il arrête uniquement les processus Python du projet, pour protéger NinjaTrader et QuestDB. Rien ne redémarre ensuite tout seul.
- `cutoff.ps1` : coupe le calcul à 21:00 UTC le 1er novembre 2026. La date est écrite dans le script, à changer avant de le réutiliser.

### Lancer

Pour un run, adapte d'abord la ligne de commande dans un fichier `.cmd`, sur le modèle de `run_all_m1.cmd`. `PYTHONUTF8=1` est obligatoire, sinon Python plante sur les caractères accentués :

```bat
@echo off
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1
cd /d E:\rl_part2\code
E:\rl_part2\venv\Scripts\python.exe ablation.py E:\rl_part2\data\1m 500000 2012-01-01 all@M1 >> ablation\run_pc.log 2>&1
```

Puis lance-le en priorité basse depuis PowerShell, de façon à survivre à la fermeture de SSH :

```powershell
$si = New-CimInstance -ClientOnly -ClassName Win32_ProcessStartup -Property @{PriorityClass=[uint32]16384; ShowWindow=[uint16]0}
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='cmd /c E:\rl_part2\run_all_m1.cmd'; ProcessStartupInformation=$si}
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='powershell -NoProfile -ExecutionPolicy Bypass -File E:\rl_part2\mem_guard.ps1'; ProcessStartupInformation=$si}
```

Attends une minute entre le run et le garde-fou : `mem_guard.ps1` s'arrête s'il ne voit aucun Python du projet pendant 5 minutes.

### Suivre

```bat
type E:\rl_part2\code\ablation\run_pc.log
type E:\rl_part2\code\ablation\base@M1.log
type E:\rl_part2\queue_all_m1.log
type E:\rl_part2\mem_guard.log
type E:\rl_part2\cutoff.log
tasklist /FI "IMAGENAME eq python.exe"
```

### Arrêter

Dans PowerShell, sur le PC. Ces commandes ne touchent ni NinjaTrader ni QuestDB :

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'queue_all_m1|mem_guard|run_m1|run_all_m1' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Get-Process python | Where-Object { $_.Path -like 'E:\rl_part2\venv\*' -or $_.Path -like '*\uv\python\cpython-3.11*' } | Stop-Process -Force
```

La deuxième commande arrête tout Python 3.11 installé par `uv`, qui ne sert ici qu'à ce projet à la date de ce document. Vérifie que c'est toujours le cas.

## 4. Colab

Session gratuite : 2 vCPU, 12 Go de RAM, sans GPU. Elle peut être coupée à tout moment, notamment sans navigateur ouvert ou après environ 12 h.

### Comment la session a été créée

Depuis le Mac :

```bash
colab new -s p2m1
```

Les archives envoyées sont `_mem_patch_2026-10-31/p2_code.tgz` (le code) et `_xau_1m.tgz` (les données, dans `/Users/abdallah/www/ziadFrancis`) :

```bash
colab upload -s p2m1 _mem_patch_2026-10-31/p2_code.tgz /content/p2_code.tgz
```
```bash
colab upload -s p2m1 /Users/abdallah/www/ziadFrancis/_xau_1m.tgz /content/_xau_1m.tgz
```

Toute commande sur la VM passe par un fichier Python local :

```bash
colab exec -s p2m1 -f mon_script.py --timeout 500
```

Installation exécutée sur la VM :

```bash
mkdir -p /content/p2 /content/data
tar xzf /content/p2_code.tgz -C /content/p2
tar xzf /content/_xau_1m.tgz -C /content/data
uv python install 3.11
uv venv --python 3.11 /content/v
uv pip install --python /content/v/bin/python --extra-index-url https://download.pytorch.org/whl/cpu "torch==2.2.2+cpu" "numpy==1.26.4" "pandas==2.3.3" "gymnasium==1.0.0" "stable-baselines3==2.4.1" "plotly>=5.18" "nbformat>=5.9" "tqdm>=4.66" "scikit-learn>=1.3"
```

### Lancer

Utilise `Popen` avec une sortie vers un fichier. Un `&` dans `subprocess.run(..., capture_output=True)` bloque le kernel jusqu'à la fin du run. `MPLBACKEND=Agg` est obligatoire, sinon `stable_baselines3` plante à l'import.

```python
import os, subprocess
os.makedirs("/content/p2/ablation", exist_ok=True)
log = open("/content/p2/ablation/run_colab.log", "a")
subprocess.Popen(["/content/v/bin/python", "ablation.py", "/content/data/1m", "500000", "2012-01-01", "base@M1", "all@M1"],
                 cwd="/content/p2", stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                 env=dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1"))
```

### Suivre

```bash
colab sessions
```
```bash
colab usage
```
```bash
colab url -s p2m1
```

Pour voir la progression, mets ceci dans `mon_script.py` et lance-le avec `colab exec` :

```python
import subprocess
print(subprocess.run("cd /content/p2/ablation; grep -a '^==' run_colab.log; ls -t *.log | head -1; free -g", shell=True, capture_output=True, text=True).stdout)
```

### Arrêter

```bash
colab stop -s p2m1
```

Cela supprime la VM et tout ce qu'elle contient. Vérifie d'abord que `ablation_colab_m1/` est à jour.

## 5. Récupération des résultats vers le Mac

| Dossier du Mac | Script | Source | Fréquence |
|---|---|---|---|
| `ablation_colab_m1/` | `pull.sh` | Colab, session `p2m1`, modèles compris | Terminé, copie vérifiée |
| `ablation_colab_m5/` | `pull.sh` | Colab, session `p2m5` | Terminé |
| `ablation_pc_m1/` | `pull_pc.sh` | PC | Arrêté |

Les graphiques (`.html`) ne sont pas copiés, et les modèles ne le sont que pour `ablation_colab_m1/`. Les scripts s'arrêtent seuls une fois le dernier run terminé, et aussi si le Mac s'éteint.

Pour les relancer après un redémarrage, depuis le dossier du projet :

```bash
(cd ablation_colab_m1 && nohup ./pull.sh > /dev/null 2>&1 < /dev/null &)
```

Pour vérifier qu'ils tournent :
```bash
pgrep -fl 'pull.sh|pull_pc.sh'
```

Journal : `ablation_colab_m1/pull.log`. Ces contacts réguliers semblent aussi garder la session Colab ouverte : `p2m5` a été fermée après la fin de sa copie.

## 6. Correctifs, sauvegardes et précautions

### Correctifs

| Correctif | Où | Contenu | État |
|---|---|---|---|
| Vitesse | `_perf_patch_2026-10-31/` | `env_bracket.py`, `config.py`, `train_ppo.py`, `ablation.py` | Installé sur Colab et le PC, **pas sur le Mac** |
| Réduction mémoire | `_mem_patch_2026-10-31/` (version complète) | `env_bracket.py`, `train_ppo.py` | Installée sur Colab `p2m1`. Le PC a une version antérieure, sans la réduction du processus principal |

- **Vitesse :** l'environnement lit des tableaux numpy au lieu de pandas (7 à 9 fois plus rapide), le graphique de fin d'entraînement est coupé pour les runs `@TF`, et le M1 fait 4 évaluations par fold au lieu de 20.
- **Réduction mémoire :** chaque processus de calcul et le processus principal ne gardent plus que le nécessaire. Un walk-forward court M15 donne un résumé et une courbe d'equity identiques avec et sans cette version.
- **Tests :** l'environnement reste identique bit à bit sur les tests faits (mêmes actions, mêmes observations, récompenses, trades et equity). L'espacement des évaluations en M1 peut en revanche changer le checkpoint retenu.

Pour installer le correctif de vitesse à la main sur le Mac, sans aucun run en cours, depuis le dossier du projet :

```bash
mkdir -p _backup_before_perf_2026-10-31 && for f in env_bracket.py config.py train_ppo.py ablation.py; do cp -p "$f" _backup_before_perf_2026-10-31/ && cp "_perf_patch_2026-10-31/$f" "$f"; done
```

Ne remplace jamais ces fichiers pendant qu'un run tourne : les runs suivants et les processus de calcul liraient le nouveau code en cours de route.

### Sauvegardes

| Dossier | Contenu |
|---|---|
| `_backup_before_fix_2026-10-31/` | Code d'avant le correctif du 31 octobre |
| `_backup_before_perf_2026-10-31/` | Code d'avant le correctif de vitesse (créé à l'installation) |
| `E:\rl_part2\backup_before_mem\` | Code du PC d'avant la réduction mémoire (créé à l'installation) |
| `ablation_invalide_2026-10-31/` | Anciens runs invalides, à ne pas utiliser |
| `ablation/reprise_avant_colab.sh` | Ancienne version de la file du Mac |

### Précautions

- **QuestDB :** lecture seule. Ces runs n'y écrivent rien.
- **Fichiers `.nrd` :** ne jamais les supprimer.
- **NinjaTrader :** ne jamais l'arrêter. Le calcul tourne en priorité basse sur le PC, mais il peut quand même le ralentir (RAM). Garde la coupure tant qu'il sert en direct à l'ouverture.
- **`trade_real.py` et `viewer/server.py` sur le Mac :** n'en font pas partie, n'y touche pas.
- **Une seule file à la fois :** sur chaque machine, et jamais le même run sur deux machines.
- **Disque du Mac :** il est presque plein et le swap y prend de la place. Le M1 sur le Mac demande au moins 15 Go libres.
