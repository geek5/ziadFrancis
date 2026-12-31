import pandas as pd
import pandas_ta as ta

def load_and_preprocess_data(csv_path: str) -> pd.DataFrame:
    """
    Charge les données EURUSD depuis un CSV et les prétraite en ajoutant des indicateurs techniques.
    Colonnes attendues : [Gmt time, Open, High, Low, Close, Volume].
    """
    df = pd.read_csv(csv_path)
    # Format jour-mois explicite (« 01.07.2020 00:00:00.000 »).  Avec parse_dates=True, pandas
    # laissait l'index en texte : sort_index() triait alors par ordre alphabétique (tous les
    # « 01.xx » puis les « 02.xx »…) et mélangeait l'ordre chronologique des bougies.
    df['Gmt time'] = pd.to_datetime(df['Gmt time'], format='%d.%m.%Y %H:%M:%S.%f')
    df = df.set_index('Gmt time')

    # Tri par date par sécurité
    df.sort_index(inplace=True)

    # Exemples d'indicateurs techniques de pandas_ta
    df['rsi_14'] = ta.rsi(df['Close'], length=14)
    df['ma_20'] = ta.sma(df['Close'], length=20)
    df['ma_50'] = ta.sma(df['Close'], length=50)
    df['atr'] = ta.atr(df['High'], df['Low'], df['Close'], length=14)

    # On pourrait ajouter d'autres features : pentes, figures de chandeliers, etc.
    # Par exemple : la pente de ma_20
    df['ma_20_slope'] = df['ma_20'].diff()

    # Suppression des lignes contenant des NaN
    df.dropna(inplace=True)

    return df
