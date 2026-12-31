"""Graphe de l'entraînement d'un run, à partir de son journal et de ses évaluations.  Ne relance aucun calcul.

    python plot_entrainement.py <journal.log> [dossier_du_run]
    python plot_entrainement.py ablation_colab_h1_1M/base.log

Par défaut, le dossier du run est le journal sans son extension.  Écrit <journal>.html à côté du journal.
Pour ajouter une courbe, il suffit d'ajouter une ligne dans COURBES.
"""
import re
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# (nom dans le journal, titre, repère horizontal ou None)
COURBES = [
    ("ep_rew_mean", "Récompense par épisode (doit monter)", None),
    ("entropy_loss", "Entropie (-3,58 = au hasard, doit s'en éloigner)", -3.58),
    ("approx_kl", "approx_kl (repère 0,001)", 0.001),
    ("clip_fraction", "clip_fraction", None),
    ("explained_variance", "explained_variance (doit monter)", None),
    ("value_loss", "value_loss (doit baisser)", None),
]
COULEURS = ["#2a78c2", "#e4572e", "#2e9e6b", "#8e5ac8", "#c9962b"]


def lire_journal(chemin):
    """Une ligne par mise à jour de PPO : fold, total_timesteps et les valeurs du tableau affiché."""
    lignes, courant, fold = [], {}, 0
    for ligne in Path(chemin).read_text(errors="replace").splitlines():
        m = re.search(r"Fold (\d+)/\d+", ligne)
        if m:
            fold = int(m.group(1))
        m = re.match(r"\|\s+(\w+)\s+\|\s+([-\de.+]+)\s+\|", ligne)
        if m:
            courant[m.group(1)] = float(m.group(2))
        if ligne.startswith("---") and "total_timesteps" in courant:
            lignes.append({"fold": fold, **courant})
            courant = {}
    return pd.DataFrame(lignes)


def main():
    journal = Path(sys.argv[1])
    dossier = Path(sys.argv[2]) if len(sys.argv) > 2 else journal.with_suffix("")
    df = lire_journal(journal)
    if df.empty:
        sys.exit(f"Aucune mesure trouvée dans {journal}")

    titres = [c[1] for c in COURBES] + ["Évaluations : entraînement (pointillés) et validation", "Rendement de test par fold (%)"]
    fig = make_subplots(rows=4, cols=2, subplot_titles=titres, horizontal_spacing=0.08, vertical_spacing=0.08)

    for i, (nom, _, repere) in enumerate(COURBES):
        ligne, col = i // 2 + 1, i % 2 + 1
        for fold, d in df.groupby("fold"):
            if nom in d:
                fig.add_trace(go.Scatter(x=d.total_timesteps, y=d[nom], name=f"fold {fold}", legendgroup=f"fold {fold}",
                                         showlegend=i == 0, line=dict(color=COULEURS[(fold - 1) % 5])), row=ligne, col=col)
        if repere is not None:
            fig.add_hline(y=repere, line_dash="dot", line_color="gray", row=ligne, col=col)

    for chemin in sorted(dossier.glob("sliding/fold_*/eval_logs/consistency_evals.csv")):
        fold = int(chemin.parts[-3].split("_")[1])
        e = pd.read_csv(chemin)
        couleur = COULEURS[(fold - 1) % 5]
        fig.add_trace(go.Scatter(x=e.timesteps, y=e.val_r, legendgroup=f"fold {fold}", showlegend=False, name=f"val fold {fold}",
                                 line=dict(color=couleur)), row=4, col=1)
        fig.add_trace(go.Scatter(x=e.timesteps, y=e.train_eval_r, legendgroup=f"fold {fold}", showlegend=False, name=f"train fold {fold}",
                                 line=dict(color=couleur, dash="dot")), row=4, col=1)

    resume = dossier / "sliding_walk_forward_summary.csv"
    if resume.exists():
        s = pd.read_csv(resume)
        fig.add_trace(go.Bar(x=[f"fold {k}" for k in s.fold], y=s.test_return_pct, showlegend=False,
                             marker_color=["#2e9e6b" if v > 0 else "#e4572e" for v in s.test_return_pct]), row=4, col=2)

    fig.update_layout(height=1200, title=f"Entraînement : {journal.name}", template="plotly_white")
    sortie = journal.with_suffix(".html")
    fig.write_html(sortie)
    print(sortie)


if __name__ == "__main__":
    main()
