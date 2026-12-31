import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv

from indicators import load_and_preprocess_data
from trading_env import ForexTradingEnv

def main():
    # 1. Chargement des nouvelles données de test
    #    Pour tester sur les données EXACTES d'entraînement, utiliser le même CSV
    #test_df = load_and_preprocess_data("data/EURUSD_Candlestick_1_Hour_BID_01.07.2020-15.07.2023.csv")
    test_df = load_and_preprocess_data("data/test_EURUSD_Candlestick_1_Hour_BID_20.02.2023-22.02.2025.csv")

    # 2. Création du même environnement
    #    Doit correspondre à tous les paramètres de l'entraînement : window_size, sl_options, tp_options
    test_env = ForexTradingEnv(
        df=test_df,
        window_size=30,         # identique à l'entraînement
        sl_options=[30, 60, 80],
        tp_options=[30, 60, 80]
    )

    # Encapsulation dans un DummyVecEnv comme à l'entraînement
    vec_test_env = DummyVecEnv([lambda: test_env])

    # 3. Chargement du modèle entraîné
    #    Doit correspondre au nom de fichier sauvegardé dans train_agent.py
    model = PPO.load("model_eurusd", env=vec_test_env)

    # 4. Initialisation des logs
    obs = vec_test_env.reset()
    done = False

    # Suivi de l'equity
    equity_curve = []

    # Suivi des trades
    trade_history = []
    trade_id = 1

    # 5. Parcours de l'environnement jusqu'à la fin
    while not done:
        # Prédiction de l'action (déterministe ou stochastique : 'deterministic=True' pour un test reproductible)
        action, _states = model.predict(obs, deterministic=True)

        # Exécution d'un pas dans l'environnement
        obs, rewards, dones, info = vec_test_env.step(action)
        done = dones[0]

        # Enregistrement des infos du dernier trade de l'environnement
        trade_info = vec_test_env.get_attr("last_trade_info")[0]
        if trade_info:
            # Si un trade a été pris (direction != None dans l'env),
            # trade_info['pnl'] = profit/perte du trade en pips (ou 0 si aucun trade)
            trade_history.append({
                "Trade Number": trade_id,
                "Entry Price": trade_info["entry_price"],
                "Exit Price": trade_info["exit_price"],
                "Profit/Loss": trade_info["pnl"]
            })
            trade_id += 1

        # Enregistrement de l'equity
        current_equity = vec_test_env.get_attr("equity")[0]
        equity_curve.append(current_equity)

    # 6. Conversion des trades en DataFrame et sauvegarde
    trades_df = pd.DataFrame(trade_history)
    output_file = "trade_history_output.csv"
    trades_df.to_csv(output_file, index=False)
    print(f"Trade history saved to {output_file}")

    # 7. Tracé de la courbe d'equity
    plt.figure(figsize=(10, 6))
    plt.plot(equity_curve, label='Equity (Test Data)')
    plt.title("Equity Curve - Single-Bar RL Environment Test")
    plt.xlabel("Time Steps")
    plt.ylabel("Equity")
    plt.legend()
    plt.show()

if __name__ == "__main__":
    main()
