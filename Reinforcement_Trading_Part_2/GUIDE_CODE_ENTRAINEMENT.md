# Le code de l'entraînement : comment il marche et comment le juger

Ce guide complète [GUIDE_DEBUTANT_RL.md](GUIDE_DEBUTANT_RL.md). Il montre les parties du code qui entraînent le modèle, comment voir s'il apprend, et comment savoir si un entraînement est bon.

Les numéros de ligne correspondent au code actuel du Mac. Les versions de Colab (`_colab_all_m1_2026-11-01/`) ont en plus les correctifs de vitesse et de mémoire, donc leurs numéros sont un peu décalés.

## Ce qu'il faut retenir d'abord

**Nos journaux montrent que les runs à 150 000 pas (H1, M15, M5) ont très peu appris.** Leur `entropy_loss` reste à -3,58 ou presque du début à la fin, c'est-à-dire le niveau d'une politique presque au hasard. Le M1 à 500 000 pas apprend davantage, mais surtout à moins trader.

Les écarts entre leurs résultats reflètent donc peut-être plus le hasard de départ que la valeur des features. La section 2.3 explique comment le lire.

## 1. Le code, dans l'ordre d'exécution

| Étape | Où | Ce que ça fait |
|---|---|---|
| 1. Choisir le run | `ablation.py:35` | Active les features du run, puis lance le walk-forward |
| 2. Charger les données | `train_ppo.py:48` | Bougies M1, regroupées en bougies de décision |
| 3. Calculer les features | `features.py:174` | Calcule les colonnes, retire le début et les lignes incomplètes |
| 4. Découper en folds | `train_ppo.py:964`, `data_loader.py:394` | Met le holdout de côté, crée les fenêtres |
| 5. Boucle des folds | `train_ppo.py:998` | Un modèle neuf par fold |
| 6. Créer les environnements | `train_ppo.py:356` | 4 simulateurs en parallèle |
| 7. Créer PPO | `train_ppo.py:437` | Le réseau et ses réglages |
| 8. Apprendre | `train_ppo.py:466` | Boucle jouer / corriger |
| 9. Simuler chaque pas | `env_bracket.py:322` | Action, stop et objectif, récompense |
| 10. Noter les checkpoints | `train_ppo.py:225` | Note et garde la meilleure version |
| 11. Tester | `train_ppo.py:1020` | Évalue sur validation et test |
| 12. Résumer | `train_ppo.py:1047`, `:1088` | Écrit le CSV, applique le contrôle final |

### Étape 1 : choisir le run

`config.py` contient tous les réglages. `ablation.py` en change quelques-uns selon le run :

```python
# ablation.py:38-45 (extrait)
phl, pine, groups, ctx = RUNS[feat_set]
from config import CFG
if tf:
    CFG.decision_timeframe = tf
CFG.dukascopy_dir = Path(data_dir)
CFG.start_date = start
CFG.use_phl_features, CFG.use_pine_features, CFG.pine_groups = phl, pine, groups
```

Chaque run tourne dans son propre processus, pour que ses réglages ne touchent pas les autres.

### Étapes 2 et 3 : données et features

```python
# train_ppo.py:52-59
m1 = load_m1(CFG)
decision = resample_ohlcv(m1, CFG.pandas_tf)
feat, feature_cols = prepare_feature_frame(decision, warmup_bars=CFG.warmup_bars, ...)
```

- `m1` : les bougies d'une minute, gardées pour simuler le stop et l'objectif.
- `decision` : les bougies où l'agent décide.
- `feat` : le tableau de features. `feature_cols` : la liste des colonnes que l'agent verra.

### Étapes 4 et 5 : découpage et boucle

```python
# train_ppo.py:964-965
dev_end = int(len(feat) * (CFG.train_frac + CFG.val_frac))
dev_feat = feat.iloc[:dev_end]
```

Ces deux lignes mettent les derniers 10 % de côté, c'est le holdout. `make_sliding_folds` crée ensuite les fenêtres de 5 ans, 6 mois et 6 mois, et la boucle entraîne un modèle par fold :

```python
# train_ppo.py:998-1016
for k, (tr, va, te) in enumerate(folds, start=1):
    train(total_timesteps=total_timesteps, seed=seed, out_dir=fold_dir,
          eval_freq=eval_freq_k, ..., reveal_test=False, datasets=(m1, feature_cols, tr, va, te))
```

`reveal_test=False` : le test n'est pas utilisé pendant l'entraînement.

### Étape 6 : les environnements

```python
# train_ppo.py:373
train_env = VecNormalize(train_env_raw, norm_obs=True, norm_reward=True, clip_obs=10.0)
```

`VecNormalize` remet observations et récompenses à une échelle comparable, ce que les réseaux de neurones préfèrent. **Ses statistiques sont sauvegardées avec le modèle** : un modèle sans son fichier `_vecnorm.pkl` est inutilisable.

### Étape 7 : créer PPO

```python
# train_ppo.py:437-452
model = PPO("MlpPolicy", train_env, seed=seed,
            learning_rate=learning_rate, gamma=0.99, gae_lambda=0.95,
            clip_range=CFG.ppo_clip_range, ent_coef=CFG.ppo_ent_coef,
            n_steps=train_episode_steps, batch_size=batch_size,
            n_epochs=CFG.ppo_n_epochs, target_kl=CFG.ppo_target_kl, ...)
```

`MlpPolicy` est le réseau de neurones. Les réglages sont expliqués dans le premier guide, section 3.

### Étape 8 : la ligne qui entraîne

```python
# train_ppo.py:466
model.learn(total_timesteps=total_timesteps, callback=CallbackList([sync_cb, eval_cb]))
```

**C'est ici que tout l'apprentissage a lieu.** PPO appelle l'environnement des centaines de milliers de fois, et lance les évaluations `eval_cb` à intervalles réguliers.

### Étape 9 : un pas de simulation

```python
# env_bracket.py:322-345 (résumé)
def step(self, action):
    direction_raw, sl_idx, tp_idx = int(action[0]), int(action[1]), int(action[2])
    # ferme ou retourne la position si nécessaire, puis ouvre le trade
    self._simulate_m1_until_next_decision()   # stop et objectif, minute par minute
```

Puis la récompense :

```python
# env_bracket.py:364-367
reward = (self.equity - prev_equity) / reward_risk_unit
if self.position.direction != 0:
    reward += (unrealized / max(self.position.risk_cash, 1e-12)) * self.reward_mtm_weight
    reward -= self.holding_penalty
```

**Bon à savoir :** l'épisode ne s'arrête pas si le compte est ruiné. Le capital peut passer sous zéro, et le diviseur `reward_risk_unit` tombe alors à un tout petit nombre. C'est pourquoi on voit dans `all@M1` des rendements sous -100 % et une valeur absurde comme `val=-25420008195597.75`. Ce comportement est à corriger.

### Étape 10 : noter les checkpoints

```python
# train_ppo.py:230-236
train_r, train_dd, train_n = self._run_one_episode(self.train_eval_env)
val_r,   val_dd,   val_n   = self._run_one_episode(self.val_env)
q_train = train_r - self.dd_penalty * train_dd
q_val   = val_r   - self.dd_penalty * val_dd
score   = min(q_train, q_val)
```

Le score est la moins bonne des deux notes (6 mois d'entraînement récents et validation), pénalisée par la baisse de capital. Une version n'est retenue que si elle gagne sur les deux et fait au moins 5 trades (`train_ppo.py:241`).

**Si aucune version n'est retenue, le modèle de fin d'entraînement est utilisé.** C'est arrivé sur 3 folds de `base@M1` et sur les 5 folds de `all@M1`.

### Étapes 11 et 12 : test et résumé

```python
# train_ppo.py:1021-1022
val_rep = evaluate_on_split(model, vp, m1, feature_cols, va)
test_eq, test_trades, test_rep = _rollout_on_split(model, vp, m1, feature_cols, te)
```

C'est le seul moment où le test est utilisé. Les actions y sont déterministes : l'agent prend toujours sa préférée, sans hasard.

Enfin, le résumé est écrit dans `sliding_walk_forward_summary.csv`, et le contrôle final s'applique (`config.py:136-139`) : au moins 4 folds gagnants avec PF au-dessus de 1, aucun fold sous PF 0,9 et Sharpe moyen positif. En cas d'échec, `NO_DEPLOY.txt` est écrit.

## 2. Comment voir si le modèle apprend

### 2.1 Les valeurs affichées pendant l'entraînement

| Valeur | Ce qu'elle mesure | Ce qu'on veut voir |
|---|---|---|
| `ep_rew_mean` | Récompense moyenne par épisode | Monte. Sur les épisodes joués avec hasard |
| `ep_len_mean` | Longueur des épisodes | Environ 2 048 ici, constante. Rien à en tirer |
| `entropy_loss` | Part de hasard de la politique, avec un signe moins | Se rapproche de 0 lentement. **-3,58 = presque au hasard** |
| `approx_kl` | Taille du changement à chaque mise à jour | Ni nul, ni énorme |
| `clip_fraction` | Part des changements freinés par la limite de PPO | Pas toujours 0 |
| `explained_variance` | Capacité du critique à prévoir la récompense. 1 = parfait, 0 = rien | Monte au-dessus de 0 |
| `value_loss` | Erreur du critique | Baisse, sans explosion |
| `policy_gradient_loss` | Sens des corrections de l'acteur | Petite valeur variable. Ne montre pas à elle seule si ça apprend |
| `learning_rate` | Taille des corrections | Descend vers 0, c'est prévu ici |
| `fps` | Vitesse | Ne dit rien sur la qualité |

Pourquoi -3,58 : l'agent a 3 × 3 × 4 choix. Choisir au hasard total donne ln 3 + ln 3 + ln 4 = 3,58. C'est le maximum possible.

### 2.2 Les évaluations pendant l'entraînement

Chaque fold écrit `eval_logs/consistency_evals.csv` :

| Colonne | Sens |
|---|---|
| `timesteps` | Moment de la notation |
| `train_eval_r`, `val_r` | Récompense sans hasard, sur entraînement et validation |
| `train_dd_pct`, `val_dd_pct` | Baisse maximale de capital |
| `score` | La note |
| `gap` | Écart entraînement / validation |
| `eligible` | Cette version peut-elle être retenue ? |

Ce qu'on veut voir :
- `val_r` qui monte au fil du temps, pas seulement `train_eval_r`.
- Des lignes `eligible = True`, au moins dans plusieurs folds.
- `gap` qui ne se creuse pas.

Pour le lire :

```bash
column -s, -t ablation_colab_m1/base@M1/sliding/fold_5/eval_logs/consistency_evals.csv
```

### 2.3 Ce que disent nos journaux

| Run | Pas par fold | `entropy_loss` fin | `approx_kl` max | `clip_fraction` max | `ep_rew_mean` début → fin (fold 1) |
|---|---|---|---|---|---|
| `base` H1 | 150 000 | -3,58 | 0,0004 | 0,000 | -51,9 → -38,9 |
| `context` H1 | 150 000 | -3,58 | 0,0006 | 0,001 | -37,9 → -36,7 |
| `all` H1 | 150 000 | -3,58 | 0,0003 | 0,000 | -52,6 → -37,1 |
| `base@M15` | 150 000 | -3,58 | 0,0006 | 0,002 | -71,4 → -73,1 |
| `all@M15` | 150 000 | -3,58 | 0,0003 | 0,000 | -77,8 → -71,7 |
| `base@M5` | 150 000 | -3,56 | 0,0007 | 0,002 | -141 → -133 |
| `all@M5` | 150 000 | -3,58 | 0,0003 | 0,000 | -178 → -142 |
| `base@M1` | 500 000 | -2,70 | 0,0023 | 0,05 | -441 → -35 |
| `all@M1` | 500 000 | -2,90 | 0,0015 | 0,03 | -410 → -110 |

**Exemple 1 : non-apprentissage (H1, M15, M5).** L'entropie ne bouge pas. `approx_kl` reste environ 40 fois sous la limite `target_kl` de 0,025, donc la limite ne freine même pas. Le réseau a très peu changé.

Pourquoi : peu de pas, un taux d'apprentissage faible et décroissant, une forte prime à l'exploration (0,03). Ces réglages voulaient limiter le surapprentissage. À 150 000 pas, ils semblent freiner l'apprentissage lui-même. Le réglage par défaut de `train_ppo.py` est de 3 millions de pas, soit 20 fois plus.

**Exemple 2 : il apprend, mais pas à gagner (`base@M1`).** L'entropie baisse et `ep_rew_mean` passe de -441 à -35. Cela semble très bien, mais la récompense reste négative et les 5 folds de test perdent. Ce qui est probable : l'agent a surtout appris à moins trader pour perdre moins de frais. Moins perdre n'est pas encore gagner.

**Exemple 3 : une récompense positive n'est pas un compte gagnant (`base@M1`, fold 5).** La récompense sur validation monte jusqu'à +136 et 3 checkpoints sur 4 sont retenus. Pourtant, le rendement de validation du modèle retenu est de -31,25 %, et le test termine à -23,20 %. Une raison possible : la récompense se compte en R, et le R rapetisse quand le capital baisse. Compare donc toujours les rendements, pas seulement les récompenses.

**Exemple 4 : surapprentissage ou hasard ? (`context` H1, fold 1).**
```text
[   75,000]  train=  +7.16  val= -11.88
[  125,000]  train=  +7.61  val= -17.71
[  150,000]  train=  +6.04  val= -18.11
```
Train positif, validation négative : le signe classique du surapprentissage. Pourtant le test de ce fold fait +10,49 %. Comme l'agent a à peine appris, ce résultat vient probablement plus du hasard que d'une vraie règle.

**Exemple 5 : mauvais dès le départ (`all@M1`, fold 1).** Baisse de capital au-dessus de 90 % à chaque notation, aucun checkpoint retenu, test à -96,36 %. Inutile d'attendre la fin de la campagne pour le voir : c'était visible dans `consistency_evals.csv`.

## 3. Bon ou mauvais entraînement : les repères

Ce sont des repères pratiques, pas des lois. Ils varient selon les réglages et le marché.

### Pendant l'entraînement

| Indicateur | Bon | À surveiller | Mauvais |
|---|---|---|---|
| `entropy_loss` (max 3,58 ici) | Baisse lente, par exemple vers -2,5 à -1 | Baisse très rapide vers 0 | Reste à -3,58 |
| `approx_kl` | 0,002 à 0,02 | 0,0005 à 0,002, ou proche de 0,025 | Sous 0,0005 tout le long, ou au-dessus de 0,05 |
| `clip_fraction` | 0,05 à 0,3 | 0,01 à 0,05 | Toujours environ 0, ou au-dessus de 0,5 |
| `explained_variance` | Au-dessus de 0,3 et stable | 0 à 0,3 | Négative durablement |
| `value_loss` | Baisse puis se stabilise | Bruitée | Monte sans s'arrêter |
| `ep_rew_mean` | Monte et finit positive | Monte, reste négative | Plate ou en baisse |
| `eligible` | Dans la plupart des folds | Quelques folds | Aucun |
| Baisse maximale en validation | Sous 20 % | 20 à 50 % | Au-dessus de 50 % |

`approx_kl` et `clip_fraction` baissent naturellement en fin d'entraînement ici, car le taux d'apprentissage descend vers 0. Regarde le maximum et le milieu du run, pas seulement la fin.

### Sur le test

| Indicateur | Bon | À surveiller | Mauvais | Nos runs |
|---|---|---|---|---|
| Rendement moyen | Positif, nettement au-dessus de `base` | Autour de 0 | Négatif | H1 `context` +1,22 %, `base@M1` -37,55 % |
| Folds positifs | Presque tous | Plus de la moitié | Moins de la moitié | Au mieux 2 sur 3 (`fvg`), 0 sur 5 en M1 |
| PF | Au-dessus de 1,3 | 1,0 à 1,3 | Sous 1,0 | De 0,73 à 1,02 |
| Sharpe | Au-dessus de 1 | 0 à 1 | Négatif | `all@M1` -12,05 |
| R moyen | Au-dessus de 0,1 | 0 à 0,1 | Négatif | `base@M1` -0,113 |
| Trades par fold | Plusieurs centaines | 30 à 100 | Moins de 30, ou des milliers avec R négatif | `all@M1` jusqu'à 4 754 |
| Baisse maximale | Sous 20 % | 20 à 40 % | Au-dessus de 40 % | `all@M1` jusqu'à 98 % |
| Écart validation / test | Faible | Jusqu'à 10 points | Plus de 20 points | `base@M1` fold 3 : -6,01 / -55,15 |
| Écart entraînement / test | Train un peu meilleur | Train très au-dessus | Train positif, test très négatif | Voir exemple 4 |

### Les quatre cas à reconnaître

| Cas | Signes | Que faire |
|---|---|---|
| **N'apprend pas** | Entropie figée, KL et clip presque nuls | Plus de pas, moins d'exploration, taux d'apprentissage plus haut |
| **Apprend à ne pas perdre** | `ep_rew_mean` monte mais reste négative, moins de trades | Revoir les features, les coûts et la récompense |
| **Surapprend** | Train monte, validation et test mauvais | Moins de features, réseau plus petit, moins de pas |
| **Apprend vraiment** | Entropie baisse, validation et test positifs sur la plupart des folds, sur plusieurs graines | Passer au holdout, une seule fois |

**Attention :** avant de conclure qu'une feature est inutile, vérifie que le modèle a réellement appris. Comparer des modèles non entraînés revient à comparer du hasard.

## 4. Check-list

**Avant de lancer**
- [ ] Le nombre de features est le bon.
- [ ] Les données couvrent la période voulue.
- [ ] Les frais sont réalistes.
- [ ] Mêmes pas, folds, graine et machine que le run de comparaison.

**Pendant l'entraînement**
- [ ] `entropy_loss` s'éloigne de -3,58.
- [ ] `approx_kl` est au-dessus de 0,002 au milieu du run.
- [ ] `clip_fraction` n'est pas toujours à 0.
- [ ] `explained_variance` est positive.
- [ ] `ep_rew_mean` monte.
- [ ] Il y a des `eligible = True` dans `consistency_evals.csv`.
- [ ] Le capital n'est pas proche de la ruine en validation.

**Après l'entraînement**
- [ ] Le test gagne sur la plupart des folds.
- [ ] PF au-dessus de 1,0, et idéalement de 1,3.
- [ ] Sharpe et R moyen positifs, assez de trades.
- [ ] Le résultat bat `base` de plus que le bruit (plusieurs points sur un fold).
- [ ] Il tient avec au moins 3 graines.
- [ ] Pas de `NO_DEPLOY.txt`.

**Seulement ensuite**
- [ ] Holdout, une seule fois, avec `final_holdout_eval.py`.
- [ ] Compte de démonstration, jamais directement en réel.

## 5. Ce que ça implique pour la suite

1. **Refaire `base` en H1 avec un budget bien plus grand** (par exemple 1 à 3 millions de pas par fold), en regardant d'abord si l'entropie baisse.
2. **Relancer ensuite la comparaison des features** à ce budget, sur plusieurs graines. Les comparaisons actuelles à 150 000 pas ne sont pas fiables.
3. **Arrêter l'épisode quand le compte est ruiné,** pour éviter les valeurs absurdes.
4. **Sauvegarder le journal des trades de test,** pour mesurer vraiment la part des frais.
