# Reinforcement Trading — Part 1 (EURUSD H1, PPO)

Prototype d'agent PPO (stable-baselines3) qui, à chaque bougie H1 de l'EURUSD, choisit
« pas de trade » ou une combinaison (direction, stop-loss, take-profit). C'est la première
version du projet ; la Part 2 (`../Reinforcement_Trading_Part_2`) en est la version
complète (XAUUSD, exécution M1, coûts, walk-forward).

## Fichiers

| Fichier | Rôle |
|---|---|
| `indicators.py` | Charge le CSV et ajoute RSI 14, MA 20/50, ATR 14 et la pente de la MA 20 (pandas_ta). |
| `trading_env.py` | Environnement `gym` : observation = 30 dernières bougies × toutes les colonnes ; action discrète `1 + 2 × |SL| × |TP|`. |
| `train_agent.py` | Entraîne PPO sur `data/EURUSD_..._01.07.2020-15.07.2023.csv` et sauvegarde `model_eurusd.zip`. |
| `test_agent.py` | Rejoue le modèle sur le fichier de test, écrit `trade_history_output.csv` et trace l'equity. |
| `visual_checks.ipynb` | Vérifications visuelles sur graphiques (voir plus bas). |
| `data/` | Bougies EURUSD H1 Bid, colonnes `Gmt time, Open, High, Low, Close, Volume`. |

## Utilisation

```bash
pip install -r Requirements.txt
python train_agent.py      # → model_eurusd.zip
python test_agent.py       # → trade_history_output.csv + courbe d'equity
jupyter notebook visual_checks.ipynb
```

## Fonctionnement

- **Observation** : fenêtre de 30 bougies (OHLCV + indicateurs), valeurs brutes, sans la bougie d'entrée.
- **Action** : 0 = pas de trade ; sinon (short/long, SL ∈ {30, 60, 80} pips, TP ∈ {30, 60, 80} pips) dans les scripts.
- **Récompense** : entrée au Close ; on regarde uniquement la bougie suivante. SL touché → −SL,
  TP touché → +TP, sinon différence de Close. Résultat en pips, ajouté directement à l'equity (10 000).

## Le notebook `visual_checks.ipynb`

À lancer depuis ce dossier. Chaque section correspond à un point à confirmer à l'œil :

1. **Dates** : ancien chargement vs chargement corrigé (ordre chronologique).
2. **Indicateurs** : MA 20/50 sur les bougies, RSI, ATR en pips.
3. **Train / test** : chevauchement des deux fichiers, et test « propre » (après la fin du train).
4. **Observation** : heatmap brute vs normalisée de la fenêtre de 30 bougies ; position de la bougie d'entrée.
5. **Récompense** : exemples de trades d'une bougie avec SL/TP, et fréquence réelle de touche du SL/TP.
6. **Trades de l'agent** : utilise `model_eurusd.zip` s'il existe, sinon une politique aléatoire.
7. **Equity** avec et sans un spread hypothétique.

Si `pandas_ta` ne s'importe pas, le notebook calcule les mêmes indicateurs en pandas pur.
L'env `rl_part1` installe `pandas_ta` via le fork `pandas-ta-openbb` (compatible numpy 1.26,
nécessaire pour torch 2.2.2 sur Mac Intel) ; RSI/SMA/ATR identiques à pandas_ta 0.4.71b0.

## Limites connues

- **Dates (corrigé le 2026-10-30)** : `parse_dates=True` laissait la colonne `Gmt time` en texte ;
  `sort_index()` triait alors par ordre alphabétique (`01.07…`, `01.08…`) et mélangeait les bougies.
  `indicators.py` lit maintenant le format `%d.%m.%Y %H:%M:%S.%f` explicitement.
  Tout modèle entraîné avant cette date l'a été sur des données mélangées.
- **Test non indépendant** : le fichier de test commence le 20/02/2023, le train finit le 15/07/2023
  (environ 20 % du test déjà vu).
- **Aucun coût** : ni spread, ni commission, ni slippage.
- **Trade d'une seule bougie** : les SL/TP de 30 à 80 pips sont rarement touchés en 1 h,
  la récompense est surtout la variation de Close.
- **SL et TP dans la même bougie** : compté perdant pour un long, mais pas toujours pour un short.
- **Pas de normalisation** des observations ; seulement 10 100 timesteps d'entraînement.
- **API `gym` ancienne** (reset sans info, step à 4 valeurs) alors que SB3 2.x attend `gymnasium`.
- `Requirements.txt` est encodé en UTF-16 et contient `pywin32` (Windows uniquement).
