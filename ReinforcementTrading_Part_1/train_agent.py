import numpy as np
import matplotlib.pyplot as plt
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv

from indicators import load_and_preprocess_data
from trading_env import ForexTradingEnv

def main():
    # Chargement des données d'entraînement avec indicateurs
    df = load_and_preprocess_data("data/EURUSD_Candlestick_1_Hour_BID_01.07.2020-15.07.2023.csv")

    # Création de l'environnement
    env = ForexTradingEnv(df=df,
                          window_size=30,
                          sl_options=[30, 60, 80],  # exemples de distances de SL en pips
                          tp_options=[30, 60, 80])  # exemples de distances de TP en pips

    # Encapsulation dans un DummyVecEnv (requis par stable-baselines)
    vec_env = DummyVecEnv([lambda: env])

    # Définition du modèle RL (PPO)
    model = PPO(
        policy="MlpPolicy",
        env=vec_env,
        verbose=1,
        tensorboard_log="./tensorboard_log/"
    )

    # Entraînement du modèle
    model.learn(total_timesteps=10100)
    model.save("model_eurusd")
    print("Model saved successfully!")

    # Évaluation / test du modèle
    obs = vec_env.reset()
    done = False
    equity_curve = []

    while True:
        action, _states = model.predict(obs, deterministic=True)
        obs, rewards, done, info = vec_env.step(action)

        # Récupération de l'equity depuis l'environnement sous-jacent
        # Avec un DummyVecEnv, on peut utiliser get_attr pour lire l'attribut
        current_equity = vec_env.get_attr("equity")[0]
        equity_curve.append(current_equity)

        if done[0]:
            break

    # Tracé de la courbe d'equity finale
    plt.figure(figsize=(10, 6))
    plt.plot(equity_curve, label='Equity')
    plt.title("Equity Curve during Evaluation")
    plt.xlabel("Time Steps")
    plt.ylabel("Equity")
    plt.legend()
    plt.show()


if __name__ == "__main__":
    main()
