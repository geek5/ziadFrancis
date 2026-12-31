from __future__ import annotations

from pathlib import Path

import pandas as pd
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv, VecNormalize

from baselines import TrendHoldPolicyParams, evaluate_policy, make_trend_hold_policy
from config import CFG
from evaluate import full_report
from model_artifacts import load_run_info, resolve_project_path, resolve_sb3_model_path
from train_ppo import _CaptureDoneWrapper, _slice_m1_for_decision_window, build_env, load_datasets


def _scenario_rows(scenario: str, report_df: pd.DataFrame) -> list[dict[str, object]]:
    """Met un rapport à plat en lignes (scénario, métrique, valeur)."""
    return [
        {"scenario": scenario, "metric": metric, "value": value}
        for metric, value in report_df["value"].items()
    ]


def _load_selected_policy(path: str | Path = "outputs/selected_policy.csv") -> TrendHoldPolicyParams | None:
    """Recharge les paramètres de la politique baseline retenue en validation (None si absente)."""
    policy_path = Path(path)
    if not policy_path.exists():
        return None
    sp = pd.read_csv(policy_path, index_col=0)
    return TrendHoldPolicyParams(
        threshold_atr=float(sp.loc["threshold_atr", "value"]),
        sl_idx=int(sp.loc["sl_idx", "value"]),
        tp_idx=int(sp.loc["tp_idx", "value"]),
    )


def _run_rl_holdout(
    decision_df: pd.DataFrame,
    m1_df: pd.DataFrame,
    feature_cols: list[str],
    model_path: Path,
    vecnorm_path: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Rejoue le modèle PPO figé sur le split de test et retourne (equity, trades, rapport)."""
    def _make() -> _CaptureDoneWrapper:
        return _CaptureDoneWrapper(
            build_env(
                decision_df,
                m1_df,
                feature_cols,
                randomize_start=False,
                episode_steps=None,
            )
        )

    # Environnement vectorisé avec les statistiques de normalisation figées (pas de mise à jour)
    raw = DummyVecEnv([_make])
    venv = VecNormalize.load(str(vecnorm_path), raw)
    venv.training = False
    venv.norm_reward = False

    # Rollout déterministe de bout en bout sur le test
    model = PPO.load(str(model_path), env=venv)
    obs = venv.reset()
    done = [False]
    while not done[0]:
        action, _ = model.predict(obs, deterministic=True)
        obs, _, done, _ = venv.step(action)

    # Récupération de l'equity et des trades capturés à la fin de l'épisode
    capture = venv.venv.envs[0]
    equity = capture.saved_equity if capture.saved_equity is not None else pd.DataFrame()
    trades = capture.saved_trades if capture.saved_trades is not None else pd.DataFrame()
    report = full_report(
        equity,
        trades,
        initial_equity=CFG.initial_equity,
        periods_per_year=CFG.periods_per_year,
    )
    return equity, trades, report


def main(out_dir: str = "outputs/final_holdout") -> None:
    """Évalue une seule fois le modèle figé (et la baseline) sur le test, jusque-là gardé sous scellé."""
    print("Revealing the sealed test split and writing holdout-only artifacts.")

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    _, run_info = load_run_info("models")
    model_path = resolve_sb3_model_path(run_info["model_path"], ".")
    vecnorm_path = resolve_project_path(run_info["vecnorm_path"], ".")
    # Préférence pour le meilleur checkpoint de validation s'il existe
    best_model_path = Path("models/best_model/best_model.zip")
    if best_model_path.exists():
        print(f"Using best validation checkpoint: {best_model_path}")
        model_path = best_model_path
        # Associe le meilleur checkpoint à la normalisation sous laquelle il a été sélectionné,
        # quand train_walk_forward a sauvegardé un snapshot à côté.
        if "best_model_vecnorm_path" in run_info:
            vecnorm_path = resolve_project_path(run_info["best_model_vecnorm_path"], ".")
        elif Path("models/best_model/best_model_vecnorm.pkl").exists():
            vecnorm_path = Path("models/best_model/best_model_vecnorm.pkl")
    else:
        print(f"Using final checkpoint from run_info.json: {model_path}")

    # Chargement des jeux de données ; seul le split de test est utilisé ici
    m1, feature_cols, _train_feat, _val_feat, test_feat = load_datasets()
    test_m1 = _slice_m1_for_decision_window(m1, test_feat)

    rl_eq, rl_trades, rl_report = _run_rl_holdout(
        test_feat,
        test_m1,
        feature_cols,
        model_path=model_path,
        vecnorm_path=vecnorm_path,
    )
    rl_eq.to_csv(out_path / "rl_test_equity_curve.csv")
    rl_trades.to_csv(out_path / "rl_test_trade_log.csv", index=False)

    report_rows = _scenario_rows("rl_test", rl_report)

    # Comparaison avec la baseline sélectionnée en validation, si disponible
    selected_policy = _load_selected_policy()
    if selected_policy is not None:
        baseline_eq, baseline_trades, baseline_report = evaluate_policy(
            build_env(test_feat, test_m1, feature_cols, randomize_start=False, episode_steps=None).env,
            make_trend_hold_policy(selected_policy),
            initial_equity=CFG.initial_equity,
            periods_per_year=CFG.periods_per_year,
        )
        baseline_eq.to_csv(out_path / "baseline_test_equity_curve.csv")
        baseline_trades.to_csv(out_path / "baseline_test_trade_log.csv", index=False)
        report_rows.extend(_scenario_rows("baseline_test", baseline_report))

    # Rapport final : un tableau métrique x scénario
    report_df = pd.DataFrame(report_rows)
    report_df.to_csv(out_path / "holdout_report.csv", index=False)

    print(report_df.pivot(index="metric", columns="scenario", values="value"))
    print(f"Saved holdout artifacts to: {out_path.resolve()}")


if __name__ == "__main__":
    main()
