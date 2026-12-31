Fichiers pour relancer all@M1 sur Colab gratuit (session p2m1, terminée le 2026-11-01) ; guide : ../COMMANDES.md et ../GUIDE.md.
p2_code.tgz : code complet envoyé sur Colab, avec correctifs vitesse et mémoire et le chargement P2_FEATURE_CACHE dans train_ppo.py.
cache_features.py calcule les features sur le Mac (14,5 Go au pic) ; decoupe_envoi.sh les envoie en morceaux ; c_setup.py installe ; c_relaunch.py recolle, vérifie le md5 et lance.
watch.sh suit l'avancement, pull.sh copie les résultats ; ils utilisent la session p2m1 et se lancent depuis un dossier de résultats (ablation_colab_m1/).
feat_all_M1.pkl.gz vaut pour ces données et réglages seulement (md5 du .pkl dans c_relaunch.py) ; à recalculer si l'un d'eux change.
