# hpsync

Récupère l'horaire HyperPlanning (flux iCal), le nettoie et le met dans un agenda
ou dans un fichier `.ics`. Tout tourne sur votre ordinateur, sans serveur.
Conçu pour l'HyperPlanning de la HENALLUX ; un autre établissement peut fonctionner si
son flux iCal a le même format.

## Installation

Python 3.11 ou plus récent est nécessaire, à installer depuis python.org (macOS : l'installeur
fournit aussi tkinter, pas besoin de Homebrew). Sous Windows, cochez "Add python.exe to PATH".

Linux et macOS :

```
curl -fsSL https://raw.githubusercontent.com/catZero-Day/hpsync/main/install.sh | sh
```

Windows (PowerShell) :

```
irm https://raw.githubusercontent.com/catZero-Day/hpsync/main/install.ps1 | iex
```

Le script installe hpsync pour l'utilisateur courant, sans droits administrateur.
Pour mettre à jour : page "Mise à jour" de la fenêtre, ou relancez le script.

Linux : la fenêtre demande tkinter (`sudo apt install python3-tk`). Pour les bulles
de notification : `sudo apt install libnotify-bin`.

## Récupérer son lien

1. Connectez-vous à https://horaires.henallux.be/hp/
2. Dans l'emploi du temps, cliquez sur l'icône `.ical` :

   ![Icône .ical](docs/img/etape1-icone-ical.png)

3. Dans "Synchroniser l'emploi du temps", cliquez sur "Copier l'adresse" :

   ![Copier l'adresse](docs/img/etape2-copier-adresse.png)

Le lien contient `icalsecurise=`. C'est un secret : ne le publiez pas. Il peut commencer par
`https://` ou `http://` ; avec `http://`, hpsync essaie d'abord `https://` et prévient s'il doit
utiliser `http://` (le lien circule alors sans chiffrement).

## Utilisation

```
hpsync gui
```

La fenêtre demande le lien, les cours suivis et l'agenda, puis s'ouvre sur l'accueil.
Sous Windows, `hpsync-gui` ouvre la fenêtre sans console.

En ligne de commande :

```
hpsync init       # configuration pas à pas
hpsync courses    # liste les matières du flux
hpsync export     # écrit un fichier .ics
hpsync sync       # met à jour un agenda CalDAV
hpsync run        # lance le mode choisi dans la config
```

Options : `--config FICHIER`, `--dry-run` (n'écrit rien), `-v`, et `--force` pour `sync`.

Le mode `sync` fonctionne avec un agenda CalDAV (iCloud, Nextcloud, Fastmail...). Créez
un agenda vide dédié, avec un mot de passe d'application. Google Agenda et Outlook.com
n'acceptent pas ce mot de passe : utilisez `export` et importez le fichier.

## Configuration

Le fichier `config.toml` est créé par `hpsync init` ou par la fenêtre. Un exemple
commenté se trouve dans `config.example.toml`.

Les matières suivies sont listées par code dans la section `[filter]`. Une matière
qui a un code différent pour le cours et l'examen se regroupe avec `[[subjects]]`.
Une séance absente de votre horaire s'ajoute avec `[[manual]]` ou depuis la page
"Cours ajoutés".

## Mise à jour automatique

```
hpsync auto on --every 6h
hpsync auto status
hpsync auto off
```

Durées : `5m` à `59m`, `1h` à `23h`, `1j` à `7j`. La tâche lance `hpsync run`
(timer systemd sous Linux, launchd sous macOS, planificateur de tâches sous Windows).

## Alertes

Un cours déplacé, ajouté ou supprimé peut déclencher une bulle sur le bureau et un mail.
Le mail passe uniquement par Gmail (mot de passe d'application) et part vers votre
adresse Gmail ou henallux.be. Réglages dans la page "Alertes".

## Sécurité

- Les mots de passe sont rangés dans le trousseau du système, pas dans la config.
- Les identifiants d'événements sont remplacés par une empreinte : le nom de l'étudiant
  n'est ni écrit dans le fichier exporté ni dans l'agenda.
- Seuls les événements créés par hpsync sont supprimés de l'agenda.
- Aucune télémétrie. Les appels réseau vont à HyperPlanning, au serveur CalDAV, à Gmail si
  vous activez le mail, et à GitHub seulement quand vous cliquez sur "Vérifier" dans la page
  "Mise à jour" (aucune donnée envoyée).

## Désinstaller

Linux et macOS :

```
curl -fsSL https://raw.githubusercontent.com/catZero-Day/hpsync/main/uninstall.sh | sh
```

Windows (PowerShell) :

```
irm https://raw.githubusercontent.com/catZero-Day/hpsync/main/uninstall.ps1 | iex
```

La configuration et l'historique sont conservés, le script indique comment les effacer.

## Problèmes

`hpsync --version` donne la version. Une erreur inattendue est notée dans `erreur.log`
(dossier de données de hpsync). Pour signaler un bug : onglet Issues du dépôt, sans jamais
coller votre lien HyperPlanning.

## Tests

```
pip install -e ".[test]"
pytest
```

## Licence

MIT.
