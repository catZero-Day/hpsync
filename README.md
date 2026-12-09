# hpsync

Récupère l'horaire HyperPlanning (flux iCal), le nettoie et le met dans un agenda
ou dans un fichier `.ics`. Tout tourne sur votre ordinateur, sans serveur.
Fonctionne avec le lien iCal d'un HyperPlanning (testé sur celui de la HENALLUX). Les
établissements qui personnalisent le contenu de leur flux peuvent donner des résultats
différents : si quelque chose ne s'affiche pas bien, ouvrez un ticket.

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

1. Connectez-vous au site HyperPlanning de votre école.
2. Dans l'emploi du temps, cliquez sur l'icône `.ical` :

   ![Icône .ical](docs/img/etape1-icone-ical.png)

3. Dans "Synchroniser l'emploi du temps", cliquez sur "Copier l'adresse" :

   ![Copier l'adresse](docs/img/etape2-copier-adresse.png)

Le lien contient un jeton secret : ne le publiez pas. Il peut commencer par `https://`,
`webcal://` ou `http://` ; avec `http://`, hpsync essaie d'abord `https://` et prévient s'il doit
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

### Ignorer des séances par mot-clé

Quand un cours existe en plusieurs groupes et que vous n'êtes que dans l'un d'eux, la page
"Mots-clés" (ou `[[ignorer]]`) retire les séances qui contiennent un mot :

```toml
[[ignorer]]
mot = "TD2"
cours = "XX-AA101-A101"   # facultatif, sinon tous les cours
sauf_si = "TD1"           # facultatif : on garde la séance si ce mot y est aussi
```

Le mot est cherché en entier (`G1` ne trouve pas `G10`), sans tenir compte des accents ni
des majuscules, dans tout le texte de la séance : groupes, promotions, TD, mémo, salle,
enseignant. Les séances retirées disparaissent de l'agenda, des statistiques et des
chevauchements. `hpsync courses` indique combien de séances chaque règle retire.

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
Le mail passe uniquement par Gmail (mot de passe d'application) et part vers l'adresse
de votre choix. Réglages dans la page "Alertes".

## Apparence

La fenêtre est claire, sombre, ou suit l'ordinateur (réglage par défaut, vérifié toutes les
15 secondes). Le choix se fait dans la page "Apparence". Sous Windows et macOS, la barre de
titre garde la couleur du système.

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

"Certificat du serveur refusé" : hpsync vérifie les serveurs avec les certificats de votre système.
Vérifiez l'heure de l'ordinateur, puis un antivirus ou un réseau (école, VPN) qui inspecte le
chiffrement : son certificat doit être installé dans le système.

## Tests

```
pip install -e ".[test]"
pytest
```

## Licence

MIT.
