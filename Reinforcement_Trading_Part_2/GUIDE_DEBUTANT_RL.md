# L'entraînement par renforcement expliqué aux débutants

Ce guide explique ce qu'est l'apprentissage par renforcement (*reinforcement learning*, RL), puis comment il est utilisé dans ce projet pour trader l'or (XAUUSD). Aucune connaissance en intelligence artificielle n'est nécessaire.

Pour les commandes à taper, voir [COMMANDES.md](COMMANDES.md). Pour la marche à suivre du projet, voir [GUIDE.md](GUIDE.md). Pour le code et les valeurs à surveiller, voir [GUIDE_CODE_ENTRAINEMENT.md](GUIDE_CODE_ENTRAINEMENT.md).

## 1. L'idée en une image

Imagine que tu apprends à un chien à s'asseoir. Tu ne lui expliques pas la théorie. Il essaie des choses, et quand il fait la bonne, il reçoit une friandise. À force de répétitions, il comprend ce qui rapporte.

Le RL fonctionne pareil :

```text
        observation : ce que l'agent voit
   ┌──────────────────────────────────────┐
   │                                      ▼
Environnement                          Agent
   ▲                                      │
   └──────────────────────────────────────┘
        action : ce que l'agent décide

   L'environnement renvoie aussi une récompense : bien ou mal joué ?
```

Cette boucle se répète des centaines de milliers de fois. L'agent commence presque au hasard, puis il renforce peu à peu les décisions qui ont rapporté.

**La différence avec l'apprentissage classique :** on ne donne jamais à l'agent la bonne réponse. On lui donne seulement un score après coup, et il doit trouver lui-même quelle décision l'a causé. C'est plus difficile, surtout quand le résultat arrive longtemps après la décision.

## 2. Le vocabulaire, appliqué à notre projet

| Terme | Sens général | Dans ce projet |
|---|---|---|
| **Agent** | Celui qui décide | Un petit réseau de neurones, entraîné avec PPO |
| **Environnement** | Le monde où il agit | Un simulateur de marché (`env_bracket.py`) qui rejoue l'historique de l'or |
| **Observation** | Ce que l'agent voit | Les features de la bougie + l'état de sa position |
| **Action** | Ce qu'il décide | Direction, taille du stop, objectif |
| **Récompense** | Son score à chaque pas | Le gain ou la perte, en unités de risque |
| **Pas** (*step*) | Un tour de boucle | Une bougie de décision |
| **Épisode** | Une partie complète | 2 048 bougies à partir d'un point de départ aléatoire |
| **Politique** (*policy*) | Sa façon de décider | Le réseau de neurones lui-même |

### L'observation : ce que l'agent voit

À chaque bougie, l'agent reçoit une simple liste de nombres :

- **Les features de marché** (25 à 77 selon le run) : tendance, volatilité, forme de la bougie, heure, etc.
- **L'état de sa position** (6 nombres) : direction, gain latent, durée du trade, distance au stop et à l'objectif, objectif visé.

Il ne voit pas le graphique. Il ne connaît ni le mot « or », ni ce qu'est un stop : il ne voit que des nombres et apprend ce qui rapporte.

Les features sont divisées par l'ATR (la taille moyenne des bougies) ou par le prix. Sans cela, un mouvement de 10 $ n'aurait pas le même sens quand l'or vaut 1 200 $ et quand il vaut 2 000 $.

**Règle absolue :** une feature ne doit jamais contenir d'information du futur. Sinon, l'agent « triche », les résultats paraissent excellents, et il échoue en réel. C'est ce qu'on appelle une fuite d'information. `leakage_checks.py` sert à la détecter.

### L'action : ce que l'agent décide

À chaque bougie, il fait trois choix :

| Choix | Options |
|---|---|
| Direction | Rester à plat, acheter ou vendre |
| Stop | 1, 1,5 ou 2 ATR |
| Objectif | 1, 1,5, 2 ou 3 R |

Cela fait 36 combinaisons. **R** est l'unité de risque : perdre 1 R veut dire que le stop a été touché. Un objectif de 2 R vise à gagner deux fois ce qu'on risque.

L'agent ne choisit pas la taille de la position : chaque trade risque 0,5 % du compte. Une perte de 1 R coûte donc environ 0,5 % du compte.

### La récompense : ce que l'agent cherche à maximiser

À chaque pas :

```text
récompense = gain ou perte réalisé, en R
           + 1 % du gain latent, en R
           - une petite pénalité si une position est ouverte
```

La récompense oriente tout l'apprentissage. Si elle est mal pensée, l'agent optimise la mauvaise chose. Les frais sont déduits du gain : c'est ce qui lui apprend qu'un trade a un coût.

### La simulation : le plus réaliste possible

- La décision se prend à la clôture de la bougie de décision.
- Le stop et l'objectif sont vérifiés sur les bougies d'une minute.
- Si les deux sont touchés dans la même minute, on suppose que le stop passe en premier, par prudence.
- Spread (1 point de base), slippage (0,1 de chaque côté) et commission sont déduits.

## 3. Comment l'agent apprend : PPO

PPO (*Proximal Policy Optimization*) est l'algorithme utilisé. Il vient de la bibliothèque `stable-baselines3`. Voici sa logique, sans mathématiques.

**L'agent a deux parties :**
- **L'acteur** choisit l'action, avec une part de hasard.
- **Le critique** estime à quel point la situation actuelle est bonne.

**Le cycle :**

1. **Jouer.** L'agent joue avec sa politique actuelle et note tout. Dans nos runs, 4 environnements jouent en parallèle pendant 2 048 pas, soit 8 192 situations.
2. **Comparer.** Pour chaque action, on compare ce qu'elle a rapporté à ce que le critique attendait. Mieux que prévu : on renforce cette action. Moins bien : on l'affaiblit.
3. **Corriger, mais peu.** On ajuste le réseau par petits lots de 256 situations, en 5 passages. C'est le « proximal » de PPO : on interdit de trop changer d'un coup, car un grand changement peut tout casser.
4. **Recommencer** avec la nouvelle politique, en jetant les anciennes données.

**Les réglages principaux**, dans `config.py` :

| Réglage | Valeur | Ce que ça fait |
|---|---|---|
| `ppo_learning_rate` | 0,00006, décroissant | Taille de chaque correction. Trop grand : instable. Trop petit : apprend lentement |
| `ppo_ent_coef` | 0,03 | Pousse à explorer. Plus haut : plus de hasard |
| `ppo_n_epochs` | 5 | Passages sur les mêmes données |
| `ppo_clip_range` | 0,1 | Limite le changement à chaque mise à jour |
| `ppo_target_kl` | 0,025 | Arrête la mise à jour si la politique bouge trop |
| `ppo_net_arch` | 128, 64 | Taille du réseau. Petit, pour limiter le par-cœur |
| `gamma` (dans `train_ppo.py`) | 0,99 | Importance du futur par rapport au présent |

**Exploration et exploitation.** C'est le dilemme central du RL : refaire ce qui marche déjà, ou essayer autre chose qui marchera peut-être mieux ? Au début l'agent explore beaucoup, et de moins en moins ensuite.

## 4. Le grand danger : le surapprentissage

Le surapprentissage, c'est apprendre l'histoire par cœur au lieu d'une vraie règle. L'élève qui connaît les corrigés par cœur a 20/20 sur ces exercices et échoue à l'examen.

En trading, le danger est énorme : le signal est faible, le bruit est immense, et un réseau de neurones trouve toujours des motifs dans le bruit.

**Exemple réel de ce projet, au premier run `context` en H1 :** sur le fold 1, la validation donne -11,17 % et le test +10,49 %. Sur le fold 3, -14,38 % et -4,80 %. Une validation médiocre peut précéder un bon test, et l'inverse : un seul chiffre ne prouve rien.

**La défense : séparer les données** (section suivante).

## 5. Découper le temps : entraînement, validation, test

| Partie | Rôle | Analogie |
|---|---|---|
| **Entraînement** | L'agent apprend | Les exercices |
| **Validation** | On choisit la meilleure version | Le contrôle blanc |
| **Test** | On mesure le résultat honnête | L'examen |

L'ordre du temps doit être respecté : on s'entraîne toujours sur le passé et on teste sur le futur. Mélanger les dates serait tricher.

### Le walk-forward glissant

Tester sur une seule période peut donner un résultat dû à la chance. On répète donc l'exercice, chaque répétition étant un **fold** :

```text
Fold 1 : [ entraînement 5 ans ][ val 6 mois ][ TEST 6 mois ]
Fold 2 :      [ entraînement 5 ans ][ val 6 mois ][ TEST 6 mois ]
Fold 3 :           [ entraînement 5 ans ][ val 6 mois ][ TEST 6 mois ]
```

Chaque fold entraîne un nouveau modèle depuis zéro. On obtient plusieurs examens indépendants, sur des périodes de marché différentes.

### Le holdout : l'examen final

Les derniers 10 % des données ne sont utilisés par aucun fold. Ils ne servent qu'une seule fois, à la toute fin, avec `final_holdout_eval.py`. Si on modifie quelque chose après l'avoir regardé, il n'est plus indépendant.

### Choisir le bon modèle pendant l'entraînement

Le modèle final n'est pas forcément le meilleur : il peut se dégrader en fin d'entraînement. Le programme note donc régulièrement des versions (les checkpoints) sur l'entraînement et la validation, en pénalisant les grosses baisses de capital. Il garde la meilleure, à condition qu'elle gagne sur les deux et fasse au moins 5 trades.

## 6. Le déroulement complet d'un run

Quand tu lances `ablation.py`, voici ce qui se passe :

1. **Charger** les bougies d'une minute.
2. **Regrouper** en bougies de décision (H1, M15, M5, M1).
3. **Calculer** les features.
4. **Découper** en folds.
5. **Pour chaque fold :**
   - créer un agent neuf ;
   - l'entraîner pendant le nombre de pas demandé ;
   - le noter régulièrement sur l'entraînement et la validation, et garder la meilleure version ;
   - évaluer cette version sur la validation, puis sur le test.
6. **Écrire le résumé.**

La graine (*seed*, ici 42) fixe le hasard pour qu'un même run redonne les mêmes résultats sur une même machine.

### Lire ce qui s'affiche pendant l'entraînement

```text
| rollout/           |          |
|    ep_len_mean     | 2.05e+03 |   longueur moyenne d'un épisode
|    ep_rew_mean     | -37.9    |   récompense moyenne par épisode
| time/              |          |
|    fps             | 865      |   pas simulés par seconde
|    total_timesteps | 106496   |   pas effectués au total
```

**`ep_rew_mean`** doit en principe monter. Mais une valeur qui monte ne prouve rien tant que le test n'a pas confirmé.

```text
[   75,000]  train=  +7.16/dd 8.6%  val= -11.88/dd 9.5%  score=  -19.51  (ineligible)
```

C'est une notation de checkpoint : récompense et baisse maximale (`dd`) sur l'entraînement et la validation. `(ineligible)` veut dire que cette version ne peut pas être retenue, ici parce que la validation est négative.

**Quand la récompense d'entraînement monte et que celle de validation reste mauvaise, c'est du surapprentissage.**

### Combien de pas faut-il ?

Il n'y a pas de bonne réponse universelle. Le nombre de pas par rapport à la quantité de données compte :

| Échelle | Barres d'entraînement par fold | Pas par fold dans nos runs | Passages sur les données |
|---|---|---|---|
| H1 | environ 29 000 | 150 000 | environ 5 |
| M15 | environ 118 000 | 150 000 | environ 1,3 |
| M5 | environ 356 000 | 150 000 | moins de 0,5 |
| M1 | environ 1 770 000 | 500 000 | moins de 0,3 |

Sur les petites échelles, l'agent n'a donc pas vu toutes les données. C'est une limite de nos essais.

## 7. Lire et juger les résultats

| Mesure | Sens | Repère |
|---|---|---|
| **Rendement test** | Gain ou perte sur la période de test | Le chiffre principal |
| **Profit factor (PF)** | Gains totaux / pertes totales | Au-dessus de 1, on gagne. 1,3 serait déjà solide |
| **Sharpe** | Rendement rapporté aux variations | Positif au minimum. Au-dessus de 1, c'est bon |
| **Baisse maximale** (*drawdown*) | La pire chute depuis un sommet | Plus c'est bas, mieux c'est |
| **R moyen** | Gain moyen par trade | Doit rester positif après les frais |
| **Nombre de trades** | Quantité de décisions | Trop peu : résultat dû au hasard |

**Comment juger, dans l'ordre :**
1. Ne regarde que le **test**, jamais les résultats d'entraînement.
2. Gagne-t-il sur **la plupart des folds** ? Une moyenne positive due à un seul fold ne vaut rien.
3. Fait-il mieux que **`base`**, la référence, sur la même machine ?
4. Le résultat tient-il avec **plusieurs graines** ? Une seule peut être de la chance.

## 8. Ce qu'on a appris dans ce projet

Ces résultats sont un bon exemple de ce qu'il faut savoir lire.

**La base, selon l'échelle :**

| Échelle | Test moyen | Folds gagnants |
|---|---|---|
| H1 | -5,02 % | 1 sur 3 |
| M15 | -25,62 % | 0 sur 5 |
| M1 (500 000 pas) | -37,55 % | 0 sur 5 |
| M5 | -46,21 % | 0 sur 5 |

**Attention avant de lire ces leçons :** les journaux montrent que les runs à 150 000 pas (H1, M15, M5) ont très peu appris. Leurs comparaisons sont donc moins fiables qu'il n'y paraît. Voir [GUIDE_CODE_ENTRAINEMENT.md](GUIDE_CODE_ENTRAINEMENT.md), section 2.3.

**Quatre leçons :**

1. **Plus de features ne veut pas dire mieux.** `all` (77 features) fait moins bien que `base` (25) à toutes les échelles. En M1 : -92,73 % contre -37,55 %. Plus d'entrées donnent plus de façons de surapprendre.

2. **Les frais tuent les petites échelles.** Les bougies sont plus petites, donc les stops aussi, alors que les frais restent les mêmes. Un trade coûte environ 0,04 R en H1 et environ 0,16 R en M5 (estimation). En M5, ces frais dépassent la perte moyenne : sans eux, le résultat serait légèrement positif.

3. **Un résultat isolé ne prouve rien.** `context` en H1 affiche +1,22 %, mais tout vient d'un seul fold : +10,49 / -2,02 / -4,80.

4. **Le bruit est immense.** Sur le même code et les mêmes données, un run peut varier selon la machine : jusqu'à 6,68 points sur un fold en H1, et près de 20 points sur un fold de `base@M1`. Toute différence plus petite que ça n'est pas fiable.

**Conclusion à ce jour :** aucune configuration n'a montré de gain robuste. C'est un résultat normal et utile : la plupart des idées de trading échouent quand on les teste honnêtement. Mieux vaut l'apprendre ici qu'avec de l'argent réel.

## 9. Les erreurs classiques

| Erreur | Conséquence | Comment l'éviter |
|---|---|---|
| Features qui voient le futur | Résultats magnifiques et faux | `leakage_checks.py`, méfiance si c'est trop beau |
| Juger sur l'entraînement | Illusion de gain | Ne regarder que le test |
| Retester jusqu'à ce que ça marche | Tu finis par trouver de la chance | Noter le nombre d'essais, garder le holdout intact |
| Une seule graine | Chance prise pour du talent | Plusieurs graines avant de conclure |
| Oublier les frais | Stratégie gagnante sur le papier seulement | Frais réalistes dès le début |
| Comparer entre machines | Écart dû au matériel | Comparer sur la même machine |
| Budgets différents | Comparaison faussée | Mêmes pas et mêmes folds, comme le permet `ablation.py` |
| Passer en réel trop vite | Perte d'argent | Holdout, puis compte de démonstration |

## 10. Par où commencer, pas à pas

Depuis le dossier du projet, avec l'environnement activé :

```bash
conda activate rl_part2
```

**Étape 1 : un run très court, pour voir la boucle tourner.** Il entraîne `base` en H1 et ne prouve rien par lui-même :

```bash
python ablation.py "/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m" 20000 2014-01-01 base
```

Attention : le résultat s'écrit dans `ablation/base/`. Si ce dossier contient déjà un résumé, le run sera sauté. Pour ne rien mélanger, renomme d'abord le dossier `ablation/` existant, ou travaille sur une copie du projet.

**Étape 2 : observer.** Regarde `ep_rew_mean`, puis ouvre `ablation/base/sliding_walk_forward_summary.csv`.

**Étape 3 : comparer deux runs.** Lance `base`, puis `base` avec une feature en plus, comme `fvg`, avec le même budget, et compare le test.

**Étape 4 : tester une seule idée à la fois.** Si tu changes deux choses en même temps, tu ne sauras pas laquelle a compté.

**Étape 5 : changer la graine.** Dans `train_sliding_walk_forward`, `seed` vaut 42 par défaut. Le même run avec une autre graine montre combien de chance contient ton résultat.

Le Mac n'a pas besoin de GPU pour ce projet : le réseau est petit, et c'est la simulation qui prend le plus de temps.

## 11. Petit lexique

| Mot | Sens |
|---|---|
| **ATR** | Taille moyenne des bougies récentes, mesure de la volatilité |
| **Checkpoint** | Version sauvegardée du modèle en cours d'entraînement |
| **Drawdown** | Chute du capital depuis son dernier sommet |
| **Feature** | Un nombre donné à l'agent pour décrire le marché |
| **Fold** | Une répétition entraînement + validation + test |
| **Hors échantillon** | Sur des données jamais vues à l'entraînement |
| **Point de base (bp)** | 0,01 % du prix |
| **PPO** | L'algorithme d'apprentissage utilisé |
| **R** | Unité de risque d'un trade |
| **Réseau de neurones** | Fonction ajustable qui transforme l'observation en action |
| **Rollout** | Une série de pas jouée avant une mise à jour |
| **Slippage** | Écart entre le prix voulu et le prix obtenu |
| **Spread** | Écart entre le prix d'achat et le prix de vente |
| **Timeframe** | Durée d'une bougie : M1 = 1 minute, H1 = 1 heure |
| **VecNormalize** | Mise à l'échelle automatique des observations, sauvegardée avec le modèle |
