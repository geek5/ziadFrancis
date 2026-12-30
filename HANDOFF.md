# Prompt de reprise (à coller après /new)

Tu reprends un projet existant dans `/Users/abdallah/www/ziadFrancis` (dernier commit `b2f667c1`).
Réponds en français.

## Ce que c'est
**SmartMoney.Lab** : plateforme de backtesting + analyse de graphique orientée ICT /
Smart Money Concepts / Wyckoff.

- `backend/` — Python 3.13 (`/Users/abdallah/miniconda3/bin/python3`) : FastAPI, NumPy,
  Pandas, DuckDB, Polars, Pydantic, SQLite, Pytest.
- `frontend/` — Next.js 15 (TS, React 19), TradingView Lightweight Charts **v5.4.0**, Tailwind.
- Données : `data/parquet/<INSTRUMENT>/<tf>/` (MNQ 15s + 30s, 4.2 M bougies), source CSV dans
  `data/MNQ/15s/`. Résultats : `results/` (`platform.sqlite` + un dossier par backtest).

## Lancer
```bash
# backend (API seule, ne pas ouvrir dans le navigateur)
cd /Users/abdallah/www/ziadFrancis
kill $(lsof -ti:8000) 2>/dev/null
nohup /Users/abdallah/miniconda3/bin/uvicorn backend.api.main:app --port 8000 --log-level warning > /tmp/uvicorn.log 2>&1 &

# frontend (le port 3000 est occupé)
cd frontend && npm run dev     # http://127.0.0.1:3100

# tests
cd /Users/abdallah/www/ziadFrancis && /Users/abdallah/miniconda3/bin/python3 -m pytest -q   # 111 verts
cd frontend && npx tsc --noEmit
```

## Architecture (règle d'or)
**Python = source de vérité unique** : indicateurs, signaux, ordres, résultats.
Le frontend ne fait que **dessiner des primitives JSON génériques** (`Visual` :
rectangle, sessionBox, hLine, vLine, trendLine, polyline, label, marker, circle,
arrow, riskRewardBox, indicatorSeries) via `frontend/renderers/overlay.ts`.
→ Ajouter un indicateur/stratégie ne doit **jamais** demander de modifier le frontend.

## Conventions non négociables
- **Jamais de bougies inventées** : un dataset 15s ne peut pas produire du 1s/5s
  (`ResampleError`).
- **Jamais de résultats simulés/fictifs** : rapporter les chiffres réels tels quels.
- **Zéro look-ahead** : pivots publiés seulement après confirmation, entrée remplie à
  l'open de la bougie suivante, chaque visuel porte `availableAt`.
- Sessions en **America/New_York** ; timestamps stockés en epoch UTC ; l'axe du graphique
  et le crosshair doivent aussi afficher NY (jamais le fuseau du navigateur).
- CHoCH, CISD et Volume Imbalance sont **trois choses distinctes** (VI = gap de corps,
  FVG = gap de mèche).
- Session High/Low lisibles par une stratégie seulement après la clôture de la session
  (valeurs provisoires marquées `provisional`).
- Conflit SL/TP sur la même bougie : politique configurable, défaut conservateur `sl_first`.
- Ne jamais présenter une sélection de paramètres comme valide sans IS/OOS,
  walk-forward et Monte-Carlo.
- Le port BigBeluga garde sa licence/attribution (MPL-2.0, © BigBeluga) et ne peut pas
  être déclaré « exact » avant comparaison avec le Pine de référence.
- Identité d'un trade = `uid` = `<backtestId>-<seq>` (l'`id` redémarre à 1 dans chaque run).

## État actuel
Fonctionnel de bout en bout : ingestion → indicateurs → stratégie → backtest → stats →
replay → optimisation → UI. 5 pages : `/` (Viewer), `/backtests`, `/backtests/[id]`,
`/trades`, `/replay`, `/optimizer`.

Dernières fonctionnalités livrées :
- Trade Explorer : journée NY complète, timeframe d'exécution, panneau d'indicateurs avec
  **paramètres en modale**, état **persisté en localStorage**
  (`sm.tradeExplorer.indicators.v1`) donc conservé d'un trade/backtest à l'autre.
- Fiche d'info de backtest (`ⓘ`) + endpoint `GET /api/backtests/{id}/result-file`.
- Outils de dessin **partagés** (`frontend/components/chart/DrawTools.tsx`) présents sur
  Viewer / Trades / Replay : Fibonacci, trend line, rectangle, H-line, V-line, et
  **📏 Measure** (points, ticks, $ pour 1 contrat, net de commission, durée) ; en-tête
  affichant `tick 0.25 = $0.50 · 1 pt = $2.00 · fee $1.20/contract` de l'instrument courant.

Résultat réel du backtest par défaut (MNQ 15s, 2025-06-30 → 2025-09-30, 137 trades) :
net **−406,40 $**, PF 0,9455, win rate 49,64 %, RR 1:1. C'est assumé et documenté dans le README.

## Chantiers ouverts / idées
1. Lancer une petite grille d'optimisation (2×2, 1 mois) pour exercer walk-forward et
   Monte-Carlo de bout en bout (jamais exécutés jusqu'ici).
2. Comparaison signal BigBeluga Pine vs Python (script Pine de référence absent du repo).
3. Persistance des paramètres d'indicateurs aussi dans le Viewer (`/`).
4. Sauvegarde/partage des dessins (export JSON / par backtest).

## Pièges connus
- Les `options` de paramètres de stratégie peuvent être soit des chaînes, soit des paires
  `[value, label]` (`watch_sessions`) → toujours normaliser avant déstructuration.
- `frontend/next.config.mjs` proxie `/api` vers 127.0.0.1:8000.
- Puppeteer + React : utiliser le setter natif
  (`Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set`)
  pour modifier un input contrôlé. Scripts d'aide dans `frontend/scripts/`.
