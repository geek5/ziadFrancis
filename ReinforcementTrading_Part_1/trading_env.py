import gym
import numpy as np
from gym import spaces

class ForexTradingEnv(gym.Env):
    """
    Environnement de trading personnalisé pour l'EUR/USD qui, à chaque pas :
      - Observe une fenêtre de données (OHLC + indicateurs).
      - Prend une action : choisir entre NO TRADE ou une combinaison (direction, SL, TP).
      - Calcule la récompense à partir du PnL de cette décision.
    """

    def __init__(self, df, window_size=30, sl_options=None, tp_options=None):
        super(ForexTradingEnv, self).__init__()

        # Stockage du dataframe contenant les prix et les indicateurs
        self.df = df.reset_index(drop=True)
        self.n_steps = len(self.df)

        # Paramètres d'observation
        self.window_size = window_size

        # Discrétisation des distances SL et TP en pips ou en prix
        # ex. [10, 20, 30] pips depuis l'entrée
        self.sl_options = sl_options if sl_options else [60, 90, 120]
        self.tp_options = tp_options if tp_options else [60, 90, 120]

        # --- Construction d'un espace d'actions discret avec l'option NO TRADE ---
        # Action 0 => pas de trade
        # Ensuite, pour chaque direction [0=short, 1=long] et chaque (sl, tp) => actions suivantes
        self.action_map = [(None, None, None)]  # (None, None, None) => pas de trade
        for direction in [0, 1]:  # 0=short, 1=long
            for sl in self.sl_options:
                for tp in self.tp_options:
                    self.action_map.append((direction, sl, tp))

        # Le nombre total d'actions discrètes est 1 + 2 * len(sl_options) * len(tp_options)
        self.action_space = spaces.Discrete(len(self.action_map))

        # Nombre de features dans l'observation
        self.num_features = self.df.shape[1]

        # On retourne une fenêtre de ces features sous forme de tableau 2D
        # shape = (window_size, num_features)
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(self.window_size, self.num_features), dtype=np.float32
        )

        # État interne
        self.current_step = 0
        self.done = False
        self.equity = 10000.0  # capital de départ
        self.max_slippage = 0.000  # exemple de slippage
        self.positions = []  # suivi des positions ouvertes si besoin ; ou une seule position à la fois

        # Pour le logging
        self.equity_curve = []
        self.last_trade_info = None  # détails du dernier trade

    def _get_observation(self):
        """
        Retourne les 'window_size' dernières observations sous forme de tableau numpy 2D de shape (window_size, num_features).
        Au début (historique insuffisant), complète avec la première ligne ou des zéros.
        """
        start = max(self.current_step - self.window_size, 0)
        obs_df = self.df.iloc[start:self.current_step]

        # S'il n'y a pas assez de données pour remplir 'window_size', on complète avec la première ligne
        if len(obs_df) < self.window_size:
            padding_rows = self.window_size - len(obs_df)
            first_part = np.tile(obs_df.iloc[0].values, (padding_rows, 1))
            obs_array = np.concatenate([first_part, obs_df.values], axis=0)
        else:
            obs_array = obs_df.values

        return obs_array.astype(np.float32)

    def _calculate_reward(self, direction, sl, tp):
        """
        Approche très simplifiée :
        - Calcule immédiatement le PnL selon le mouvement de la bougie suivante (ou de plusieurs bougies) jusqu'à ce que le SL/TP soit touché.
        - Dans un cas réel, la position resterait ouverte pendant plusieurs pas.
        """
        entry_price = self.df.loc[self.current_step, "Close"]

        # Dernier pas : pas de mouvement
        if self.current_step >= self.n_steps - 1:
            return 0.0

        next_high = self.df.loc[self.current_step + 1, "High"]
        next_low = self.df.loc[self.current_step + 1, "Low"]

        # Conversion des pips en distance de prix
        pip_value = 0.0001
        sl_price_distance = sl * pip_value
        tp_price_distance = tp * pip_value

        # direction=1 => Long, direction=0 => Short
        if direction == 1:
            stop_loss = entry_price - sl_price_distance
            take_profit = entry_price + tp_price_distance

            # si next_low < stop_loss => SL déclenché
            # si next_high > take_profit => TP déclenché
            if next_low <= stop_loss and next_high >= take_profit:
                # si SL et TP sont tous deux touchés, on suppose une perte
                pnl = -sl_price_distance
            elif next_low <= stop_loss:
                pnl = -sl_price_distance
            elif next_high >= take_profit:
                pnl = tp_price_distance
            else:
                # on utilise la clôture pour une récompense partielle
                next_close = self.df.loc[self.current_step + 1, "Close"]
                pnl = next_close - entry_price
        else:
            # direction=0 => Short
            stop_loss = entry_price + sl_price_distance
            take_profit = entry_price - tp_price_distance

            if next_high >= stop_loss and next_low <= take_profit:
                if (stop_loss - entry_price) < (entry_price - take_profit):
                    pnl = -sl_price_distance
                else:
                    pnl = tp_price_distance
            elif next_high >= stop_loss:
                pnl = -sl_price_distance
            elif next_low <= take_profit:
                pnl = tp_price_distance
            else:
                next_close = self.df.loc[self.current_step + 1, "Close"]
                pnl = entry_price - next_close

        # récompense en "pips" => multiplication par 10 000 pour convertir la différence de prix
        reward = pnl * 10000
        return reward

    def step(self, action):
        """
        action est un entier dans [0..(1 + 2*len(SL)*len(TP))-1],
        où :
          0 => ne rien faire
          sinon => (direction, sl, tp)
        """
        # Décodage de l'action
        direction, sl, tp = self.action_map[action]

        if direction is None:
            # Pas de trade => reward=0
            reward = 0.0
            exit_price = None
            self.last_trade_info = {
                "entry_price": None,
                "exit_price": None,
                "pnl": 0.0
            }
        else:
            # direction=0 ou 1 => short/long
            entry_price = self.df.loc[self.current_step, "Close"]
            reward = self._calculate_reward(direction, sl, tp)

            # clôture de la bougie suivante si possible
            if self.current_step < self.n_steps - 1:
                exit_price = self.df.loc[self.current_step + 1, "Close"]
            else:
                exit_price = entry_price

            self.last_trade_info = {
                "entry_price": entry_price,
                "exit_price": exit_price,
                "pnl": reward / 10000.0  # reconversion en 'pips'
            }

            # Mise à jour de l'equity
            self.equity += reward

        # Enregistrement de l'equity (sans trade => l'equity reste identique)
        self.equity_curve.append(self.equity)

        # Avancer d'un pas
        self.current_step += 1
        if self.current_step >= self.n_steps - 1:
            self.done = True
        else:
            self.done = False

        # Observation de l'état suivant
        obs = self._get_observation()

        return obs, reward, self.done, {}

    def reset(self):
        self.current_step = self.window_size  # on démarre avec une fenêtre complète
        self.equity = 10000.0
        self.done = False
        self.equity_curve = []
        self.last_trade_info = None
        return self._get_observation()

    def render(self, mode='human'):
        """Optionnel : affiche ou trace des infos de débogage."""
        print(f"Step: {self.current_step}, Equity: {self.equity}")
