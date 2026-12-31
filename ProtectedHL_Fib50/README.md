# Protected High/Low — ordre limite à 50 % de la jambe

Test de la stratégie bâtie sur l'indicateur Pine « Protected Highs & Lows » (pivots 5/5,
règle 1 m sur la bougie du swing). Données : XAUUSD M1 Dukascopy (prix mid) téléchargées par
`pine indicateurs/backtest/download_dukascopy.py`.

## Règles

1. **Indicateur** (`protected_hl.py`) : port fidèle du script Pine. Chaque niveau tracé (création,
   inversion de tendance, décalage) devient un événement.
2. **Ordre** (`strategy.py`) : à la clôture de la bougie qui pose un **PL**, ordre d'**achat limite** à
   50 % de la jambe PL → plus haut atteint depuis la bougie du PL. Sur un **PH**, **vente limite** à 50 %
   de la jambe PH → plus bas.
3. **Déplacement** : tant que l'ordre n'est pas touché, chaque nouveau plus haut (plus bas en vente),
   constaté à la clôture d'une bougie, agrandit la jambe et décale l'entrée et le TP. Le SL reste au PL/PH.
4. **SL** au PL/PH (`sl_buffer_atr` ajoute une marge). **TP** = entrée ± `tp_r` × risque.
5. **Remplacement** : un nouveau PL/PH remplace l'ordre en attente (même sens après un décalage,
   sens opposé après une inversion). Une seule position à la fois ; les niveaux posés pendant une
   position sont ignorés.
6. **Exécution sur le M1** : l'ordre est touché quand le M1 traverse l'entrée (au prix d'ouverture en
   cas de gap). Sur la minute de l'exécution, seul le SL est vérifié ; ensuite, si SL et TP sont
   touchés dans la même minute, le SL passe en premier.
7. **Variante entrée directe** (`entry_mode = "market"`) : pas d'ordre limite. On entre au marché à
   l'ouverture de la première minute après la clôture de la bougie qui confirme le PL/PH, avec le même SL
   et un TP en R. Le trade est sauté si cette ouverture est déjà au-delà du SL. `backtest.py` compare les deux
   modes (`entry_modes`).
8. **Variante SL bougie de confirmation** (`sl_mode = "confirm_candle"`) : SL au plus bas (achat) / plus
   haut (vente) de la bougie qui a confirmé le PL/PH, au lieu du PL/PH. En mode limite 50 %, l'ordre est
   sauté si l'entrée tombe au-delà de ce SL. `backtest.py` compare aussi les deux SL (`sl_modes`).
9. **Coûts** : spread 1 bp + slippage 0,1 bp par côté, déduits en R.

## Fichiers

| Fichier | Rôle |
|---|---|
| `config.py` | Tous les paramètres : données, timeframe (15 min), pivots, `entry_fib`, `tp_r`, `tp_r_grid`, coûts. |
| `data.py` | Lecture des CSV M1, bougies du timeframe, ordre intrabar (plus haut après plus bas) tiré du M1. |
| `protected_hl.py` | Port Python de l'indicateur Pine. |
| `strategy.py` | Ordres 50 %, déplacements, simulation M1, statistiques en R. |
| `backtest.py` | Lance tout et compare les TP de `tp_r_grid` → `outputs/`. |
| `visualize_orders.ipynb` | Graphiques : PH/PL, ordres qui se déplacent, Fibonacci, SL/TP, exemples gagnants/perdants. |

## Utilisation

Env conda `rl_part2` (voir `../setup_envs.sh`) : il contient pandas, matplotlib et jupyter.

```bash
conda activate rl_part2
python backtest.py                  # limite 50 % vs direct, TP 1R / 1,5R, tout l'historique
jupyter notebook visualize_orders.ipynb
```

Pour tester d'autres TP : modifier `tp_r_grid` (ou `tp_r`) dans `config.py`. Dans le notebook,
`ENTRY_MODE = "market"` affiche les trades de l'entrée directe.

## Différences possibles avec TradingView

- `ta.pivothigh` : le pivot doit être strictement au-dessus des bougies de gauche et ≥ celles de droite.
  En cas d'égalité, TradingView peut trancher autrement.
- Les bougies sont construites en UTC à partir du M1 Dukascopy ; un graphique TradingView sur un autre
  flux ou fuseau peut placer les bougies (donc les pivots) différemment.

## Recherche d'une entrée gagnante (`search_entries.py`, 2026-10-30)

1 080 combinaisons sur XAUUSD M15 (entrée marché / limite à 38,2-78,6 %, TP 1-3R, cause flip/ratchet,
tendance H4, session, risque minimal). **Classement sur 2012-2019 uniquement**, lecture ensuite sur
2020 → fév. 2023 (jamais utilisé pour choisir). Résultats complets : `search_entries_15m.csv`.

Famille qui tient sur les deux périodes : **ordre limite profond (75-78,6 %), inversions (flip) seulement,
TP 2-3R**, SL au PL/PH.

| Candidat (M15, net de coûts) | Trades | R moyen | Total | Années positives |
|---|---|---|---|---|
| A : 78,6 % · flip · TP 2R | 754 | +0,10 | +75 R | 9 / 12 |
| B : A + sens de la tendance H4 | 346 | +0,17 | +58 R | 10 / 12 |

Limites (`robustness_check.py`) : avantage faible (t ≈ 2) après 1 080 essais ; disparaît avec des coûts
×2 ; ne se transpose ni en 5 min ni en 1 h ; s'effondre au-delà de 82 %. À traiter comme une piste,
pas comme un avantage prouvé.

    python search_entries.py _cache/xau_m1.npz          # grille M15 (≈ 6 min sur 4 cœurs)
    python robustness_check.py _cache/xau_m1.npz        # années, voisins, coûts, 5 min / 1 h

`executions.ipynb` affiche par défaut les trades du candidat B (filtres CAUSE / HTF / SESSION en tête).

## Tendance 15 min + entrée en petit timeframe (`mtf_entries.py`, `mtf_search.py`)

Biais = tendance PH/PL en 15 min. Déclencheurs dans ce sens en 5 / 3 / 2 / 1 min : **iFVG** (FVG contraire
invalidé par une clôture → marché, SL à l'extrême depuis le FVG), **FVG** (limite au milieu d'un FVG dans
le sens, SL à la 1re bougie, expiration 12 bougies), **CHoCH** (inversion PH/PL du petit timeframe → marché,
SL au nouveau niveau). TP 1 / 1,5 / 2 / 3R, risque minimal 0 / 5 / 10 bp. 144 combinaisons,
résultats dans `mtf_search_results.csv`.

Résultat : **aucune combinaison positive sur 2012-2019 une fois les coûts déduits**. L'iFVG est le seul
déclencheur légèrement positif avant coûts (+0,03 à +0,05 R en 5 et 3 min), mais ses stops courts
(≈ 2,5 $) font que le spread coûte plus que cet avantage.

    python mtf_search.py _cache/xau_m1.npz        # ≈ 3 min sur 4 cœurs

## Autres familles (`strategy_lab.py`)

Même protocole. Résultats : `lab_orb_results.csv`, `lab_b_ifvg_results.csv`.

- **B + confirmation iFVG 5 min** (zone 61,8 %, SL au PL/PH 15 min) : ≈ 0 R / trade, moins bon que B seul.
- **Cassure du range d'ouverture** (Asie / Londres / NY × 15-60 min × SL × TP × filtre tendance, 288 variantes) :
  seule **Londres** fonctionne, avec un filtre de tendance. Meilleure variante qui tient sur les deux périodes :
  range 07:00-07:30 UTC, entrée à la 1re clôture M1 au-delà (avant 10:00), SL à l'autre borne, TP 3R ou sortie
  à 15:00, seulement dans le sens de la tendance journalière (clôture de la veille vs moyenne 20 jours).
  1 406 trades, +0,12 R / trade (t ≈ 2,8), 8 années positives sur 12, mais l'essentiel vient de 2013, 2015 et 2018 ;
  ≈ 0 depuis 2021 ; +0,05 R avec des coûts ×2. Asie et New York : négatifs.

    python strategy_lab.py _cache/xau_m1.npz      # ≈ 1-2 min sur 4 cœurs

## Stratégies à positions longues et portefeuille (`lab_familles.py`, 2026-10-31)

679 variantes sur XAUUSD H1 (momentum journalier 5-200 j, croisements de moyennes, fenêtres horaires
long/short, RSI 2-5 avec ou sans tendance, Donchian H4). Même protocole (classement 2012-2019).
Résultats : `lab_familles_results.csv`.

- **Aucune** variante n'a un Sharpe > 0,6 sur 2012-2019, et aucune n'a plus de 61 % de mois positifs.
- Les fenêtres horaires et le RSI qui gagnent en 2012-2019 perdent en 2020-2023 (sur-ajustement).
- Momentum 60 jours : Sharpe 0,5 sur les deux périodes, mais ses voisins 50 et 70 jours sont à ≈ 0, donc c'est un pic isolé.
  La moyenne des momentums 20-120 jours est à peine positive (Sharpe ≈ 0,15).

Portefeuille B + ORB Londres (0,5 % de risque par trade), `portefeuille_mensuel.csv` :
10 années positives sur 12 (2014 : −2,7 %, 2016 : −3,2 %), **55 % de mois positifs**, pire mois −6,4 %,
jusqu'à 6 mois négatifs d'affilée. Ajouter le momentum n'améliore pas le pourcentage de mois positifs.

## Autres instruments (2026-10-31)

Données locales disponibles : ES et NQ (CFD Dukascopy, 2020-01 → 2026-10), BTCUSDT (2023-09 → 2026-10).
Le téléchargement Dukascopy d'autres marchés (DAX, Forex…) est bloqué depuis l'environnement de test.
Les `_cache/*_m1.npz` sont construits depuis `pine indicateurs/backtest/data/<MARCHÉ>/1m/`.
Classement 2020-2023, lecture 2024 → oct. 2026 (BTC : coupure mars 2025, coût 5 bp par côté).

- `lab_familles.py` sur chaque marché (`lab_familles_{es,nq,btc}.csv`) : sur ES et NQ, la seule famille stable est le
  **momentum long seulement** (long quand le prix est au-dessus de son niveau d'il y a N jours, sinon à plat) :
  elle marche pour tous les N de 10 à 200 jours. Elle bat à peine l'achat-conservation mais divise le pire mois par deux.
  Sur BTC, rien ne tient après mars 2025.
- `orb_indices.py` (`orb_idx_results.csv`, 144 variantes) : **ORB New York sur ES, range 09:30-09:45 ET, achats seulement,
  SL à l'autre borne, TP 3R ou sortie 15:55 ET** : +0,16 R (2020-2023), +0,07 R (2024-2026), **7 années positives sur 7**
  (y compris 2022), 65 % de mois positifs, pire mois −3,4 % à 0,5 % de risque. Même règle sur NQ : +0,10 / +0,06 R, 6 / 7.

`portefeuille_multi_mensuel.csv` : résultat mensuel de chaque jambe (% du compte). Combiner ORB ES + NQ + tendances
monte à 22 %/an mais n'améliore pas le pourcentage de mois positifs (65 %) et perd en 2022 (−12,5 %).

### ORB + confirmations (`orb_confirm.py`, `orb_confirm_results.csv`)

Sur ES et NQ, 528 variantes : **continuation** (après la cassure, on attend un iFVG 1 / 2 / 5 min ou un MSS 2 / 5 min
dans le sens de la cassure, ≤ 60 min) et **inversion** (la cassure échoue : une clôture M1 revient dans le range,
puis iFVG / MSS dans l'autre sens avant 12:00 → trade dans le sens opposé). SL au range / extrême de la fausse
cassure, ou au SL du signal. TP 1 / 2 / 3R ou sortie 15:55.

Résultat : **aucune confirmation n'améliore l'ORB simple**. Variante médiane : −0,03 à −0,08 R (continuation),
−0,06 à −0,10 R (inversion). Seules ~10 % des variantes sont positives sur les deux périodes, sans cohérence entre ES et NQ.
La meilleure (ES, iFVG 1 min, SL du signal, sortie 15:55 sans TP) dépend de quelques gros gains sur des stops minuscules :
elle est négative avec tout TP fixe et ne marche pas sur NQ.

## L'indicateur sur ES, NQ et BTC (2026-10-31)

Même grille M15 que l'or (`search_entries.py`, avec une session 13-20 h UTC en plus → 1 620 variantes) et
mêmes entrées petit timeframe (`mtf_search.py`). Classement 2020-2023 (BTC : jusqu'à fév. 2025, spread 10 bp),
lecture ensuite. Variables d'environnement : `PHL_SPLIT`, `PHL_SPREAD`. Résultats : `search_se_*.csv`, `search_mtf_*.csv`.

| Marché | Variantes positives 1re période | Positives sur les deux | Top 20 → 2e période (médiane) |
|---|---|---|---|
| ES | 53 % | 9 % | −0,09 R |
| NQ | 46 % | 7 % | −0,08 R |
| BTC | 17 % | 4 % | −0,10 R |

Le candidat B de l'or (78,6 %, flip, H4 dans le sens, TP 2R) est négatif sur ES, NQ et BTC.
Entrées iFVG / FVG / MSS dans la tendance 15 min : 0 % (ES) et 2 % (NQ) des variantes positives sur les deux périodes ;
seul MSS 5 min TP 3R sur NQ (+0,15 puis +0,07 R) passe, mais il est négatif sur ES.
Conclusion : l'indicateur ne donne pas d'avantage qui se transpose d'un marché à l'autre.
