from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

# ── Utilitaires de timeframe ────────────────────────────────────────────────────────

# Associe chaque notation courante (MT4/MT5, abrégée, pandas) à la règle de
# resampling pandas canonique.  Ajouter des lignes ici pour supporter de nouveaux timeframes.
_TF_TO_PANDAS: dict[str, str] = {
    # MT4/MT5     abrégé       règle pandas
    "M1":  "1min",  "1m":  "1min",  "1min":  "1min",
    "M5":  "5min",  "5m":  "5min",  "5min":  "5min",
    "M15": "15min", "15m": "15min", "15min": "15min",
    "M30": "30min", "30m": "30min", "30min": "30min",
    "H1":  "1h",    "1h":  "1h",   "1H":    "1h",
    "H4":  "4h",    "4h":  "4h",   "4H":    "4h",
    "D1":  "1D",    "1d":  "1D",   "1D":    "1D",
}

# Nombre approximatif de barres de trading par an pour l'XAUUSD.
# Base : 23 heures de trading/jour × 261 jours de trading/an
# (l'XAUUSD se négocie du dimanche 22:00 UTC au vendredi 22:00 UTC, moins ~1h de maintenance quotidienne)
_BARS_PER_YEAR: dict[str, int] = {
    "1min":  360_180,   # 23 × 60 × 261
    "5min":   72_036,   # 23 × 12 × 261
    "15min":  24_012,   # 23 × 4  × 261
    "30min":  12_006,   # 23 × 2  × 261
    "1h":      6_003,   # 23 × 1  × 261
    "4h":      1_501,   # 23/4    × 261  (≈ 6 barres/jour)
    "1D":        261,   # 1       × 261
}


@dataclass
class ProjectConfig:
    """Configuration centrale du projet : données, validation, backtest, récompense et hyperparamètres PPO."""
    # Chemin vers votre CSV complet de données minute au format MT4/MT5.
    # Long fichier Bid (mai 2003 – mai 2026, ~23 ans) — jeu de données principal : assez
    # d'historique pour plusieurs folds walk-forward plus un test scellé sur plusieurs années.
    csv_path: Path = Path("data/XAUUSD_1 Min_Bid_2003.05.05_2026.05.31.csv")
    # Court fichier Ask (janv. 2020 – janv. 2026, ~6 ans) — conservé comme jeu de
    # test rapide (smoke test) ; décommenter pour l'utiliser.
    #csv_path: Path = Path("data/XAUUSD_1 Min_Ask_2020.01.09_2026.01.15.csv")

    # ── Source des données M1 ─────────────────────────────────────────────────────
    # "dukascopy" : CSV mensuels de « pine indicateurs/backtest/download_dukascopy.py »
    #             (prix mid par défaut → mettre price_is_bid = False, voir plus bas).
    # "questdb" : bougies lues dans QuestDB (PC 192.168.1.16, base qdb) via
    #             « pine indicateurs/lgbm_edge/qdb.py », mises en cache dans data/qdb_cache/.
    # "csv"     : fichier MT4/MT5 de csv_path ci-dessus.
    data_source: str = "dukascopy"
    dukascopy_dir: Path = Path("/Users/abdallah/www/pine indicateurs/backtest/data/XAUUSD/1m")
    qdb_module_dir: Path = Path("/Users/abdallah/www/pine indicateurs/lgbm_edge")
    qdb_source: str = "dukascopy_cfd"   # table bars_dukascopy_cfd_1m_xauusd
    qdb_symbol: str = "XAUUSD"
    qdb_timeframe: str = "1m"
    qdb_cache_dir: Optional[Path] = Path("data/qdb_cache")   # None désactive le cache

    # La colonne de temps de votre fichier est en général exactement "Time (EET)".
    time_col: str = "Time (EET)"

    # Beaucoup de brokers parlent d'EET mais suivent en réalité l'heure serveur EET/EEST.
    # Europe/Helsinki est un choix de fuseau EET/EEST pratique.
    source_tz: str = "Europe/Helsinki"

    # Les exports M1 au format MT4/MT5 horodatent généralement chaque ligne à l'OUVERTURE de la bougie.
    # En interne, le projet indexe les barres par heure de CLÔTURE : un horodatage de décision
    # signifie donc « cette bougie est terminée et connue ».
    timestamp_is_bar_open: bool = True

    # L'exécution reste en M1 pour une simulation réaliste des remplissages TP/SL.
    # decision_timeframe définit la barre à laquelle l'agent RL observe et
    # agit.  Utiliser n'importe quelle clé de _TF_TO_PANDAS : "M5", "H1", "H4", "D1", etc.
    execution_timeframe: str = "1min"
    decision_timeframe: str = "H1"

    # MODE DÉMO : mettre None pour un run de production complet.
    # 90 jours ≈ 25 K barres M5 / ~2 K barres H1. Suffisant pour tester le pipeline
    # mais trop petit pour un résultat publiable.
    max_days_for_demo: Optional[int] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None

    # ── Schéma de validation ────────────────────────────────────────────────────
    # Deux modes compatibles partagent le MÊME segment de test final scellé :
    #
    #   (a) Split chronologique simple  → data_loader.split_train_val_test()
    #       train = premiers train_frac, val = val_frac suivants, test = le reste.
    #       Utilisé par run_pipeline.py / view_results.py / final_holdout_eval.py.
    #
    #   (b) Walk-forward (par défaut pour le RL) → data_loader.make_walk_forward_folds()
    #       Les test_frac dernières barres sont scellées comme holdout final ; la
    #       région de « développement » restante est découpée en (n_folds + 1) blocs égaux
    #       dont les fenêtres de validation avancent dans le temps.  Voir train_ppo.train_walk_forward().
    #
    # test_frac est maintenu égal à (1 - train_frac - val_frac) pour que le test scellé
    # soit strictement identique dans les deux modes — quel que soit celui qui a produit le modèle,
    # final_holdout_eval.py l'évalue sur le même holdout intact.
    #
    # Long jeu de données Bid (mai 2003 – mai 2026, ~23 ans de H1 ≈ 138 K barres) :
    #   • split simple → ~16 ans train / ~3,5 ans val / ~3,5 ans test
    #   • walk-forward → 5 folds glissants sur les ~19,5 premières années, ~3,5 dernières années scellées
    train_frac: float = 0.8
    val_frac: float = 0.1
    test_frac: float = 0.1        # holdout final scellé (== 1 - train_frac - val_frac)

    # Validation walk-forward (schéma par blocs — train_ppo.train_walk_forward).
    n_walk_forward_folds: int = 5       # nombre de folds glissants (train → val)
    walk_forward_anchored: bool = False  # True = fenêtre d'entraînement croissante ; False = fenêtre glissante de taille fixe

    # ── Walk-forward à fenêtre glissante (simulation réaliste de ré-entraînement) ───────────
    # train_ppo.train_sliding_walk_forward() : chaque fold s'entraîne sur
    # `sliding_train_years`, sélectionne son checkpoint sur les
    # `sliding_val_months` suivants, puis est jugé en VRAI hors-échantillon sur les
    # `sliding_test_months` d'après. La fenêtre entière avance ensuite de
    # `sliding_step_months` et recommence — ce qui simule « ré-entraîner tous les step_months,
    # puis trader en réel les test_months suivants ». En mettant bout à bout les fenêtres de test
    # de tous les folds, on obtient un historique d'equity hors-échantillon continu.
    #
    # Comme chaque fenêtre d'entraînement a la MÊME durée calendaire, un nombre égal de timesteps par
    # fold signifie déjà un nombre égal de passes sur les données (pas de mise à l'échelle par fold).
    #
    # Note sur le coût : avec un pas de 6 mois sur ~23 ans on obtient ~34 folds, soit
    # ~34 entraînements. Augmenter sliding_step_months (ex. 12) pour diviser ce nombre par deux.
    sliding_train_years: float = 5.0
    sliding_val_months: int = 6
    sliding_test_months: int = 6
    sliding_step_months: int = 6

    # ── Garde-fou de déploiement walk-forward ─────────────────────────────────────────
    # Une fois les folds terminés, le dernier fold n'est promu vers l'emplacement de production
    # (models/) QUE si les folds hors-échantillon sont régulièrement bons. Sinon
    # rien n'est déployé : les artefacts restent en quarantaine sous models/walk_forward/
    # et tout ancien models/run_info.json est mis de côté sous le nom run_info.NO_DEPLOY.json.
    # Le garde-fou ne fait qu'EMPÊCHER un mauvais déploiement — il n'en fabrique jamais.
    min_consistent_folds: int = 4              # folds nécessitant rendement>0 ET PF>gate_min_profit_factor
    gate_min_profit_factor: float = 1.0        # un fold « passe » quand son PF de validation dépasse cette valeur
    gate_worst_fold_min_pf: float = 0.9        # ET le PF de validation d'aucun fold ne doit passer sous cette valeur
    gate_require_mean_sharpe_positive: bool = True  # ET le Sharpe de validation moyen sur les folds doit être > 0

    # L'embargo retire des barres de chaque côté de chaque frontière de split.
    # L'EMA-200 (la plus longue fenêtre utilisée) conserve ~37 % du poids d'une barre après
    # 200 pas ; un embargo de 200 barres rend la fuite d'information entre splits négligeable.
    split_embargo_bars: int = 200

    # Indicateurs / features.
    atr_period: int = 14
    rsi_period: int = 14
    warmup_bars: int = 250
    # Indicateur Protected Highs & Lows ajouté à l'observation (6 colonnes phl_*, voir phl_features.py).
    # False = les 25 features d'origine seulement (pour comparer les deux versions).
    use_phl_features: bool = True
    phl_left: int = 5            # pivots 5/5 comme le script Pine
    phl_right: int = 5
    phl_lookback: int = 1500     # nLookback du Pine
    phl_htf: Optional[str] = "4h"   # tendance du même indicateur sur ce timeframe ; None = désactivée
    # Concepts des autres scripts de « pine indicateurs » (34 colonnes, voir pine_features.py).
    use_pine_features: bool = True
    # Familles Pine dans l'observation (None = toutes) : "fvg", "ob", "session", "structure", "turtle",
    # "rsi", "vwap", "price_action".  Ex. ("fvg",) pour mesurer l'apport des FVG seuls (ablation.py).
    pine_groups: Optional[Tuple[str, ...]] = None
    # Features de contexte (veille / semaine précédente, ADX, efficiency ratio, régime de vol, niveaux ronds…).
    use_context_features: bool = True
    round_step: float = 10.0      # pas des niveaux ronds en unités de prix (10 $ pour l'or)

    # Choix de brackets (SL/TP) pour l'espace d'actions RL.
    sl_atr_multipliers: Tuple[float, ...] = (1.0, 1.5, 2.0)
    tp_r_multipliers: Tuple[float, ...] = (1.0, 1.5, 2.0, 3.0)

    # Modèle de backtest / compte.
    initial_equity: float = 10_000.0
    risk_fraction: float = 0.005  # 0,5 % de l'equity risqué par trade.
    spread_price: float = 0.20    # unités de prix XAUUSD ; à ajuster selon votre broker.
    slippage_price: float = 0.02  # unités de prix XAUUSD par côté.
    # Coûts proportionnels au prix (points de base).  Prioritaires sur *_price quand définis.
    # 1 bp ≈ 0,20 $ à 2 000 $/oz : même coût relatif en 2003 (~350 $) qu'en 2026 (~4 000 $).
    # Mettre None pour revenir au spread/slippage fixes ci-dessus.
    spread_bps: Optional[float] = 1.0
    slippage_bps: Optional[float] = 0.1
    # True si les prix sont des Bid (ask = bid + spread) ; False pour des prix mid.
    # Dukascopy (download_dukascopy.py, --price mid par défaut) → False.
    # Fichier MT4/MT5 « _Bid_ » (data_source = "csv") → True.
    price_is_bid: bool = False
    commission_per_trade: float = 0.01

    # Façonnage de la récompense (reward shaping).
    holding_penalty: float = 0.00002
    reward_mtm_weight: float = 0.01

    # ── Régularisation PPO (preset orienté généralisation) ─────────────────────
    # Les réglages qui contrôlent le plus directement le surapprentissage. À ajuster entre les runs.
    # Raisonnement : le signal ténu de l'XAUUSD permet à PPO de mémoriser la période d'entraînement s'il
    # sur-optimise ; ce preset entraîne donc « plus doucement » — plus d'exploration, moins
    # de passes par rollout, un frein KL, un LR décroissant et un weight decay explicite —
    # et s'appuie sur le sélecteur de meilleur checkpoint pour s'arrêter avant l'effondrement tardif.
    ppo_learning_rate: float = 6e-5
    ppo_lr_schedule: str = "linear"        # "linear" fait décroître le LR → 0 pendant l'entraînement ; "constant" le maintient
    ppo_ent_coef: float = 0.03             # bonus d'entropie : plus haut = plus d'exploration, politique moins fragile
    ppo_n_epochs: int = 5                  # passes SGD par rollout : moins = moins de mémorisation par batch
    ppo_clip_range: float = 0.1            # région de confiance PPO (volontairement serrée)
    ppo_target_kl: Optional[float] = 0.025  # arrêt anticipé de la boucle d'epochs si la politique bouge trop (None désactive)
    ppo_weight_decay: float = 1e-5         # L2 sur le réseau politique/valeur (optimizer_kwargs d'Adam)
    # Métrique du choix de checkpoint : "realized_return" (rendement réalisé, frais compris, sans mark-to-market)
    # ou "reward" (ancien comportement : récompense cumulée, gonflée par le mark-to-market).
    checkpoint_metric: str = "realized_return"
    ppo_net_arch: Tuple[int, ...] = (128, 64)  # un réseau plus petit régularise le signal ténu

    # Espace de recherche de la baseline. Des brackets plus larges réduisent le churn sur l'or intraday bruité.
    baseline_threshold_grid: Tuple[float, ...] = (0.3, 0.5, 0.7, 0.9)
    baseline_sl_idx_grid: Tuple[int, ...] = (1, 2)
    baseline_tp_idx_grid: Tuple[int, ...] = (2, 3)

    # Tracés.
    plot_bars: int = 500

    # ── Propriétés dérivées / en lecture seule ──────────────────────────────────────

    @property
    def pandas_tf(self) -> str:
        """Règle de resampling pandas canonique pour decision_timeframe.

        Accepte la notation MT4/MT5 ("H1", "M5", "D1"), l'abrégé ("1h", "5m"),
        ou directement une règle pandas ("1h", "5min").  Lève ValueError pour les
        chaînes non reconnues afin qu'une mauvaise configuration échoue bruyamment.
        """
        rule = _TF_TO_PANDAS.get(self.decision_timeframe)
        if rule is None:
            raise ValueError(
                f"Unknown decision_timeframe '{self.decision_timeframe}'. "
                f"Recognised values: {sorted(_TF_TO_PANDAS.keys())}"
            )
        return rule

    @property
    def pandas_execution_tf(self) -> str:
        """Règle pandas canonique pour execution_timeframe."""
        rule = _TF_TO_PANDAS.get(self.execution_timeframe)
        if rule is None:
            raise ValueError(
                f"Unknown execution_timeframe '{self.execution_timeframe}'. "
                f"Recognised values: {sorted(_TF_TO_PANDAS.keys())}"
            )
        return rule

    @property
    def periods_per_year(self) -> int:
        """Barres de trading par an au decision_timeframe — utilisé pour annualiser
        Sharpe, Sortino, Calmar.  Dérivé de la table _BARS_PER_YEAR : il
        s'ajuste donc automatiquement quand decision_timeframe change."""
        return _BARS_PER_YEAR.get(self.pandas_tf, 6_003)


CFG = ProjectConfig()
