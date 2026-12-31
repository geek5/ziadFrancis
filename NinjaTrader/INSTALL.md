# ProtectedHL — installation NinjaTrader 8 (PC Windows)

1. Copier `ProtectedHL.cs` dans :
   `Documents\NinjaTrader 8\bin\Custom\Indicators\`
2. Ouvrir NinjaTrader > New > NinjaScript Editor, ouvrir ProtectedHL, appuyer sur **F5** (compilation).
   (Ou simplement redémarrer NinjaTrader : il compile au démarrage.)
3. Sur un graphique : clic droit > Indicators > **ProtectedHL** > Add.

## Paramètres
- Pivot gauche/droite (5/5 par défaut, comme le Python), Lookback 1500.
- « Ordre intrabar via M1 » : charge une série 1 minute (comme le Pine). Sans M1, on suppose bougie verte = bas puis haut.
- Alertes : on/off global, voix Windows (SAPI, en français si une voix française est installée :
  Paramètres Windows > Heure et langue > Voix), types d'alerte (nouveau / cassé / décalé), dire le prix,
  vitesse et volume, fichier .wav optionnel (dossier `NinjaTrader 8\sounds` ou chemin complet), fenêtre Alerts.
- Textes des messages modifiables ({0} = instrument, {1} = prix).

Les alertes ne se déclenchent qu'en temps réel (pas sur l'historique), à la clôture de bougie.
