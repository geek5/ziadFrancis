# Prompt — nouvelle session : boîtes FVG qui s'arrêtent sur les bougies

Tu reprends le projet **SmartMoney Lab** (`/Users/abdallah/www/ziadFrancis`). Lis ce prompt en entier
avant de toucher au code, puis fais la modification décrite en bas.

---

## 1. Le projet en deux minutes

Plateforme perso de trading (données MNQ/MES, indicateurs, stratégies, backtester, Trade Explorer, Viewer).

- **Backend** : Python 3 + FastAPI, dans `backend/`
  - `backend/data/` — chargement des données (parquet, resampling, timeframes custom `<n><s|m|h|D|W>`)
  - `backend/indicators/` — indicateurs (`base.py`, `market_structure.py`, `fvg.py`, `sessions.py`,
    `swings.py`, `order_blocks.py`, `volume_imbalance.py`, `premium_discount.py`, `liquidity.py`,
    `momentum.py`, `bigbeluga.py`, `registry.py`, `service.py`)
  - `backend/strategies/` — stratégies (`base.py` = `StrategyContext`, puis
    `session_liquidity_choch*.py`, `structure_breakout.py`, …)
  - `backend/execution/` — moteur d'ordres (`engine.py`, `models.py`, `config.py`) : frais, slippage,
    positions multiples, `ctx.buy/sell/modify_stops`
  - `backend/backtesting/engine.py` — boucle de backtest (indicateurs → fills → stratégie → events)
  - `backend/optimization/optimizer.py` — grid search, IS/OOS, walk-forward, Monte Carlo
  - `backend/results/` — `manager.py` (stockage des runs), `statistics.py` (métriques)
  - `backend/api/` — `main.py` + `routes_*.py` (backtests, data, indicators, optimizations, replay…)
- **Frontend** : Next.js/React + TypeScript, dans `frontend/`
  - `components/chart/ChartCanvas.tsx`, `frontend/renderers/overlay.ts` (rendu des *visuals* :
    rectangle, horizontalLine, marker, label, sessionBox…), `components/chart/ChartOptions.tsx`,
    `components/trades/TradeExplorer.tsx`, `app/trades/page.tsx`, `app/backtests/page.tsx`
- **Tests** : `backend/tests/` (pytest), environ 152 tests, tous verts aujourd'hui.

### Commandes utiles

```bash
cd /Users/abdallah/www/ziadFrancis
PYTHONPATH=$PWD /Users/abdallah/miniconda3/bin/python3 -m pytest -q          # tests backend
(cd frontend && npx tsc --noEmit)                                            # typage frontend
/Users/abdallah/miniconda3/bin/uvicorn backend.api.main:app --port 8000       # API (port 8000)
(cd frontend && npm run dev)                                                  # UI (port 3100)
```

Backtest incrémental via API : `POST /api/backtests` → `GET /api/backtests/{id}` (résultats dans
`results/<id>/result.json`, `trades.json`, `logs.json`, `visuals.json`).

### Conventions du projet (à respecter absolument)

- **Pas de look-ahead, pas de repaint** : une valeur n'est publiée qu'à la clôture de la bougie qui la
  confirme (`available_at`), jamais avant.
- On **édite par petits changements ciblés**, on ne réécrit jamais un fichier entier.
- Les *visuals* sont des dicts produits par l'indicateur (`self.make_visual(...)` / `self.put_visual(...)`)
  avec `start`, `end`, `available_at`, `extendRight`, `style`, `label`. Le rendu est fait par
  `frontend/renderers/overlay.ts` (`drawBox` pour `rectangle`/`sessionBox`).
- Les indicateurs sont ré-initialisés après `strategy.initialize` (params poussés dans l'indicateur).
- Ne jamais écraser / supprimer les backtests existants.

### État actuel (pour situer, rien à refaire)

- Stratégie de référence = config C figée : `session_liquidity_choch_candle` (v1.1.0) —
  `swing_length 2`, `sl_buffer_ticks 0`, `max_trades_per_day 1`, `session_closes ["09:30","09:45","10:00"]`.
  Backtest 3 ans MNQ 1m : 537 trades, +4 261,47 $, PF 1,40, DD 784,48 $, **t = 2,71** (IS t 1,81 / OOS t 2,02),
  ids `2fddcade67fb` (1m) et `f667fd5ff679` (30s). Autre stratégie récente : `session_liquidity_choch_trail`.
- Indicateur `market_structure` v2.1.0 (BOS/CHoCH + sweeps + coloration des bougies), `fvg.py` v1.0.0.

---

## 2. La tâche : FVG — les rectangles doivent s'arrêter sur les bougies

### Problème visible

Ouvrir l'indicateur **Fair Value Gap** (`backend/indicators/fvg.py`) sur un chart, en 1m.
Aujourd'hui, dans `_draw()` :

```python
self.put_visual(self.make_visual(
    "rectangle", wid, start=z.start_time, end=None,
    available_at=z.available_at,
    status=z.status, top=z.top, bottom=z.bottom,
    direction="bullish" if bull else "bearish", extendRight=z.status == "active",
    ...
))
```

Les zones actives sont émises avec `end=None` **+ `extendRight=True`** → la flèche du renderer
(`frontend/renderers/overlay.ts`, `drawBox`, ~l. 113-125) fait `x2 = env.width`, donc **toutes les boîtes
partent jusqu'au bord droit du chart** et se superposent les unes sur les autres (« elles overlape au
droit »). Les zones mitigées/invalidées gardent aussi `end=None` → `extendRight` faux → la boîte est
aplatie à droite, ce qui est encore plus faux visuellement.

### Ce qu'on veut

**Chaque rectangle ne doit couvrir que les bougies concernées**, jamais le bord droit du chart :

- zone **active** → la boîte va de la bougie de création à **la dernière bougie courante** (elle grandit
  d'une bougie à chaque nouvelle barre, comme un vrai gap qu'on suit dans le temps) ;
- zone **mitigée** → la boîte s'arrête à la bougie de mitigation (`z.mitigated_at`) ;
- zone **invalidée** → la boîte s'arrête à la bougie d'invalidation (`z.invalidated_at`) ;
- idem pour les **IFVG** (`self.ifvgs`, `inverse=True`) ;
- la **ligne médiane** (`horizontalLine` `{wid}:mid`) doit suivre la même logique (fin = même bougie,
  plus de `extendRight=True` non plus) ;
- au final : **zéro boîte qui déborde à droite**, et deux boîtes ne se superposent que lorsqu'elles
  couvrent réellement les mêmes bougies (elles ne doivent plus se coller au bord droit).

### Pistes d'implémentation (à toi de choisir la plus propre)

1. Dans `fvg.py`, tenir à jour la fin courante : à chaque `on_bar`, pour chaque zone encore ouverte
   (non invalidée), ré-émettre le rectangle avec `end = bar.t` (le temps de la bougie courante),
   `extendRight=False` ; pour une zone mitigée non invalidée : idem `end = bar.t` ; une fois invalidée,
   figer `end = z.invalidated_at`.
   → attention : `put_visual` écrase bien par `wid` (clé stable), et `available_at` doit rester le temps
   auquel l'information est connue (ne pas exposer la fin future) ;
2. ou porter la fin dans `Zone` (`end_time`) et l'utiliser dans `_draw()` ; le renderer sait déjà
   gérer `endTime` (voir `drawBox`).

Contraintes :

- **aucun repaint rétroactif** : la fin d'une boîte ne peut être qu'une bougie déjà clôturée ;
- le nombre de visuals reste borné par `max_zones` / `_prune` (20 000 visuals max sur 15s) ;
- ne change pas le rendu des autres indicateurs (`sessionBox` etc. utilisent `drawBox` aussi) ;
- `PARAMS` garde `max_zones`, `show_midline`, `mitigation`, `inverse`, couleurs.

### Vérifications attendues avant de rendre la main

1. Ajouter / adapter un test dans `backend/tests/test_imbalance.py` : après N bougies, chaque
   rectangle FVG a un `endTime` égal à la bougie de création / de mitigation / d'invalidation selon
   son état, et aucun rectangle actif n'a `endTime = None` avec `extendRight = True`.
2. `PYTHONPATH=$PWD /Users/abdallah/miniconda3/bin/python3 -m pytest -q` → tout vert (≈152 tests).
3. `(cd frontend && npx tsc --noEmit)` → aucun type error.
4. Contrôle visuel : relancer l'API + le front, ouvrir un chart MNQ 1m avec l'indicateur FVG actif,
   faire une capture (cf. `frontend/scripts/shot.mjs`) et vérifier que les boîtes s'arrêtent sur les
   bougies, sans bande de couleur collée au bord droit.

Rends le résultat avec : ce que tu as changé (fichiers + lignes), la sortie exacte de pytest, et la
capture avant/après.
