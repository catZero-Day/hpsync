import getpass
import os
from pathlib import Path

import keyring.errors

from . import cli, config, courses, log
from .errors import HpError


def demander(question, defaut=""):
    reponse = input(f"{question}{f' [{defaut}]' if defaut else ''} : ").strip()
    return reponse or defaut


def oui(question, defaut=True):
    reponse = input(f"{question} [{'O/n' if defaut else 'o/N'}] : ").strip().lower()
    return defaut if not reponse else reponse in ("o", "oui", "y")


def regrouper(data, events):
    """Deux codes de même nom dans le planning sont le même cours."""
    lignes = courses.inventory(events, config.from_dict(data))
    groupes = []
    for groupe in courses.same_name(lignes):
        codes = sorted(c for r in groupe for c in r["codes"])
        anciens = [x for x in data.get("subjects", []) if set(x["codes"]) & set(codes)]
        nouveau = {"codes": codes}
        nom = next((x["name"] for x in anciens if x.get("name")), None)
        if nom:
            nouveau["name"] = nom
        data["subjects"] = [x for x in data.get("subjects", []) if x not in anciens] + [nouveau]
        groupes.append((groupe[0]["name"], codes))
    return groupes


def ecrire(chemin, data):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(config.dump(data))
    if os.name == "posix":
        os.chmod(chemin, 0o600)


def choisir_matieres(data, events):
    for nom, codes in regrouper(data, events):
        print(f"{nom} : regroupé ({', '.join(codes)})")
    lignes = courses.inventory(events, config.from_dict(data))
    print("\nMatières trouvées dans le flux :")
    for i, r in enumerate(lignes, 1):
        prochaine = r["next"].strftime("%d/%m") if r["next"] else "-"
        genre = "événement" if r["evenement"] else "cours"
        labos = f", dont {r['labos']} labo{'s' if r['labos'] > 1 else ''}" if r["labos"] else ""
        print(f"  {i:2} [x] {r['name']}  ({genre}, {' + '.join(sorted(r['codes'])) or '-'}, {r['count']} {'séance' if r['count'] < 2 else 'séances'}{labos}, prochaine {prochaine})")
    saisie = input("Numéros à décocher (ceux que vous ne suivez pas), Entrée pour tout garder : ")
    retirees = set()
    for mot in saisie.replace(",", " ").split():
        if mot.isdigit() and 1 <= int(mot) <= len(lignes):
            retirees.add(int(mot) - 1)
        else:
            log.warn(f"numéro ignoré : {mot}")
    saisie = input("Numéros à ranger autrement (cours <-> événement), Entrée pour garder le classement automatique : ")
    inverses = set()
    for mot in saisie.replace(",", " ").split():
        if mot.isdigit() and 1 <= int(mot) <= len(lignes):
            inverses.add(int(mot) - 1)
        else:
            log.warn(f"numéro ignoré : {mot}")
    data["filter"] = {
        "include": [r["key"] for i, r in enumerate(lignes) if i not in retirees],
        "exclude": [r["key"] for i, r in enumerate(lignes) if i in retirees],
    }
    # on ne note que ce qui contredit le classement automatique (sans code de matière = événement)
    evenements = [r["key"] for i, r in enumerate(lignes) if i in inverses and not r["evenement"]]
    cours = [r["key"] for i, r in enumerate(lignes) if i in inverses and r["evenement"]]
    if evenements:
        data["filter"]["evenements"] = evenements
    if cours:
        data["filter"]["cours"] = cours


def configurer_caldav(data):
    print("\nUtilisez un mot de passe d'application, pas le mot de passe principal du compte.")
    dav = {
        "url": demander("Adresse du serveur CalDAV (https://...)"),
        "username": demander("Identifiant"),
        "calendar": demander("Nom de l'agenda dédié (il doit déjà exister, il sera modifié)"),
    }
    if not dav["calendar"]:
        raise HpError("le nom de l'agenda est obligatoire")
    data["caldav"] = dav
    cfg = config.from_dict(data)
    config.require_sync(cfg)
    mdp = getpass.getpass("Mot de passe d'application (saisie masquée) : ")
    try:
        config.store_password(cfg, mdp)
        print("Mot de passe rangé dans le trousseau.")
    except keyring.errors.KeyringError:
        log.warn("trousseau indisponible")
        if mdp and oui("L'écrire dans le fichier de config (lisible par vous seul) ?", False):
            dav["password"] = mdp
        else:
            print("Rien n'est enregistré, la synchro ne pourra pas se connecter.")


def run(args):
    chemin = Path(args.config) if args.config else config.default_path()
    if chemin.exists() and not oui(f"{chemin} existe déjà, l'écraser ?", False):
        return 1

    data = {"feed": {"url": getpass.getpass("Lien iCal HyperPlanning (saisie masquée) : ").strip()}}
    cfg = config.from_dict(data)
    print("Téléchargement...")
    events, _ = cli.charger(cfg)

    choisir_matieres(data, events)

    mode = demander("\nMode (export ou sync)", "export")
    if mode not in ("export", "sync"):
        raise HpError("mode inconnu")
    data["output"] = {"mode": mode}
    if mode == "export":
        # un chemin complet : la tâche automatique ne démarre pas dans le dossier où l'on est maintenant
        fichier = demander("Fichier à écrire", str(Path.home() / "horaire.ics"))
        data["output"]["file"] = str(Path(fichier).expanduser().resolve())
    else:
        configurer_caldav(data)
    couleur = demander("Couleur (vide = aucune)")
    if couleur:
        data["output"]["color"] = couleur

    ecrire(chemin, data)
    print(f"\nConfig écrite dans {chemin}. Lancez : hpsync run")
