# Changelog

## 1.0.0

- Interface plus claire : barre latérale en sections avec liseré sur la page ouverte, réglages regroupés en cartes,
  tuiles de chiffres colorées, message dans les tableaux vides.
- Page "Groupes" : ignorer les séances qui contiennent un mot (l'autre groupe d'un cours), avec aperçu.
- Fonctionne sans réglage propre à une école : liens `webcal://`, flux sans codes de matière,
  examens en `Exam`, repérage des laboratoires facultatif (`labo_minutes`), mail vers n'importe quelle adresse.
- Lien HyperPlanning en `http://` accepté (https essayé d'abord, avertissement sinon).
- Nettoyage du flux iCal HyperPlanning, export en fichier `.ics` ou synchronisation CalDAV.
- Fenêtre graphique (Linux, macOS, Windows), choix des cours, événements.
- Statistiques : prochaine séance, examens, avancement, chevauchements.
- Mise à jour automatique (systemd, launchd, planificateur de tâches Windows).
- Alertes par bulle du bureau et par mail (Gmail).
- Page "Mise à jour" : cherche la dernière version publiée sur GitHub et l'installe.
- Scripts d'installation et de désinstallation pour Linux, macOS et Windows.
