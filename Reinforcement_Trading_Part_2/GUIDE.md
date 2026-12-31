# Guide d'utilisation de Reinforcement_Trading_Part_2

Ce projet entraîne un agent PPO à trader le XAUUSD et mesure honnêtement s'il gagne sur des périodes qu'il n'a jamais vues. Ce guide explique comment s'en servir. Pour les commandes sur le Mac, le PC et Colab, voir [COMMANDES.md](COMMANDES.md).

## Comment ça marche

1. **Données :** des bougies M1 de XAUUSD (Dukascopy par défaut).
2. **Barres de décision :** les M1 sont regroupées selon `decision_timeframe` (H1 par défaut). L'agent décide une fois par barre.
3. **Features :** des indicateurs sans regard vers le futur, normalisés (ATR, prix). De 25 à 77 colonnes selon ce qui est activé.
4. **Action de l'agent :** direction (rester à plat, acheter ou vendre), taille du stop (1, 1,5 ou 2 ATR) et objectif (1, 1,5, 2 ou 3 R). La taille de position n'est pas choisie par l'agent : chaque trade risque 0,5 % du compte.
5. **Simulation :** le stop et l'objectif sont vérifiés sur les bougies M1. Si les deux sont touchés dans la même bougie, le stop passe en premier, par prudence. Le spread, le slippage et la commission sont inclus.
6. **Validation :** walk-forward glissant, voir ci-dessous.

## Installation

Depuis `/Users/abdallah/www/ziadFrancis`, `setup_envs.sh` crée l'environnement conda `rl_part2`.

```bash
bash setup_envs.sh
```

Puis, avant de lancer une commande de ce guide :

```bash
conda activate rl_part2
```
```bash
cd /Users/abdallah/www/ziadFrancis/Reinforcement_Trading_Part_2
```

Versions à garder : Python 3.11, torch 2.2.2, numpy inférieur à 2, stable-baselines3 2.4.1. Ne les change pas sans raison : les résultats ne seraient plus comparables.

## Les données

Réglage `data_source` dans `config.py` :

| Valeur | Source | À régler |
|---|---|---|
| `"dukascopy"` (défaut) | CSV mensuels `xauusd_1m_AAAA-MM.csv` | `dukascopy_dir`, `price_is_bid = False` |
| `"questdb"` | Table de barres sur le PC, en lecture seule, avec cache local | `qdb_symbol`, `qdb_source`, `qdb_timeframe` |
| `"csv"` | Un fichier MT4/MT5 | `csv_path`, et `price_is_bid = True` pour un fichier Bid |

Pour télécharger ou compléter les données Dukascopy, depuis `pine indicateurs` :

```bash
python3 backtest/download_dukascopy.py --markets XAUUSD --start 2012-01-01
```

**Limite actuelle :** les données du Mac s'arrêtent à juillet 2023. Les résultats ne disent donc rien de 2024 à 2026.

## Le parcours conseillé

### 1. Vérifier le pipeline et obtenir une référence sans RL

```bash
python run_pipeline.py
```

Charge les données, contrôle l'absence de fuite d'information, optimise une stratégie simple de suivi de tendance, et écrit tout dans `outputs/`. Le test reste scellé.

Pour voir le résultat sur un graphique :

```bash
python view_results.py --bars 1000
```

Autres options : `--start 2024-01-01`, `--end 2024-06-01`, `--split val`.

### 2. Trouver les meilleures features : l'ablation

```bash
python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 150000 2014-01-01
```

Entraîne un modèle par famille de features, avec le même budget et la même graine, et écrit `ablation/ablation_summary.csv`. C'est l'outil pour « activer ou désactiver » des features. Détail des runs et des colonnes dans [COMMANDES.md](COMMANDES.md).

### 3. Entraîner le modèle complet

```bash
python train_ppo.py
```

Lance le walk-forward glissant avec les réglages de `config.py` : 3 millions de pas par fold, et les 77 features sauf si tu en désactives. **C'est très long** : une fenêtre tous les 6 mois sur toute la période, soit plusieurs dizaines d'entraînements selon la durée des données. Pour un essai plus court avec toutes les features, 500 000 pas par fold et un fold par an :

```bash
python run_walk_forward_pine.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 500000 12
```

Ce script écrit dans `models_pine/`.

Le modèle du dernier fold est le modèle à déployer. S'il échoue au contrôle de cohérence entre folds, le fichier `NO_DEPLOY.txt` est écrit : ne l'utilise pas en réel.

### 4. Diagnostiquer

```bash
python training_diagnostics.py
```

L'agent apprend-il ? Y a-t-il surapprentissage ? Les features portent-elles un signal ? À lancer après `train_ppo.py`. Il faut `scipy`, qui n'est pas dans `requirements.txt`.

### 5. Test final, une seule fois

```bash
python final_holdout_eval.py
```

Évalue le modèle de `models/` sur les 10 % de données mis de côté, et écrit dans `outputs/final_holdout/`.

**Une seule fois, quand tout est figé.** Si tu changes ensuite quelque chose à cause de ce résultat, le test n'est plus indépendant et le chiffre n'a plus de valeur.

## Le walk-forward glissant

Chaque fold simule « ré-entraîner, puis trader la période suivante ».

```text
entraînement 5 ans  →  validation 6 mois  →  TEST 6 mois
     puis la fenêtre avance de sliding_step_months
```

- **Entraînement :** l'agent apprend.
- **Validation :** sert à choisir le meilleur checkpoint du fold.
- **Test :** jamais vu. **C'est le chiffre qui compte.**
- **Holdout final :** les derniers 10 % des données sont exclus de tous les folds, et réservés à `final_holdout_eval.py`.

## Réglages utiles dans `config.py`

| Réglage | Défaut | Rôle |
|---|---|---|
| `decision_timeframe` | `"H1"` | Échelle de décision : `M1`, `M5`, `M15`, `H1`, `H4`… |
| `start_date`, `end_date` | `None` | Période des données |
| `max_days_for_demo` | `None` | Limite à N jours pour un essai rapide |
| `use_phl_features` | `True` | Protected Highs & Lows |
| `use_pine_features` | `True` | Features tirées des scripts Pine |
| `pine_groups` | `None` | Familles Pine à garder, par exemple `("fvg",)`. `None` = toutes |
| `use_context_features` | `True` | Features de contexte |
| `sl_atr_multipliers` | `(1.0, 1.5, 2.0)` | Stops proposés à l'agent |
| `tp_r_multipliers` | `(1.0, 1.5, 2.0, 3.0)` | Objectifs proposés à l'agent |
| `risk_fraction` | `0.005` | Risque par trade |
| `spread_bps`, `slippage_bps` | `1.0`, `0.1` | Coûts, en points de base |
| `commission_per_trade` | `0.01` | Commission par trade |
| `sliding_step_months` | `6` | Avance de la fenêtre. 12 divise le nombre de folds par deux |
| `ppo_*` | voir le fichier | Réglages de PPO |

Un modèle entraîné attend exactement le même nombre de features : si tu changes les features, il faut le réentraîner.

## Lire les résultats

| Fichier | Contenu |
|---|---|
| `ablation/ablation_summary.csv` | Comparaison des runs de l'ablation |
| `<dossier>/sliding_walk_forward_summary.csv` | Résultats par fold |
| `<dossier>/sliding_oos_equity.csv` | Courbe d'equity hors échantillon, folds raccordés |
| `<dossier>/eval_logs/consistency_evals.csv` | Évaluations pendant l'entraînement |
| `<dossier>/NO_DEPLOY.txt` | Le modèle a échoué au contrôle : ne pas le déployer |
| `outputs/` | Sorties de `run_pipeline.py` |

Comment juger un run :
- **Regarde le test, jamais l'entraînement.**
- **Un bon run gagne sur la plupart des folds**, pas sur un seul : une moyenne positive tirée par un fold ne suffit pas.
- **Profit factor nettement au-dessus de 1**, et assez de trades.
- **Compare à `base` sur la même machine.** Une seule graine et peu de folds donnent beaucoup de bruit : confirme avec plusieurs graines avant de conclure.
- **Regarde les coûts.** Plus l'échelle est petite, plus ils pèsent sur chaque trade.

## Ce que disent les résultats au 2026-10-31

Aucune configuration n'a montré de gain robuste. **Rien de tout cela ne justifie du trading réel.**

Les runs à 150 000 pas (H1, M15, M5) ont très peu appris d'après leurs journaux, donc ces comparaisons sont fragiles. Voir [GUIDE_CODE_ENTRAINEMENT.md](GUIDE_CODE_ENTRAINEMENT.md).

| Échelle | `base`, test moyen | Commentaire |
|---|---|---|
| H1 | -5,02 % | `context` +1,22 %, `fvg` +0,89 %, à confirmer avec plusieurs graines |
| M15 | -25,62 % | Tous les folds de tous les runs sont négatifs |
| M5 | -46,21 % | Tous les folds sont négatifs. D'après une estimation, les coûts dépassent la perte |
| M1 | -37,55 % | 500 000 pas par fold au lieu de 150 000. Tous les folds sont négatifs. `all@M1` : -92,73 % |

## Fichiers du projet

| Fichier | Rôle |
|---|---|
| `config.py` | Tous les réglages |
| `data_loader.py` | Chargement, fuseaux horaires, découpage en folds |
| `features.py` | Features de base, assemblage des familles |
| `phl_features.py`, `protected_hl.py` | Protected Highs & Lows |
| `pine_features.py` | Features tirées des scripts Pine |
| `context_features.py` | Features de contexte |
| `env_bracket.py` | Environnement de trading simulé |
| `train_ppo.py` | Entraînement et walk-forward |
| `ablation.py` | Un entraînement par famille de features |
| `run_walk_forward_pine.py` | Walk-forward court avec toutes les features |
| `run_pipeline.py` | Pipeline de référence, sans RL |
| `baselines.py` | Stratégies simples de comparaison |
| `evaluate.py` | Métriques et rapports |
| `visualize.py`, `view_results.py` | Graphiques |
| `training_diagnostics.py` | Diagnostics d'apprentissage |
| `final_holdout_eval.py` | Test final unique |
| `leakage_checks.py` | Contrôle de fuite d'information |
| `notebooks/` | Analyses détaillées |

## Précautions

- **QuestDB :** lecture seule.
- **Fichiers `.nrd` :** ne jamais les supprimer.
- **Une seule file à la fois,** et ne remplace jamais le code pendant qu'un run tourne.
- **Mac :** son disque est presque plein, et le M1 demande beaucoup de RAM. Préfère le PC ou Colab pour les longs calculs.

`README.md` en anglais décrit aussi le projet, mais il date un peu : `notebooks/XAUUSD_RL_Pipeline_Demo.ipynb` n'existe plus, et `python train_ppo.py` lance bien le walk-forward glissant.
