import contextlib
import copy
import io
import queue
import re
import secrets
import sys
import textwrap
import threading
import tomllib
import webbrowser
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import keyring.errors

from . import __version__, activite, apparence, auto, cli, clean, config, courses, init, log, maj, manual, notify, stats
from .errors import HpError

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter import font as tkfont
except ImportError:
    tk = None

try:  # thème moderne (facultatif) : sans lui, l'interface garde le thème de base
    import sv_ttk
except ImportError:
    sv_ttk = None

ICLOUD = "https://caldav.icloud.com"
IMAGES = Path(__file__).parent / "img"

CIBLES = [
    ("apple", "Calendrier Apple"),
    ("google", "Google Agenda"),
    ("caldav", "Autre agenda CalDAV"),
    ("fichier", "Fichier .ics"),
]
NOMS_CIBLES = dict(CIBLES)
APPARENCES = [("systeme", "Système"), ("clair", "Clair"), ("sombre", "Sombre")]
AIDES = {
    "apple": "Créez un agenda iCloud vide et un mot de passe d'app sur appleid.apple.com.",
    "google": "Importez le fichier dans Google Agenda (Paramètres, Importer et exporter).",
    "caldav": "Créez un agenda vide et un mot de passe d'application.",
    "fichier": "",
}

CLAIR = {
    "fond": "#fafafa", "lateral": "#f5f5f7", "lat_actif": "#e2e2e8", "lat_survol": "#ebebf0", "lat_titre": "#86868b",
    "texte": "#1d1d1f", "gris": "#6e6e73", "bordure": "#e5e5ea", "tuile": "#f5f5f7", "zebre": "#f1f3f8", "survol": "#dce6f7",
    "passe": "#e4e8f0", "bleu": "#0071e3", "bleu_fonce": "#005bb5", "vert": "#248a3d", "orange": "#b25000",
}
SOMBRE = {
    "fond": "#1c1c1c", "lateral": "#252527", "lat_actif": "#3a3a3d", "lat_survol": "#2f2f32", "lat_titre": "#8e8e93",
    "texte": "#f5f5f7", "gris": "#98989d", "bordure": "#3a3a3c", "tuile": "#2a2a2c", "zebre": "#242426", "survol": "#2b3a55",
    "passe": "#3a3a3d", "bleu": "#0a84ff", "bleu_fonce": "#0a6fd6", "vert": "#30d158", "orange": "#ff9f0a",
}
PALETTES = {"clair": CLAIR, "sombre": SOMBRE}
C = SimpleNamespace(**CLAIR)  # la palette en cours : la fenêtre la change quand le thème change


def choisir_palette(mode):
    C.__dict__.update(PALETTES[mode])



class TrousseauIndisponible(HpError):
    pass


def lire(chemin):
    try:
        return tomllib.loads(Path(chemin).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class Appli:
    """Ce que la fenêtre sait de la config, en mémoire jusqu'à l'enregistrement."""

    def __init__(self, chemin):
        self.chemin = Path(chemin)
        self.data = config.normaliser(lire(chemin))
        self.illisible = self.chemin.exists() and not self.data
        self.events = None
        self.cles = set()
        self.defauts = {}

    @property
    def configuree(self):
        d = self.data
        return bool(d.get("feed") and d.get("output") and "filter" in d)


def _lignes(app):
    """Les matières du flux, de la plus fournie en séances à la moins fournie."""
    cfg = config.from_dict(app.data)
    lignes = courses.inventory(app.events, cfg)
    app.cles = {r["key"] for r in lignes}
    app.defauts = {r["key"]: not r["codes"] for r in lignes}  # ce que HyperPlanning laisse deviner : sans code = événement
    lignes.sort(key=lambda r: (-r["count"], courses.plain(r["name"])))
    return [
        {
            "key": r["key"],
            "nom": r["name"],
            "coche": r["status"] != "exclu",
            "nouveau": r["status"] == "nouveau" and app.configuree,
            "seances": r["count"],
            "evenement": r["evenement"],
            "sans_labo": r["key"] in cfg.no_labs,
            "labos": r["labos"],
            "prochaine": r["next"],
        }
        for r in lignes
    ]


def texte_seances(n):
    return f"{n} séance{'s' if n > 1 else ''}"


def charger_flux(app, url=None):
    """url : le lien saisi, sinon celui de la config."""
    if url is None:
        url = app.data.get("feed", {}).get("url", "")
    url = config.normaliser_lien(url)
    cfg = config.from_dict({"feed": {"url": url}})
    events, _ = cli.charger(cfg)
    data = copy.deepcopy(app.data)
    data["feed"] = {"url": url}
    init.regrouper(data, events)
    app.data, app.events = data, events
    return _lignes(app)


def enregistrer_lien(app, url):
    lignes = charger_flux(app, url)
    if app.configuree:
        init.ecrire(app.chemin, app.data)
    return lignes


def conflits(app, exclure):
    """Séances qui se chevauchent si on exclut ces cours."""
    cfg = config.from_dict(app.data)
    exclus = set(exclure)
    tout = cli.ajouter_manuel(app.events, cfg)
    gardes = [e for e in tout if e.kind == "ferie" or e.manuel or (courses.key(e, cfg) not in exclus and not courses.ignoree(e, cfg))]
    return [f"{clean.when(a.start, cfg.tz)}  {a.subject()[1]} / {b.subject()[1]}" for a, b in courses.conflicts(gardes, cfg)]


def _ecrire_data(app, data):
    config.from_dict(data)
    app.data = data
    if app.configuree:
        init.ecrire(app.chemin, data)


def sauver_manuel(app, brut, index=None):
    """Ajoute un cours saisi à la main, ou remplace celui d'indice index."""
    liste = list(app.data.get("manual", []))
    brut = dict(brut)
    if index is not None:
        brut["id"] = liste[index]["id"]
    else:
        brut["id"] = secrets.token_hex(4)
    entree = manual.valider(brut)
    if index is None:
        liste.append(entree)
    else:
        liste[index] = entree
    data = copy.deepcopy(app.data)
    data["manual"] = liste
    _ecrire_data(app, data)


def supprimer_manuel(app, index):
    data = copy.deepcopy(app.data)
    del data["manual"][index]
    _ecrire_data(app, data)


TOUS_LES_COURS = "Tous les cours"


def apercu_regle(app, brut):
    """Ce que ferait cette règle seule : (séances ignorées, séances concernées, premiers exemples)."""
    regle = config.regles_ignorer([brut])[0]
    cfg = config.from_dict({**app.data, "ignorer": []})
    concernees = [e for e in (app.events or []) if e.kind != "ferie" and not e.manuel and (not regle["cours"] or courses.key(e, cfg) == regle["cours"])]
    ignorees = sorted((e for e in concernees if courses.correspond(e, regle, cfg)), key=lambda e: courses._instant(e.start))
    exemples = [f"{clean.when(e.start, cfg.tz)}  {e.subject()[1]}" for e in ignorees[:3]]
    return len(ignorees), len(concernees), exemples


def sauver_regle(app, brut):
    """Ajoute une règle : ignorer les séances qui contiennent un mot (un groupe, par exemple)."""
    regle = config.regles_ignorer([brut])[0]
    data = copy.deepcopy(app.data)
    data["ignorer"] = [*data.get("ignorer", []), regle]
    _ecrire_data(app, data)


def supprimer_regle(app, index):
    data = copy.deepcopy(app.data)
    del data["ignorer"][index]
    if not data["ignorer"]:
        del data["ignorer"]
    _ecrire_data(app, data)


def enregistrer_apparence(app, choix):
    """Retient le thème de la fenêtre. « Système » est le réglage par défaut : on n'écrit rien."""
    if choix not in apparence.MODES:
        raise HpError("apparence inconnue")
    data = copy.deepcopy(app.data)
    if choix == "systeme":
        data.pop("interface", None)
    else:
        data["interface"] = {"theme": choix}
    _ecrire_data(app, data)


def enregistrer_alertes(app, corps):
    """Enregistre les réglages d'alerte. Le mot de passe du mail va dans le trousseau."""
    notif = {k: v for k, v in corps.items() if k in notify.DEFAUTS}
    mdp = str(corps.get("smtp_mot_de_passe", ""))
    notif["smtp_mot_de_passe"] = ""
    valide = notify.valider(notif)
    ancien = app.data.get("notify", {})
    if valide["mail"]:
        meme_compte = all(ancien.get(k) == valide[k] for k in ("smtp_utilisateur",))
        if mdp:
            try:
                notify.stocker_mot_de_passe(valide, mdp)
            except keyring.errors.KeyringError:
                if not corps.get("dans_config"):
                    raise TrousseauIndisponible("trousseau indisponible") from None
                valide["smtp_mot_de_passe"] = mdp
        elif meme_compte and ancien.get("smtp_mot_de_passe"):
            valide["smtp_mot_de_passe"] = ancien["smtp_mot_de_passe"]
        else:
            notify.mot_de_passe(valide)  # lève HpError si aucun mot de passe n'est connu
        valide["mdp_enregistre"] = True
    else:
        valide["mdp_enregistre"] = bool(ancien.get("mdp_enregistre"))
    data = copy.deepcopy(app.data)
    data["notify"] = valide
    _ecrire_data(app, data)


def tester_bulle(corps):
    notify.bulle("hpsync", "Test de notification", bool(corps.get("son", True)))
    return "Test envoyé : regardez si une bulle apparaît."


def tester_mail(corps):
    """Envoie un mail d'essai avec les réglages saisis, sans rien enregistrer."""
    notif = {k: v for k, v in corps.items() if k in notify.DEFAUTS}
    mdp = str(corps.get("smtp_mot_de_passe", ""))
    notif.update(mail=True, smtp_mot_de_passe="")
    valide = notify.valider(notif)
    notify.courriel(valide, "hpsync : essai", ["Ceci est un mail de test de hpsync. Tout fonctionne."], mdp=mdp)
    return f"Mail de test envoyé à {valide['mail_a']}."


def historique_texte():
    liste = notify.lire_historique()
    if not liste:
        return ""
    blocs = []
    for entree in liste[:10]:
        jour = _fr(str(entree.get("date", ""))[:10])
        heure = str(entree.get("date", ""))[11:16]
        details = "\n".join(textwrap.indent(str(x), "  ") for x in entree.get("lignes", [])[:10])
        blocs.append(f"{jour} {heure}  {entree.get('resume', '')}" + (f"\n{details}" if details else ""))
    return "\n\n".join(blocs)


COURS, SANS_LABO, EVENEMENT = "Cours", "Cours sans labo", "Événement"
GENRES = [COURS, SANS_LABO, EVENEMENT]


def choisir_cours(app, exclure, genres=None):
    """exclure : les matières décochées. genres : matière -> Cours, Cours sans labo ou Événement
    (None : on garde le classement déjà enregistré). On ne note que ce qui contredit le classement automatique."""
    exclure = {str(k) for k in exclure}
    if not exclure <= app.cles:
        raise HpError("matière inconnue dans la sélection")
    if app.cles == exclure:
        raise HpError("Cochez au moins un cours.")
    filtre = {"include": sorted(app.cles - exclure), "exclude": sorted(exclure)}
    if genres is None:
        ancien = app.data.get("filter", {})
        filtre.update({k: ancien[k] for k in ("evenements", "cours", "sans_labo") if ancien.get(k)})
    else:
        if not set(genres) <= app.cles or not set(genres.values()) <= set(GENRES):
            raise HpError("matière inconnue dans la sélection")
        evenement = {k for k in app.cles if genres.get(k, EVENEMENT if app.defauts.get(k) else COURS) == EVENEMENT}
        forces = {
            "evenements": sorted(k for k in evenement if not app.defauts.get(k)),
            "cours": sorted(k for k in app.cles - evenement if app.defauts.get(k)),
            "sans_labo": sorted(k for k, g in genres.items() if g == SANS_LABO),
        }
        filtre.update({k: v for k, v in forces.items() if v})
    app.data["filter"] = filtre
    if app.configuree:
        init.ecrire(app.chemin, app.data)


def enregistrer_agenda(app, corps):
    cible = corps.get("cible")
    if cible not in NOMS_CIBLES:
        raise HpError("choisissez un agenda")
    if "filter" not in app.data:
        raise HpError("choisissez d'abord vos cours")
    mode = "sync" if cible in ("apple", "caldav") else "export"

    data = copy.deepcopy(app.data)
    sortie = dict(data.get("output", {}))
    sortie.update(mode=mode, cible=cible)
    data["output"] = sortie
    mdp = ""
    if mode == "export":
        sortie["file"] = str(corps.get("fichier") or "").strip() or str(Path.home() / "horaire.ics")
        data.pop("caldav", None)
        config.from_dict(data)
    else:
        dav = corps.get("caldav", {})
        nouveau = {
            "url": ICLOUD if cible == "apple" else str(dav.get("url", "")).strip(),
            "username": str(dav.get("username", "")).strip(),
            "calendar": str(dav.get("calendar", "")).strip(),
        }
        ancien = app.data.get("caldav", {})
        meme_compte = bool(ancien) and all(ancien.get(k) == nouveau[k] for k in ("url", "username"))
        data["caldav"] = nouveau
        cfg = config.from_dict(data)
        config.require_sync(cfg)
        mdp = config.nettoyer_mdp(nouveau["url"], dav.get("password", ""))
        if not mdp and not meme_compte:
            raise HpError("Mot de passe d'application manquant.")
        if not mdp and ancien.get("password"):
            nouveau["password"] = ancien["password"]
        if mdp:
            try:
                config.store_password(cfg, mdp)
            except keyring.errors.KeyringError:
                if not dav.get("dans_config"):
                    raise TrousseauIndisponible("trousseau indisponible") from None
                nouveau["password"] = mdp
    app.data = data
    init.ecrire(app.chemin, data)
    return {}


def lancer(app, simulation):
    class Args:
        config = str(app.chemin)
        dry_run = bool(simulation)
        force = False
        verbose = False
        notifier = False

    tampon = io.StringIO()
    with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
        try:
            cli.cmd_run(Args)
        except HpError as e:
            print(f"erreur : {e}")
        except Exception as e:
            print(f"erreur inattendue : {type(e).__name__}")
    return tampon.getvalue().strip()


def _fr(iso):
    """AAAA-MM-JJ vers JJ/MM/AAAA, tel quel si ce n'est pas une date."""
    return "/".join(reversed(iso.split("-"))) if iso.count("-") == 2 else iso


ETATS = {
    "ok": "Mise à jour réussie",
    "inchange": "Rien de nouveau",
    "premier": "Première synchronisation",
    "repare": "Agenda réparé",
    "migration": "Agenda remis à niveau",
    "erreur": "Échec",
}


def depuis(iso, maintenant=None):
    """'il y a 5 minutes', 'aujourd'hui à 14:02', 'hier à 09:00' ou la date."""
    try:
        moment = datetime.fromisoformat(str(iso))
    except ValueError:
        return "jamais"
    maintenant = maintenant or datetime.now(moment.tzinfo)
    minutes = int((maintenant - moment).total_seconds() // 60)
    if minutes < 1:
        return "à l'instant"
    if minutes < 60:
        return f"il y a {minutes} minute{'s' if minutes > 1 else ''}"
    heure = f"{moment:%H:%M}"
    jours = (maintenant.date() - moment.date()).days
    if jours == 0:
        return f"aujourd'hui à {heure}"
    if jours == 1:
        return f"hier à {heure}"
    return f"le {moment:%d/%m/%Y} à {heure}"


def _compteurs(e):
    morceaux = [f"{e[k]} {nom}" for k, nom in (("crees", "ajouté"), ("modifies", "modifié"), ("supprimes", "supprimé")) if e.get(k)]
    return ", ".join(morceaux) if morceaux else "aucun changement"


def tableau_de_bord(maintenant=None):
    """Tout ce que l'accueil affiche, en texte : dernier passage et dernier changement."""
    journal = activite.lire()
    dernier = journal["dernier"]
    if dernier:
        quand = depuis(dernier["date"], maintenant)
        etat = ETATS.get(dernier["etat"], dernier["etat"])
        detail = dernier["message"] if dernier["etat"] == "erreur" else _compteurs(dernier)
    else:
        quand, etat, detail = "jamais", "", ""
    changement = journal["dernier_changement"]
    return {
        "derniere": quand,
        "etat": etat,
        "detail": detail,
        "dernier_changement": depuis(changement["date"], maintenant) if changement else "aucun",
        "derniers": journal["derniers"][:8],
    }


def charger_evenements(app):
    """Télécharge l'horaire pour les statistiques, sans toucher à la configuration."""
    cfg = config.from_dict({"feed": {"url": app.data.get("feed", {}).get("url", "")}})
    events, _ = cli.charger(cfg)
    app.events = events


def statistiques(app, aujourdhui=None):
    """Chiffres sur les séances réellement suivies (cours gardés et séances ajoutées)."""
    cfg = config.from_dict(app.data)
    tout = cli.ajouter_manuel(app.events or [], cfg)
    gardes = [e for e in tout if e.kind != "ferie" and (e.manuel or (courses.status(courses.key(e, cfg), cfg) != "exclu" and not courses.ignoree(e, cfg)))]
    return stats.calculer(gardes, cfg, aujourdhui)


# Taille minimale de la fenêtre : les tableaux sont calculés pour tenir dedans sans toucher aux colonnes.
LARGEUR_MIN = 1400
HAUTEUR_MIN = 860
LARGEUR_TABLE = LARGEUR_MIN - 270 - 80 - 40  # barre latérale, marges de la page, défilement et bordures
GRAPH_H = 130  # hauteur de départ : le canevas prend ensuite la place disponible
GRAPH_L = 300
def colonnes_cours(labos):
    """La colonne des laboratoires n'existe que si l'étudiant a choisi de les repérer (filter.labo_minutes)."""
    return [
        ("suivi", "Suivi", 5, "center", False),
        ("nom", "Matière", 24, "w", False),
        ("seances", "Séances", 8, "e", False),
        *([("labos", "Labos", 6, "e", False)] if labos else []),
        ("prochaine", "Prochaine", 9, "center", False),
        ("genre", "Genre", 16, "w", False),
        ("vide", "", 1, "w", True),
    ]


def jour_court(jour):
    """'vendredi 11/12' devient 'ven 11/12'."""
    nom, _, date_ = jour.partition(" ")
    return f"{nom[:3]} {date_}"


def salle_courte(salle):
    """'A.1.01, A.1.02' devient 'A.1.01 +1'."""
    salles = [x.strip() for x in re.split(r",| - ", salle) if x.strip()]
    return salles[0] + (f" +{len(salles) - 1}" if len(salles) > 1 else "") if salles else ""


def _nombre(v):
    return f"{v:g}".replace(".", ",")


PAS_BARRE = 38  # hauteur d'une ligne du graphique d'avancement
EPAISSEUR = 10  # épaisseur d'une barre
ECART = 24  # espace entre le nom, la barre et les chiffres


def _tronque(texte, place, mesure):
    """Le texte, raccourci avec des points de suspension s'il dépasse la place."""
    if mesure(texte) <= place:
        return texte
    while texte and mesure(texte + "\u2026") > place:
        texte = texte[:-1]
    return texte.rstrip() + "\u2026"


def _barre(canevas, x0, x1, y, couleur):
    """Une barre aux bouts arrondis, d'au moins son épaisseur."""
    rayon = EPAISSEUR // 2
    x1 = max(x1, x0 + EPAISSEUR)
    canevas.create_line(x0 + rayon, y, x1 - rayon, y, width=EPAISSEUR, fill=couleur, capstyle="round")


def avancement(canevas, lignes, largeur=None, mesure=None):
    """Une barre par cours : le nom à gauche, la part des heures déjà faites au milieu, les chiffres alignés à droite.
    mesure : largeur en pixels d'un texte (celle de la police de la fenêtre par défaut)."""
    canevas.delete("all")
    if not lignes:
        return
    largeur = largeur or GRAPH_L
    brut = mesure or tkfont.nametofont("TkDefaultFont").measure

    def px(texte):
        return int(brut(texte))

    heures = [f"{_nombre(c['faites'])} / {_nombre(c['heures'])} h" for c in lignes]
    pourcents = [f"{c['pct']} %" for c in lignes]
    larg_h, larg_p = max(px(t) for t in heures), max(px(t) for t in pourcents)
    larg_nom = min(max(px(c["nom"]) for c in lignes), max(largeur * 2 // 5, 120))
    x0 = larg_nom + ECART
    x_h = largeur - larg_p - ECART // 2  # bord droit des heures
    x1 = max(x_h - larg_h - ECART, x0 + 60)  # fin de la piste
    for i, c in enumerate(lignes):
        y = 20 + i * PAS_BARRE
        canevas.create_text(0, y, text=_tronque(c["nom"], larg_nom, px), anchor="w", fill=C.texte, font="TkDefaultFont")
        _barre(canevas, x0, x1, y, C.passe)
        if c["pct"]:
            fait = x0 + (x1 - x0) * min(c["pct"], 100) / 100
            _barre(canevas, x0, fait, y, C.vert if c["pct"] >= 100 else C.bleu)
        canevas.create_text(x_h, y, text=heures[i], anchor="e", fill=C.gris, font="TkDefaultFont")
        canevas.create_text(largeur, y, text=pourcents[i], anchor="e", fill=C.vert if c["pct"] >= 100 else C.texte, font="TkDefaultFont")
    canevas.configure(height=len(lignes) * PAS_BARRE + 16)


def dans(minutes, en_cours=False):
    """'en cours', 'dans 25 min', 'dans 3 h 05', 'demain', 'dans 4 jours'."""
    if en_cours:
        return "en cours"
    if minutes < 60:
        return f"dans {minutes} min"
    if minutes < 24 * 60:
        return f"dans {minutes // 60} h {minutes % 60:02d}"
    jours = minutes // (24 * 60)
    return "dans 1 jour" if jours == 1 else f"dans {jours} jours"


def court_texte(texte, n):
    return texte if len(texte) <= n else texte[: n - 1].rstrip() + "\u2026"


class Fenetre:
    def __init__(self, app):
        self.app = app
        self.occupe = False
        self.cases = {}
        self.genres = {}
        self.infos = {}
        self.ordre_cours = []
        self.cours_ok = False
        self.premiere = False
        self.photos = []
        self.actions = []
        self.racine = tk.Tk()
        self.racine.report_callback_exception = self._erreur_inattendue
        self.compact = self.racine.winfo_screenheight() < 900
        self.racine.title("hpsync")
        self.racine.minsize(min(LARGEUR_MIN, self.racine.winfo_screenwidth()), min(HAUTEUR_MIN, self.racine.winfo_screenheight()))
        self._centrer()
        self.themables, self.tables = [], []  # widgets tk à recolorer au changement de thème, tableaux à réétiqueter
        self.theme = tk.StringVar(value=apparence.choix_valide(app.data.get("interface", {}).get("theme")))
        self._styles()

        self.lien = tk.StringVar()
        self.lien_stocke = ""
        self.cible = tk.StringVar(value="apple")
        self.fichier = tk.StringVar(value=str(Path.home() / "horaire.ics"))
        self.serveur = tk.StringVar()
        self.utilisateur = tk.StringVar()
        self.agenda = tk.StringVar()
        self.mdp = tk.StringVar()
        self.sortie_utilisee = False
        self.message = tk.StringVar()
        self.maj_etat = tk.StringVar(value="Cliquez sur Vérifier pour chercher une nouvelle version.")
        self.maj_tag = None
        self.al_bulle = tk.BooleanVar(value=True)
        self.al_son = tk.BooleanVar(value=True)
        self.al_mail = tk.BooleanVar(value=False)
        self.al_user = tk.StringVar()
        self.al_mdp = tk.StringVar()
        self.al_a = tk.StringVar()
        self.alerte = tk.StringVar()
        self.statut = tk.StringVar()
        self.freq = tk.StringVar(value="Toutes les 6 heures")
        self.auto_actif = tk.BooleanVar(value=False)
        self.auto_statut = tk.StringVar()
        self.tuiles = {}
        self.stat_tuiles = {}
        self.labos = bool(app.data.get("filter", {}).get("labo_minutes"))  # repérage des labos choisi dans la config
        self.genres_possibles = GENRES if self.labos else [g for g in GENRES if g != SANS_LABO]
        self.col_genre = "#6" if self.labos else "#5"
        self.stat_resume = tk.StringVar()

        self.racine.columnconfigure(1, weight=1)
        self.racine.rowconfigure(0, weight=1)
        self._lateral()
        self.contenu = ttk.Frame(self.racine, padding=(40, 24 if self.compact else 40, 40, 8 if self.compact else 16))
        self.contenu.grid(row=0, column=1, sticky="nsew")
        self.contenu.columnconfigure(0, weight=1)
        self.contenu.rowconfigure(0, weight=1)
        self.pages = {
            "accueil": self._page_accueil(),
            "cours": self._page_cours(),
            "mots": self._page_mots(),
            "stats": self._page_stats(),
            "manuel": self._page_manuel(),
            "alertes": self._page_alertes(),
            "agenda": self._page_agenda(),
            "apparence": self._page_apparence(),
            "lien": self._page_lien(),
            "maj": self._page_maj(),
        }
        ttk.Label(self.contenu, textvariable=self.statut, style="Sous.TLabel").grid(row=1, column=0, sticky="w", pady=(8, 0))

        self.lien_stocke = app.data.get("feed", {}).get("url", "")
        self._maj_info_lien()
        self._preremplir()
        self._maj_cible()
        self._aller("accueil" if app.configuree else "lien")
        self.racine.after(15000, self._suivre_systeme)
        if app.illisible:
            messagebox.showwarning("hpsync", "La config existante est illisible, elle sera remplacée à l'enregistrement.")

    def _erreur_inattendue(self, type_erreur, erreur, _trace):
        """Sans console (hpsync-gui), une erreur dans la fenêtre passerait inaperçue : on la montre et on la note."""
        fichier = log.crash(erreur)
        with contextlib.suppress(tk.TclError):
            messagebox.showerror("hpsync", f"Erreur inattendue ({type_erreur.__name__})." + (f"\nDétails dans {fichier}" if fichier else ""))

    # apparence

    def _styles(self):
        s = ttk.Style()
        self._theme_ttk(s)
        taille = 10 if self.compact else 11  # petit écran : texte plus compact
        for nom in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "SunValleyBodyFont", "SunValleyCaptionFont"):
            try:
                tkfont.nametofont(nom).configure(size=taille)
            except tk.TclError:
                pass
        base = tkfont.nametofont("TkDefaultFont")
        gras = base.copy()
        gras.configure(weight="bold")
        titre = base.copy()
        titre.configure(size=24, weight="bold")
        souligne = base.copy()
        souligne.configure(underline=True)
        tableau = base.copy()
        tableau.configure(size=10)
        entete = tableau.copy()
        entete.configure(weight="bold")
        grand = base.copy()
        grand.configure(size=16, weight="bold")
        tuile = base.copy()
        tuile.configure(size=20, weight="bold")
        petit = base.copy()
        petit.configure(size=9, weight="bold")
        # créées une seule fois : un widget qui garde le nom d'une police supprimée perdrait sa mise en forme
        self.polices = {"grand": grand, "gras": gras, "titre": titre, "souligne": souligne, "tableau": tableau, "entete": entete, "tuile": tuile, "petit": petit}
        self._couleurs_ttk(s)

    def _mode_effectif(self):
        """clair ou sombre. Sans sv-ttk, seul le thème clair existe."""
        return apparence.effectif(self.theme.get()) if sv_ttk is not None else "clair"

    def _theme_ttk(self, s):
        self.mode = self._mode_effectif()
        choisir_palette(self.mode)
        moderne = False
        if sv_ttk is not None:
            try:
                sv_ttk.set_theme("dark" if self.mode == "sombre" else "light")
                moderne = True
            except (tk.TclError, RuntimeError):
                moderne = False
        if not moderne:
            try:
                s.theme_use("clam")
            except tk.TclError:
                pass
        self.moderne = moderne
        if not moderne:  # thème de base : seul le clair existe, sur fond blanc
            self.mode = "clair"
            choisir_palette("clair")
            C.fond = "#ffffff"
        self.fond = C.fond
        self.racine.configure(background=self.fond)

    def _couleurs_ttk(self, s):
        """Les styles qui dépendent des couleurs : à refaire à chaque changement de thème (ils sont propres à chaque thème)."""
        f = self.polices
        s.configure("Titre.TLabel", font=f["titre"])
        s.configure("Sous.TLabel", foreground=C.gris)
        s.configure("Section.TLabel", font=f["gras"])
        s.configure("Lien.TLabel", foreground=C.bleu, font=f["souligne"])
        s.configure("Ok.TLabel", foreground=C.vert)
        s.configure("Alerte.TLabel", foreground=C.orange)
        if not self.moderne:
            s.configure(".", background="#ffffff", foreground=C.texte)
            s.configure("TFrame", background="#ffffff")
            s.configure("TLabel", background="#ffffff")
            s.configure("TButton", padding=(16, 9))
            s.configure("Accent.TButton", background=C.bleu, foreground="#ffffff", padding=(20, 10))
            s.map(
                "Accent.TButton",
                background=[("disabled", "#a9bfe3"), ("active", C.bleu_fonce)],
                foreground=[("disabled", "#ffffff")],
            )
            for nom in ("TCheckbutton", "TRadiobutton"):
                s.configure(nom, background="#ffffff")
                s.map(nom, background=[("active", "#ffffff")])
            s.configure("Treeview", background="#ffffff", fieldbackground="#ffffff", foreground=C.texte)
            s.map("Treeview", background=[("selected", C.bleu)], foreground=[("selected", "#ffffff")])
            s.configure("TEntry", padding=7, fieldbackground="#ffffff")
            s.configure("TCombobox", padding=6)
        # les lignes d'un tableau doivent être plus hautes que la police, sinon le texte est coupé
        s.configure("Treeview", font=f["tableau"], rowheight=f["tableau"].metrics("linespace") + 14)
        s.configure("Treeview.Heading", padding=(8, 6), font=f["entete"])
        s.configure("Toolbutton", padding=(10, 6))

    def _t(self, widget, **options):
        """Colore un widget tk avec la palette (option -> nom de couleur) et le retient pour le recolorer au changement de thème."""
        self.themables.append((widget, options))
        widget.configure(**{o: getattr(C, k) for o, k in options.items()})
        return widget

    def _appliquer_theme(self):
        """Change le thème à chaud. Sans effet si le thème affiché est déjà le bon."""
        if self._mode_effectif() == self.mode:
            return
        s = ttk.Style()
        self._theme_ttk(s)
        self._couleurs_ttk(s)
        for widget, options in self.themables:
            widget.configure(**{o: getattr(C, k) for o, k in options.items()})
        for table in self.tables:
            self._etiquettes_table(table)
        self._maj_nav()
        for nom, (canevas, dessin) in self.graphes.items():
            largeur = canevas.winfo_width()
            dessin(canevas, self.donnees_graphes.get(nom), largeur if largeur > 1 else None)

    def _suivre_systeme(self):
        """En mode Système, la fenêtre suit l'ordinateur quand il passe du clair au sombre."""
        if self.theme.get() == "systeme":
            self._appliquer_theme()
        self.racine.after(15000, self._suivre_systeme)

    def _etiquettes_table(self, table):
        table.tag_configure("alterne", background=C.zebre)
        table.tag_configure("survol", background=C.survol)
        table.tag_configure("decoche", foreground=C.gris)

    def _centrer(self):
        self.racine.update_idletasks()
        sw, sh = self.racine.winfo_screenwidth(), self.racine.winfo_screenheight()
        largeur, hauteur = min(1400, int(sw * 0.92)), min(940, int(sh * 0.92))
        self.racine.geometry(f"{largeur}x{hauteur}+{(sw - largeur) // 2}+{(sh - hauteur) // 3}")

    def _lateral(self):
        self.lateral = self._t(tk.Frame(self.racine, width=270), bg="lateral")
        self.lateral.grid(row=0, column=0, sticky="ns")
        self.lateral.grid_propagate(False)  # la largeur reste celle de la barre, quel que soit le texte
        self.lateral.columnconfigure(0, weight=1)
        self._t(tk.Label(self.lateral, text="hpsync", font=self.polices["grand"], anchor="w"), bg="lateral", fg="texte").grid(row=0, column=0, sticky="ew", padx=28, pady=(30, 14))
        self.nav, self.nav_cadres = {}, {}
        for nom in ("accueil", "cours", "mots", "stats", "manuel", "alertes", "agenda", "apparence", "lien", "maj"):
            cadre = tk.Frame(self.lateral, bg=C.lateral)
            lab = self._t(tk.Label(cadre, anchor="w", padx=14, pady=8, font="TkDefaultFont"), fg="texte")  # le fond de ces deux-là suit l'état : _peindre_nav
            lab.pack(fill="x", expand=True)
            for morceau in (cadre, lab):
                morceau.bind("<Button-1>", lambda e, n=nom: self._nav(n))
                morceau.bind("<Enter>", lambda e, n=nom: self._survol_nav(n, True))
                morceau.bind("<Leave>", lambda e, n=nom: self._survol_nav(n, False))
            self.nav[nom] = lab
            self.nav_cadres[nom] = cadre
        self.nav_titres = {
            titre: self._t(tk.Label(self.lateral, text=titre, anchor="w", padx=28, font=self.polices["petit"]), bg="lateral", fg="lat_titre")
            for titre in ("Horaire", "Réglages", "Installation")
        }
        self._t(tk.Frame(self.lateral, width=1), bg="bordure").place(relx=1.0, rely=0, relheight=1, anchor="ne")  # fin trait de séparation, créé en dernier : il reste au-dessus

    def _peindre_nav(self, nom, etat):
        """etat : actif (page ouverte), survol ou repos."""
        fond = {"actif": C.lat_actif, "survol": C.lat_survol}.get(etat, C.lateral)
        self.nav_cadres[nom].configure(bg=fond)
        self.nav[nom].configure(bg=fond)

    def _survol_nav(self, nom, dedans):
        if self.app.configuree and nom != self.page:
            self._peindre_nav(nom, "survol" if dedans else "repos")

    def _maj_nav(self):
        configuree = self.app.configuree
        sections = (
            [(None, ["accueil"]), ("Horaire", ["cours", "mots", "manuel", "stats"]), ("Réglages", ["alertes", "agenda", "apparence", "lien", "maj"])]
            if configuree
            else [("Installation", ["lien", "cours", "agenda"])]
        )
        textes = (
            {"accueil": "Accueil", "cours": "Mes cours", "mots": "Mots-clés", "stats": "Statistiques", "manuel": "Cours ajoutés", "alertes": "Alertes", "agenda": "Agenda", "apparence": "Apparence", "lien": "Lien", "maj": "Mise à jour"}
            if configuree
            else {"lien": "1   Lien", "cours": "2   Cours", "agenda": "3   Agenda"}
        )
        for cadre in self.nav_cadres.values():
            cadre.grid_remove()
        for titre in self.nav_titres.values():
            titre.grid_remove()
        ligne = 1
        for titre, noms in sections:
            if titre:
                self.nav_titres[titre].grid(row=ligne, column=0, sticky="ew", pady=(18, 4))
                ligne += 1
            for nom in noms:
                self.nav[nom].configure(text=textes[nom], cursor="hand2" if configuree else "arrow")
                self._peindre_nav(nom, "actif" if nom == self.page else "repos")
                self.nav_cadres[nom].grid(row=ligne, column=0, sticky="ew", padx=10, pady=1)
                ligne += 1

    def _nav(self, nom):
        if self.app.configuree and not self.occupe:
            self._aller(nom)

    # pages

    def _page(self, titre, sous=""):
        p = ttk.Frame(self.contenu)
        p.columnconfigure(0, weight=1)
        ttk.Label(p, text=titre, style="Titre.TLabel").grid(row=0, column=0, sticky="w")
        if sous:
            lab = ttk.Label(p, text=sous, style="Sous.TLabel")
            lab.grid(row=1, column=0, sticky="w", pady=(4, 0))
            p.bind("<Configure>", lambda e: self._renvoi(lab, e.width - 20, 200))
        p.grid(row=0, column=0, sticky="nsew")
        return p

    def _carte(self, parent):
        """Un cadre à fin contour qui regroupe des réglages. Même fond que la page : les widgets ttk y sont à leur place."""
        return self._t(tk.Frame(parent, highlightthickness=1, padx=18, pady=14), bg="fond", highlightbackground="bordure", highlightcolor="bordure")

    def _vide(self, table, texte):
        """Un tableau sans ligne ne doit pas avoir l'air cassé : un mot au milieu explique pourquoi."""
        return ttk.Label(table, text=texte, style="Sous.TLabel")

    @staticmethod
    def _montrer_vide(indice, vide):
        if vide:
            indice.place(relx=0.5, rely=0.3, anchor="center")
        else:
            indice.place_forget()

    def _bas(self, page, ligne):
        bas = ttk.Frame(page)
        bas.grid(row=ligne, column=0, sticky="e", pady=(16, 0))
        return bas

    def _page_lien(self):
        p = self._page("Lien", "Collez le lien iCal de votre emploi du temps.")

        images = ttk.Frame(p)
        images.grid(row=3, column=0, sticky="w", pady=(20, 16))
        for colonne, (fichier, legende) in enumerate([("etape1.png", "1. Cliquez sur .ical"), ("etape2.png", "2. Copier l'adresse")]):
            case = self._carte(images)
            case.grid(row=0, column=colonne, padx=(0, 20), sticky="n")
            try:
                photo = tk.PhotoImage(file=str(IMAGES / fichier))
            except tk.TclError:
                photo = None
            if photo is not None:
                self.photos.append(photo)  # sans cette référence, Tk efface l'image
                ttk.Label(case, image=photo).pack()
            ttk.Label(case, text=legende, style="Sous.TLabel").pack(pady=(6, 0))

        saisie = ttk.Frame(p)
        saisie.grid(row=4, column=0, sticky="ew")
        saisie.columnconfigure(0, weight=1)
        champ = ttk.Entry(saisie, textvariable=self.lien, show="*")
        champ.grid(row=0, column=0, sticky="ew")
        champ.bind("<Return>", lambda e: self._valider_lien())
        ttk.Button(saisie, text="Coller", command=lambda: self._coller(self.lien)).grid(row=0, column=1, padx=(10, 0))
        self.info_lien = tk.StringVar()
        ttk.Label(saisie, textvariable=self.info_lien, style="Sous.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Label(p, textvariable=self.message, style="Ok.TLabel").grid(row=5, column=0, sticky="w", pady=(8, 0))
        p.rowconfigure(6, weight=1)
        self.btn_lien = ttk.Button(self._bas(p, 7), style="Accent.TButton", command=self._valider_lien)
        self.btn_lien.pack()
        self.actions += [self.btn_lien]
        return p

    def _page_maj(self):
        p = self._page("Mise à jour")
        ttk.Label(p, text=f"Version {__version__}", style="Section.TLabel").grid(row=2, column=0, sticky="w", pady=(20, 0))
        ttk.Label(p, textvariable=self.maj_etat).grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.lien_maj = ttk.Label(p, text="Voir les nouveautés", style="Lien.TLabel", cursor="hand2")
        self.lien_maj.bind("<Button-1>", lambda e: self.maj_tag and webbrowser.open(maj.page_de_la_version(self.maj_tag)))
        boutons = ttk.Frame(p)
        boutons.grid(row=5, column=0, sticky="w", pady=(16, 0))
        self.btn_verifier = ttk.Button(boutons, text="Vérifier", command=self._verifier_maj)
        self.btn_verifier.pack(side="left", padx=(0, 10))
        self.btn_maj = ttk.Button(boutons, text="Mettre à jour", style="Accent.TButton", command=self._installer_maj)
        ttk.Label(p, textvariable=self.message, style="Ok.TLabel", wraplength=700).grid(row=6, column=0, sticky="w", pady=(12, 0))
        self.actions.append(self.btn_verifier)
        return p

    def _verifier_maj(self):
        if self.occupe:
            return
        self.btn_maj.pack_forget()
        self.lien_maj.grid_remove()
        self.message.set("")
        self.maj_etat.set("Recherche...")
        self._en_fond(maj.derniere_version, self._apres_verification, lambda e: self.maj_etat.set("Vérification impossible.") or False)

    def _apres_verification(self, etiquette):
        self.maj_tag = etiquette
        if not maj.plus_recente(__version__, etiquette):
            self.maj_etat.set("Vous avez la dernière version.")
            return
        self.maj_etat.set(f"Nouvelle version disponible : {etiquette.lstrip('v')}")
        self.lien_maj.grid(row=4, column=0, sticky="w", pady=(4, 0))
        if maj.installation_geree():
            self.btn_maj.pack(side="left")
        else:
            self.message.set(f"Pour mettre à jour, relancez le script d'installation :\n{maj.commande_manuelle()}")

    def _installer_maj(self):
        if self.occupe or not self.maj_tag:
            return
        if not messagebox.askyesno("hpsync", f"Installer la version {self.maj_tag.lstrip('v')} ?\nhpsync devra ensuite être fermé puis rouvert."):
            return
        etiquette = self.maj_tag
        self.maj_etat.set("Installation...")
        self._en_fond(lambda: maj.installer(etiquette), self._apres_installation, lambda e: self.maj_etat.set("Installation échouée.") or False)

    def _apres_installation(self, installee):
        self.btn_maj.pack_forget()
        self.lien_maj.grid_remove()
        self.maj_etat.set(f"Version {installee} installée.")
        self.message.set("Fermez puis rouvrez hpsync pour l'utiliser.")

    def _maj_info_lien(self):
        self.info_lien.set("Lien enregistré. Laissez vide pour le garder." if self.lien_stocke else "")

    def _coller(self, variable):
        try:
            variable.set(self.racine.clipboard_get().strip())
        except tk.TclError:
            messagebox.showinfo("hpsync", "Le presse-papiers est vide.")

    def _page_cours(self):
        p = self._page("Mes cours", "Décochez ce que vous ne suivez pas.")
        p.rowconfigure(3, weight=1)
        barre = ttk.Frame(p)
        barre.grid(row=2, column=0, sticky="e", pady=(8, 8))
        ttk.Button(barre, text="Tout cocher", command=lambda: self._tout(True)).pack(side="left", padx=(0, 8))
        ttk.Button(barre, text="Tout décocher", command=lambda: self._tout(False)).pack(side="left")

        cadre, self.table_mes_cours = self._tableau(p, colonnes_cours(self.labos))
        cadre.grid(row=3, column=0, sticky="nsew")
        table = self.table_mes_cours
        table.configure(selectmode="browse")
        table.bind("<Button-1>", self._clic_cours)
        table.bind("<Motion>", self._survol_cours)
        table.bind("<Leave>", lambda e: self._survol_cours(None))
        table.bind("<space>", self._espace_cours)
        self.survol = None

        ttk.Label(p, textvariable=self.alerte, style="Alerte.TLabel", justify="left", wraplength=700).grid(row=4, column=0, sticky="w", pady=(8, 0))
        ttk.Label(p, textvariable=self.message, style="Ok.TLabel").grid(row=5, column=0, sticky="w")
        bas = self._bas(p, 6)
        self.retour_cours = ttk.Button(bas, text="Retour", command=lambda: self._aller("lien"))
        self.retour_cours.pack(side="left", padx=(0, 8))
        self.btn_cours = ttk.Button(bas, style="Accent.TButton", command=self._valider_cours)
        self.btn_cours.pack(side="left")
        self.actions += [self.retour_cours, self.btn_cours]
        return p

    def _tout(self, valeur):
        for var in self.cases.values():
            var.set(valeur)
        if self.cases:
            self._dessiner_cours()
        self._maj_alerte()

    def _maj_alerte(self):
        trouves = conflits(self.app, [k for k, v in self.cases.items() if not v.get()]) if self.app.events else []
        if not trouves:
            self.alerte.set("")
            return
        reste = f"\n... et {len(trouves) - 4} autres" if len(trouves) > 4 else ""
        self.alerte.set(f"{len(trouves)} chevauchement{'s' if len(trouves) > 1 else ''} entre vos cours :\n" + "\n".join(trouves[:4]) + reste)

    def _page_stats(self):
        p = self._page("Statistiques")
        ttk.Label(p, textvariable=self.stat_resume, style="Sous.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 0))
        p.rowconfigure(3, weight=1)
        barre = ttk.Frame(p)
        barre.grid(row=2, column=0, sticky="ew", pady=(8 if self.compact else 12, 0))
        onglets = ttk.Frame(p)
        onglets.grid(row=3, column=0, sticky="nsew", pady=(10, 0))
        onglets.columnconfigure(0, weight=1)
        onglets.rowconfigure(0, weight=1)
        self.graphes, self.donnees_graphes, self.vues = {}, {}, {}
        self.onglet_stats = tk.StringVar(value="ensemble")

        vue = ttk.Frame(onglets, padding=(0, 6, 0, 0))
        vue.columnconfigure(0, weight=1)
        vue.columnconfigure(1, weight=2)
        hero = self._t(tk.Frame(vue, padx=16, pady=6 if self.compact else 10), bg="tuile")
        hero.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.hero = [tk.StringVar() for _ in range(3)]
        lignes_hero = [
            self._t(tk.Label(hero, textvariable=self.hero[0], anchor="w", justify="left", font=self.polices["grand"]), bg="tuile", fg="texte"),
            self._t(tk.Label(hero, textvariable=self.hero[1], anchor="w", justify="left"), bg="tuile", fg="texte"),
            self._t(tk.Label(hero, textvariable=self.hero[2], anchor="w", justify="left"), bg="tuile", fg="gris"),
        ]
        for etiquette, haut in zip(lignes_hero, (0, 0, 4)):
            etiquette.pack(fill="x", pady=(haut, 0))
        hero.bind("<Configure>", lambda e: [self._renvoi(x, e.width - 40, 200) for x in lignes_hero])
        tuiles = ttk.Frame(vue)
        tuiles.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        titres = (("avenir", "À venir"), ("semaine", "Cette semaine"), *((("labos", "Labos"),) if self.labos else ()), ("examen", "Examens"))
        for i, (nom, titre) in enumerate(titres):
            self.stat_tuiles[nom] = self._tuile(tuiles, i, titre)
        self.libres_texte = tk.StringVar()
        ttk.Label(vue, textvariable=self.libres_texte, style="Sous.TLabel", justify="left", wraplength=900).grid(row=2, column=0, columnspan=2, sticky="w", pady=(14, 0))

        suivi = ttk.Frame(onglets, padding=(0, 6, 0, 0))
        suivi.columnconfigure(0, weight=1)
        ttk.Label(suivi, text="Heures déjà faites par cours", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.graph_avancement = self._t(tk.Canvas(suivi, height=GRAPH_H, highlightthickness=0), bg="fond")
        self.graph_avancement.grid(row=1, column=0, sticky="ew")
        self._graphe("avancement", self.graph_avancement, avancement)

        # largeurs en caractères : elles suivent la taille de la police
        cadre_exam, self.table_examens = self._tableau(onglets, [("jour", "Quand", 15, "w", False), ("nom", "Cours", 15, "w", True), ("epreuve", "Épreuve", 12, "w", False), ("salle", "Salle", 8, "w", False), ("dans", "Dans", 6, "e", False), ("dernier", "Dernier", 7, "center", False), ("ecart", "Écart", 5, "e", False)])
        cadre_att, self.table_attention = self._tableau(onglets, [("jour", "Jour", 10, "w", False), ("type", "Quoi", 18, "w", False), ("detail", "Détail", 40, "w", True)])
        for nom, titre, cadre in (
            ("ensemble", "Ensemble", vue),
            ("avancement", "Avancement", suivi),
            ("examens", "Examens", cadre_exam),
            ("attention", "Surveiller", cadre_att),
        ):
            cadre.grid(row=0, column=0, sticky="nsew")
            self.vues[nom] = cadre
            ttk.Radiobutton(barre, text=titre, value=nom, variable=self.onglet_stats, style="Toolbutton", command=self._montrer_onglet).pack(side="left", padx=(0, 2))
        self._montrer_onglet()
        self.btn_stats = ttk.Button(p, text="Actualiser", command=self._charger_stats)
        self.btn_stats.grid(row=1, column=0, sticky="e")  # dans la ligne du résumé : toujours visible
        self.actions.append(self.btn_stats)
        return p

    def _montrer_onglet(self):
        choisie = self.onglet_stats.get()
        for nom, vue in self.vues.items():
            if nom != choisie:
                vue.grid_remove()
        self.vues[choisie].grid()

    def _graphe(self, nom, canevas, dessin):
        """Un graphique redessiné à la bonne largeur dès que la fenêtre est mise en place ou redimensionnée."""
        self.graphes[nom] = (canevas, dessin)
        derniere = {"largeur": None}

        def redessiner(e):
            if e.width != derniere["largeur"]:  # seule la largeur compte : on évite de tout redessiner pour rien
                derniere["largeur"] = e.width
                dessin(canevas, self.donnees_graphes.get(nom), e.width)

        canevas.bind("<Configure>", redessiner)

    @staticmethod
    def _renvoi(etiquette, largeur, minimum):
        """Largeur de retour à la ligne d'un libellé, modifiée seulement si elle change (sinon la mise en page boucle)."""
        largeur = max(largeur, minimum)
        if str(etiquette.cget("wraplength")) != str(largeur):
            etiquette.configure(wraplength=largeur)

    def _tableau(self, parent, colonnes):
        """Un tableau avec barre de défilement et lignes alternées. colonnes : (id, titre, largeur en caractères, ancre, extensible)."""
        cadre = ttk.Frame(parent)
        cadre.rowconfigure(0, weight=1)
        cadre.columnconfigure(0, weight=1)
        table = ttk.Treeview(cadre, columns=[c[0] for c in colonnes], show="headings", selectmode="none")
        car = int(self.polices["tableau"].measure("0"))
        for col, titre, largeur, ancre, etire in colonnes:
            table.heading(col, text=titre, anchor=ancre)
            table.column(col, width=int(largeur * car * 0.9) + 8, minwidth=largeur * car // 2, anchor=ancre, stretch=etire)
        self.tables.append(table)
        self._etiquettes_table(table)
        table.colonnes_hp = colonnes
        defil = ttk.Scrollbar(cadre, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=defil.set)
        table.grid(row=0, column=0, sticky="nsew")
        defil.grid(row=0, column=1, sticky="ns")
        return cadre, table

    def _maj_stats(self):
        if self.app.events is None:
            self._charger_stats()
        else:
            self._remplir_stats()

    def _charger_stats(self):
        if self.occupe:
            return
        self.stat_resume.set("Chargement de l'horaire...")
        self._en_fond(lambda: charger_evenements(self.app), lambda _: self._remplir_stats(), lambda e: self.stat_resume.set("") or False)

    def _remplir_stats(self):
        st = statistiques(self.app)
        h = lambda x: f"{x:g} h".replace(".", ",")
        self.stat_resume.set(f"{texte_seances(st['seances'])} au total, {h(st['heures'])}, {st['cours']} cours et {st['evenements']} événement{'s' if st['evenements'] > 1 else ''}")
        self._remplir_hero(st)
        self.stat_tuiles["avenir"][0].set(texte_seances(st["a_venir"]))
        self.stat_tuiles["avenir"][1].set(h(st["heures_a_venir"]))
        self.stat_tuiles["semaine"][0].set(h(st["cette_semaine"]))
        self.stat_tuiles["semaine"][1].set(f"moy. {h(st['moyenne_semaine'])}")
        if "labos" in self.stat_tuiles:
            labos = st["labos"]
            self.stat_tuiles["labos"][0].set(texte_seances(labos["seances"]) if labos["seances"] else "aucun")
            self.stat_tuiles["labos"][1].set(f"{_nombre(labos['heures'])} h" if labos["seances"] else "")
        examens = st["examens"]
        self.stat_tuiles["examen"][0].set(f"{len(examens)} à venir" if examens else "aucun")
        self.stat_tuiles["examen"][1].set(f"dès le {_fr(examens[0]['date'])[:5]}" if examens else "")
        self.donnees_graphes["avancement"] = st["avancement"]
        self.libres_texte.set(self._texte_libres(st))
        for nom, (canevas, dessin) in self.graphes.items():
            largeur = canevas.winfo_width()
            dessin(canevas, self.donnees_graphes.get(nom), largeur if largeur > 1 else None)
        self._remplir_table(
            self.table_examens,
            [
                (
                    f"{jour_court(x['jour'])} {x['heures'].split(' à ')[0]}",
                    x["nom"],
                    " - ".join(t for t in (x["type"].removeprefix("Examen ").capitalize(), court_texte(x["memo"], 8)) if t),
                    salle_courte(x["salle"]),
                    "demain" if x["jours_restants"] == 1 else "aujourd'hui" if x["jours_restants"] == 0 else f"{x['jours_restants']} j",
                    _fr(x["derniere_seance"])[:5] if x["derniere_seance"] else "",
                    "" if x["ecart"] is None else f"{x['ecart']} j",
                )
                for x in examens
            ],
        )
        self._remplir_table(self.table_attention, [(jour_court(a["jour"]), a["type"], a["texte"]) for a in st["attention"]] or [("", "Rien à signaler", "Pas de chevauchement, d'enchaînement serré ni de journée très longue.")])

    def _remplir_hero(self, st):
        prochaine, aujourdhui = st["prochaine"], st["aujourdhui"]
        if prochaine:
            self.hero[0].set(f"Prochaine séance : {prochaine['titre']}  ({prochaine['genre']})")
            lieu = ", ".join(x for x in (salle_courte(prochaine["salle"]), prochaine["enseignant"]) if x)
            self.hero[1].set(f"{prochaine['jour']}, {prochaine['heures']}" + (f", {lieu}" if lieu else "") + f"  -  {dans(prochaine['dans_minutes'], prochaine['en_cours'])}")
        else:
            self.hero[0].set("Plus aucune séance")
            self.hero[1].set("")
        if aujourdhui:
            self.hero[2].set("Aujourd'hui : " + ", ".join(f"{x['titre']} {x['heures'].replace(' à ', '-')}" + (" (fini)" if x["fini"] else "") for x in aujourdhui))
        else:
            self.hero[2].set("Aujourd'hui : pas de séance")

    def _texte_libres(self, st):
        libres = st["jours_libres"]
        if not libres:
            return ""
        montres = ", ".join(_fr(d)[:5] for d in libres[:8]) + (f" et {len(libres) - 8} autres" if len(libres) > 8 else "")
        return f"Jours sans cours, 4 prochaines semaines : {montres}."

    def _remplir_table(self, table, lignes):
        table.delete(*table.get_children())
        for i, valeurs in enumerate(lignes):
            table.insert("", "end", values=valeurs, tags=("alterne",) if i % 2 else ())
        self._ajuster_colonnes(table, lignes)

    def _ajuster_colonnes(self, table, lignes):
        """Chaque colonne prend la largeur de son contenu, la colonne du cours se partage ce qui reste : plus rien à élargir à la main."""
        texte, gras = self.polices["tableau"], self.polices["entete"]
        defs = table.colonnes_hp
        voulues = []
        for i, (_col, titre, _l, _a, _e) in enumerate(defs):
            contenu = [int(texte.measure(str(v[i]))) for v in lignes if i < len(v)]
            voulues.append(max([int(gras.measure(titre))] + contenu) + 20)
        fixes = sum(w for w, d in zip(voulues, defs) if not d[4])
        souples = [i for i, d in enumerate(defs) if d[4]]
        part = max(LARGEUR_TABLE - fixes, 120 * len(souples)) // max(len(souples), 1)
        for i, (col, _t, _l, ancre, etire) in enumerate(defs):
            largeur = min(voulues[i], part) if etire else voulues[i]
            table.column(col, width=largeur, minwidth=largeur, anchor=ancre, stretch=etire)

    def _page_mots(self):
        p = self._page("Mots-clés", "Les séances qui contiennent un de ces mots sont ignorées.")
        p.rowconfigure(2, weight=1)
        cadre, self.table_mots = self._tableau(p, [("mot", "Mot-clé", 16, "w", True), ("cours", "Cours", 22, "w", True), ("sauf", "Sauf si", 12, "w", False), ("n", "Séances", 9, "e", False)])
        self.table_mots.configure(selectmode="browse")
        cadre.grid(row=2, column=0, sticky="nsew", pady=(16, 0))
        self.vide_mots = self._vide(self.table_mots, "Aucun mot-clé.")
        boutons = ttk.Frame(p)
        boutons.grid(row=3, column=0, sticky="w", pady=12)
        self.btn_regle = ttk.Button(boutons, text="Ajouter un mot-clé", style="Accent.TButton", command=self._dialogue_regle)
        self.btn_regle.pack(side="left", padx=(0, 8))
        self.btn_regle_suppr = ttk.Button(boutons, text="Supprimer", command=self._supprimer_regle)
        self.btn_regle_suppr.pack(side="left")
        ttk.Label(p, textvariable=self.message, style="Ok.TLabel").grid(row=4, column=0, sticky="w", pady=(8, 0))
        self.actions += [self.btn_regle, self.btn_regle_suppr]
        return p

    def _maj_mots(self):
        if self.app.events is None:
            if not self.occupe:
                self._en_fond(lambda: charger_evenements(self.app), lambda _: self._remplir_mots())
        else:
            self._remplir_mots()

    def _remplir_mots(self):
        cfg = config.from_dict({**self.app.data, "ignorer": []})
        noms = {r["key"]: r["name"] for r in courses.inventory(self.app.events or [], cfg)}
        lignes = []
        for regle in self.app.data.get("ignorer", []):
            n, _, _ = apercu_regle(self.app, regle)
            lignes.append((regle["mot"], noms.get(regle.get("cours", ""), regle.get("cours", "")) or TOUS_LES_COURS, regle.get("sauf_si", ""), n))
        self._montrer_vide(self.vide_mots, not lignes)
        self._remplir_table(self.table_mots, lignes)

    def _supprimer_regle(self):
        choix = self.table_mots.selection()
        if not choix:
            messagebox.showinfo("hpsync", "Choisissez d'abord un mot-clé dans la liste.")
            return
        index = self.table_mots.index(choix[0])
        regle = self.app.data["ignorer"][index]
        if messagebox.askyesno("hpsync", f"Ne plus ignorer « {regle['mot']} » ?"):
            supprimer_regle(self.app, index)
            self._remplir_mots()
            self.message.set("Supprimé.")

    def _dialogue_regle(self):
        if self.app.events is None:
            self._maj_mots()
            messagebox.showinfo("hpsync", "L'horaire se charge, réessayez dans un instant.")
            return
        cfg = config.from_dict({**self.app.data, "ignorer": []})
        lignes = courses.inventory(self.app.events, cfg)
        cles = {TOUS_LES_COURS: ""}
        for r in lignes:
            cles.setdefault(r["name"], r["key"])
        fen = tk.Toplevel(self.racine)
        fen.title("Ajouter un mot-clé")
        fen.configure(background=self.fond, padx=28, pady=24)
        fen.transient(self.racine)
        cours, mot, sauf = tk.StringVar(value=TOUS_LES_COURS), tk.StringVar(), tk.StringVar()
        apercu = tk.StringVar(value="Tapez un mot, par exemple TD2.")
        ttk.Label(fen, text="Cours").grid(row=0, column=0, sticky="w", padx=(0, 16), pady=5)
        champ_cours = ttk.Combobox(fen, textvariable=cours, values=list(cles), state="readonly", width=34)
        champ_cours.grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Label(fen, text="Ignorer les séances qui contiennent").grid(row=1, column=0, sticky="w", padx=(0, 16), pady=5)
        champ_mot = ttk.Combobox(fen, textvariable=mot, values=courses.mots_possibles(self.app.events), width=34)
        champ_mot.grid(row=1, column=1, sticky="ew", pady=5)
        ttk.Label(fen, text="Sauf si elles contiennent aussi (facultatif)").grid(row=2, column=0, sticky="w", padx=(0, 16), pady=5)
        champ_sauf = ttk.Combobox(fen, textvariable=sauf, values=courses.mots_possibles(self.app.events), width=34)
        champ_sauf.grid(row=2, column=1, sticky="ew", pady=5)
        ttk.Label(fen, textvariable=apercu, style="Sous.TLabel", wraplength=520, justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))

        def corps():
            return {"mot": mot.get(), "cours": cles.get(cours.get(), ""), "sauf_si": sauf.get()}

        def maj(_event=None):
            cle = cles.get(cours.get(), "")
            suggestions = courses.mots_possibles(self.app.events, cle or None, cfg)
            champ_mot.configure(values=suggestions)
            champ_sauf.configure(values=suggestions)
            apercu.set(self._texte_apercu(corps()))

        for champ in (champ_mot, champ_sauf):
            champ.bind("<KeyRelease>", maj)
            champ.bind("<<ComboboxSelected>>", maj)
        champ_cours.bind("<<ComboboxSelected>>", maj)
        bas = ttk.Frame(fen)
        bas.grid(row=4, column=0, columnspan=2, sticky="e", pady=(18, 0))
        ttk.Button(bas, text="Annuler", command=fen.destroy).pack(side="left", padx=(0, 8))
        ttk.Button(bas, text="Ajouter", style="Accent.TButton", command=lambda: self._enregistrer_regle(corps(), fen)).pack(side="left")
        fen.grab_set()

    def _texte_apercu(self, brut):
        if not str(brut.get("mot", "")).strip():
            return "Tapez un mot, par exemple TD2."
        try:
            n, total, exemples = apercu_regle(self.app, brut)
        except HpError as e:
            return str(e)
        if n == 0:
            return "Aucune séance ne contient ce mot."
        texte = f"{n} séance{'s' if n > 1 else ''} sur {total} {'seraient ignorées' if n > 1 else 'serait ignorée'}."
        if n == total:
            texte += " Toutes les séances concernées disparaîtraient."
        return texte + "\n" + "\n".join(exemples)

    def _enregistrer_regle(self, brut, fen=None):
        try:
            sauver_regle(self.app, brut)
        except HpError as e:
            messagebox.showerror("hpsync", str(e))
            return
        if fen is not None:
            fen.destroy()
        self._remplir_mots()
        self.message.set("Enregistré.")

    def _page_manuel(self):
        p = self._page("Cours ajoutés", "Séances absentes de votre horaire.")
        p.rowconfigure(2, weight=1)
        self.table = ttk.Treeview(p, columns=("nom", "jour", "heures", "salle"), show="headings", height=9, selectmode="browse")
        for col, titre, largeur in (("nom", "Cours", 230), ("jour", "Date", 170), ("heures", "Heures", 120), ("salle", "Salle", 110)):
            self.table.heading(col, text=titre, anchor="w")
            self.table.column(col, width=largeur, anchor="w")
        self.table.grid(row=2, column=0, sticky="nsew", pady=(16, 0))
        self.vide_manuel = self._vide(self.table, "Aucune séance ajoutée.")
        boutons = ttk.Frame(p)
        boutons.grid(row=3, column=0, sticky="w", pady=12)
        self.btn_ajout = ttk.Button(boutons, text="Ajouter une séance", style="Accent.TButton", command=lambda: self._dialogue_manuel(None))
        self.btn_ajout.pack(side="left", padx=(0, 8))
        self.btn_modif = ttk.Button(boutons, text="Modifier", command=self._modifier_manuel)
        self.btn_modif.pack(side="left", padx=(0, 8))
        self.btn_suppr = ttk.Button(boutons, text="Supprimer", command=self._supprimer_manuel)
        self.btn_suppr.pack(side="left")
        ttk.Label(p, textvariable=self.message, style="Ok.TLabel").grid(row=4, column=0, sticky="w", pady=(8, 0))
        self.actions += [self.btn_ajout, self.btn_modif, self.btn_suppr]
        return p

    def _maj_table(self):
        for ligne in self.table.get_children():
            self.table.delete(ligne)
        seances = sorted(enumerate(self.app.data.get("manual", [])), key=lambda x: (x[1]["date"], x[1]["start"]))
        self._montrer_vide(self.vide_manuel, not seances)
        for i, m in seances:
            jour = date.fromisoformat(m["date"])
            self.table.insert(
                "", "end", iid=str(i),
                values=(m["name"], f"{manual.JOURS[jour.weekday()]} {_fr(m['date'])}", f"{m['start']} à {m['end']}", m["location"]),
            )

    def _selection_manuelle(self):
        choix = self.table.selection()
        if not choix:
            messagebox.showinfo("hpsync", "Choisissez d'abord une séance dans la liste.")
            return None
        return int(choix[0])

    def _modifier_manuel(self):
        index = self._selection_manuelle()
        if index is not None:
            self._dialogue_manuel(index)

    def _supprimer_manuel(self):
        index = self._selection_manuelle()
        if index is None:
            return
        m = self.app.data["manual"][index]
        if messagebox.askyesno("hpsync", f"Supprimer « {m['name']} » du {_fr(m['date'])} ?"):
            supprimer_manuel(self.app, index)
            self._maj_table()
            self.message.set("Supprimé.")

    def _dialogue_manuel(self, index, reprise=None):
        """reprise : valeurs gardées d'une séance qu'on vient d'ajouter, pour enchaîner."""
        if index is not None:
            m = self.app.data["manual"][index]
            valeurs = {**m, "date": _fr(m["date"])}
        else:
            valeurs = reprise or {}
        fen = tk.Toplevel(self.racine)
        fen.title("Modifier la séance" if index is not None else "Ajouter une séance")
        fen.configure(background=self.fond, padx=28, pady=24)
        fen.transient(self.racine)
        champs = {cle: tk.StringVar(value=valeurs.get(cle, "")) for cle in ("name", "date", "start", "end", "location", "teacher")}
        noms = sorted({x["name"] for x in self.app.data.get("manual", [])})
        lignes = [
            ("Nom du cours", "name"),
            ("Date (JJ/MM/AAAA)", "date"),
            ("Début (08:15)", "start"),
            ("Fin (10:15)", "end"),
            ("Local (facultatif)", "location"),
            ("Enseignant (facultatif)", "teacher"),
        ]
        for i, (titre, cle) in enumerate(lignes):
            ttk.Label(fen, text=titre).grid(row=i, column=0, sticky="w", padx=(0, 16), pady=5)
            if cle == "name":
                champ = ttk.Combobox(fen, textvariable=champs[cle], values=noms, width=32)
            else:
                champ = ttk.Entry(fen, textvariable=champs[cle], width=34)
            champ.grid(row=i, column=1, sticky="ew", pady=5)
        bas = ttk.Frame(fen)
        bas.grid(row=len(lignes), column=0, columnspan=2, sticky="e", pady=(18, 0))
        ttk.Button(bas, text="Annuler", command=fen.destroy).pack(side="left", padx=(0, 8))
        if index is None:
            ttk.Button(
                bas,
                text="Enregistrer et en ajouter une autre",
                command=lambda: self._enregistrer_manuel(index, {k: v.get() for k, v in champs.items()}, fen, suite=True),
            ).pack(side="left", padx=(0, 8))
        ttk.Button(
            bas,
            text="Enregistrer",
            style="Accent.TButton",
            command=lambda: self._enregistrer_manuel(index, {k: v.get() for k, v in champs.items()}, fen),
        ).pack(side="left")
        fen.grab_set()

    def _enregistrer_manuel(self, index, brut, fen=None, suite=False):
        try:
            sauver_manuel(self.app, brut, index)
        except HpError as e:
            messagebox.showerror("hpsync", str(e))
            return
        if fen is not None:
            fen.destroy()
        self._maj_table()
        self.message.set("Enregistré.")
        if suite:
            # on garde tout sauf la date : les séances d'un même cours se ressemblent
            self._dialogue_manuel(None, {k: brut[k] for k in ("name", "start", "end", "location", "teacher")})

    def _page_alertes(self):
        p = self._page("Alertes")
        carte = self._carte(p)
        carte.grid(row=2, column=0, sticky="ew", pady=(16, 0))
        carte.columnconfigure(0, weight=1)
        self.case_bulle = ttk.Checkbutton(carte, text="Notification", variable=self.al_bulle)
        self.case_bulle.grid(row=0, column=0, sticky="w")
        self.case_son = ttk.Checkbutton(carte, text="Son", variable=self.al_son)
        self.case_son.grid(row=1, column=0, sticky="w", padx=(24, 0), pady=(4, 0))
        self.case_mail = ttk.Checkbutton(carte, text="Mail", variable=self.al_mail, command=self._maj_alertes)
        self.case_mail.grid(row=2, column=0, sticky="w", pady=(12, 0))

        self.bloc_mail = ttk.Frame(carte)
        self.bloc_mail.columnconfigure(1, weight=1)
        lignes = [
            ("Adresse Gmail", ttk.Entry(self.bloc_mail, textvariable=self.al_user)),
            ("Mot de passe d'application", ttk.Entry(self.bloc_mail, textvariable=self.al_mdp, show="*")),
            ("Recevoir sur (facultatif)", ttk.Entry(self.bloc_mail, textvariable=self.al_a)),
        ]
        self.al_mdp_info = tk.StringVar()
        for i, (titre, champ) in enumerate(lignes):
            ttk.Label(self.bloc_mail, text=titre).grid(row=i, column=0, sticky="w", padx=(0, 16), pady=5)
            champ.grid(row=i, column=1, sticky="ew", pady=5)
        self.bloc_mail.grid(row=3, column=0, sticky="ew", padx=(24, 0), pady=(6, 0))
        ttk.Label(self.bloc_mail, textvariable=self.al_mdp_info, style="Ok.TLabel", wraplength=520, justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(p, textvariable=self.message, style="Ok.TLabel").grid(row=7, column=0, sticky="w", pady=(10, 0))
        p.rowconfigure(8, weight=1)
        bas = self._bas(p, 9)
        self.btn_essai_bulle = ttk.Button(bas, text="Tester la notification", command=self._essai_bulle)
        self.btn_essai_bulle.pack(side="left", padx=(0, 8))
        self.btn_essai = ttk.Button(bas, text="Tester le mail", command=self._essai_mail)
        self.btn_essai.pack(side="left", padx=(0, 8))
        self.btn_alertes = ttk.Button(bas, text="Enregistrer", style="Accent.TButton", command=self._valider_alertes)
        self.btn_alertes.pack(side="left")
        self.actions += [self.btn_essai_bulle, self.btn_essai, self.btn_alertes]
        return p

    def _maj_alertes(self):
        d = self.app.data.get("notify", {})
        if not getattr(self, "_alertes_chargees", False):
            self._alertes_chargees = True
            self.al_bulle.set(d.get("bulle", True))
            self.al_son.set(d.get("son", True))
            self.al_mail.set(bool(d.get("mail")))
            self.al_user.set(d.get("smtp_utilisateur", ""))
            if d.get("mail_a", "") != d.get("smtp_utilisateur", ""):
                self.al_a.set(d.get("mail_a", ""))
        self._maj_info_mdp()
        if self.al_mail.get():
            self.bloc_mail.grid()
        else:
            self.bloc_mail.grid_remove()

    def _maj_info_mdp(self):
        d = self.app.data.get("notify", {})
        garde = d.get("mdp_enregistre") and self.al_user.get().strip().lower() == d.get("smtp_utilisateur", "").lower()
        self.al_mdp_info.set(
            "Mot de passe déjà enregistré. Laissez vide pour le garder."
            if garde
            else "Gardé ensuite dans le trousseau du système."
        )

    def _corps_alertes(self, dans_config=False):
        return {
            "bulle": self.al_bulle.get(),
            "son": self.al_son.get(),
            "mail": self.al_mail.get(),
            "smtp_utilisateur": self.al_user.get().strip(),
            "smtp_mot_de_passe": self.al_mdp.get(),
            "mail_a": self.al_a.get().strip(),
            "dans_config": dans_config,
        }

    def _valider_alertes(self, dans_config=False):
        corps = self._corps_alertes(dans_config)
        self._en_fond(
            lambda: enregistrer_alertes(self.app, corps),
            self._apres_alertes,
            lambda e: self._erreur_alertes(e),
        )

    def _apres_alertes(self, _rep):
        self.al_mdp.set("")
        self._maj_info_mdp()
        self.message.set("Enregistré.")

    def _erreur_alertes(self, erreur):
        if isinstance(erreur, TrousseauIndisponible) and messagebox.askyesno(
            "hpsync", "Le trousseau du système est indisponible ou non chiffré.\nEnregistrer le mot de passe dans le fichier de config ?\n\nIl y sera en clair, lisible par vous seul. Si vous refusez, rien n'est enregistré."
        ):
            self._valider_alertes(dans_config=True)
            return True
        return False

    def _essai_bulle(self):
        self.message.set("")
        corps = self._corps_alertes()
        self._en_fond(lambda: tester_bulle(corps), self.message.set)

    def _essai_mail(self):
        corps = self._corps_alertes()
        self.message.set("")
        self._en_fond(lambda: tester_mail(corps), self.message.set)

    def _page_apparence(self):
        p = self._page("Apparence")
        carte = self._carte(p)
        carte.grid(row=2, column=0, sticky="w", pady=(16, 0))
        for valeur, texte in APPARENCES:
            ttk.Radiobutton(carte, text=texte, value=valeur, variable=self.theme, command=self._choisir_theme).pack(anchor="w", pady=3)
        ttk.Label(p, textvariable=self.message, style="Alerte.TLabel", wraplength=640, justify="left").grid(row=3, column=0, sticky="w", pady=(10, 0))
        return p

    def _choisir_theme(self):
        """Le thème change tout de suite. S'il ne peut pas être retenu, il reste appliqué pour cette session."""
        try:
            enregistrer_apparence(self.app, self.theme.get())
        except (HpError, OSError) as e:
            self.message.set(f"Choix non enregistré : {e}")
        self._appliquer_theme()

    def _page_agenda(self):
        p = self._page("Agenda")
        radios = self._carte(p)
        radios.grid(row=2, column=0, sticky="w", pady=(16, 0))
        for valeur, texte in CIBLES:
            ttk.Radiobutton(radios, text=texte, value=valeur, variable=self.cible, command=self._maj_cible).pack(anchor="w", pady=3)
        self.aide = ttk.Label(p, wraplength=640, justify="left", style="Sous.TLabel")
        self.aide.grid(row=3, column=0, sticky="w", pady=(10, 12))

        self.bloc_fichier = ttk.Frame(p)
        self.bloc_fichier.columnconfigure(1, weight=1)
        ttk.Label(self.bloc_fichier, text="Fichier").grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(self.bloc_fichier, textvariable=self.fichier).grid(row=0, column=1, sticky="ew")
        ttk.Button(self.bloc_fichier, text="Parcourir", command=self._parcourir).grid(row=0, column=2, padx=(10, 0))
        self.bloc_fichier.grid(row=4, column=0, sticky="ew")

        self.bloc_sync = ttk.Frame(p)
        self.bloc_sync.columnconfigure(1, weight=1)
        self.lib_serveur = ttk.Label(self.bloc_sync, text="Serveur")
        self.ent_serveur = ttk.Entry(self.bloc_sync, textvariable=self.serveur)
        self.lib_user = ttk.Label(self.bloc_sync, text="Identifiant")
        self.lib_mdp = ttk.Label(self.bloc_sync, text="Mot de passe d'application")
        champs = [
            (self.lib_serveur, self.ent_serveur),
            (self.lib_user, ttk.Entry(self.bloc_sync, textvariable=self.utilisateur)),
            (ttk.Label(self.bloc_sync, text="Nom de l'agenda"), ttk.Entry(self.bloc_sync, textvariable=self.agenda)),
            (self.lib_mdp, ttk.Entry(self.bloc_sync, textvariable=self.mdp, show="*")),
        ]
        for i, (lib, ent) in enumerate(champs):
            lib.grid(row=i, column=0, sticky="w", padx=(0, 16), pady=5)
            ent.grid(row=i, column=1, sticky="ew", pady=5)
        self.bloc_sync.grid(row=4, column=0, sticky="ew")

        ttk.Label(p, textvariable=self.message, style="Ok.TLabel").grid(row=5, column=0, sticky="w", pady=(8, 0))
        p.rowconfigure(6, weight=1)
        bas = self._bas(p, 7)
        self.retour_agenda = ttk.Button(bas, text="Retour", command=lambda: self._aller("cours"))
        self.retour_agenda.pack(side="left", padx=(0, 8))
        self.btn_agenda = ttk.Button(bas, style="Accent.TButton", command=self._valider_agenda)
        self.btn_agenda.pack(side="left")
        self.actions += [self.retour_agenda, self.btn_agenda]
        return p

    def _tuile(self, parent, colonne, titre):
        """Une tuile de chiffres : le titre en gris, la valeur en grand, un détail."""
        cadre = self._t(tk.Frame(parent), bg="tuile")
        cadre.grid(row=0, column=colonne, sticky="nsew", padx=(0 if colonne == 0 else 10, 0))
        parent.columnconfigure(colonne, weight=1, uniform="tuiles")
        corps = self._t(tk.Frame(cadre, padx=16, pady=12), bg="tuile")
        corps.pack(fill="both", expand=True)
        valeur, detail = tk.StringVar(), tk.StringVar()
        haut = self._t(tk.Label(corps, text=titre, anchor="w", justify="left", wraplength=150), bg="tuile", fg="gris")
        haut.pack(fill="x")
        self._t(tk.Label(corps, textvariable=valeur, anchor="w", font=self.polices["tuile"]), bg="tuile", fg="texte").pack(fill="x", pady=(2, 0))
        bas = self._t(tk.Label(corps, textvariable=detail, anchor="nw", justify="left", wraplength=150), bg="tuile", fg="gris")
        bas.pack(fill="x")
        # le texte du bas passe à la ligne selon la largeur réelle de la tuile
        cadre.bind("<Configure>", lambda e: [self._renvoi(x, e.width - 36, 80) for x in (haut, bas)])
        return valeur, detail

    def _page_accueil(self):
        p = self._page("Accueil")
        tuiles = ttk.Frame(p)
        tuiles.grid(row=2, column=0, sticky="ew", pady=(16, 0))
        for i, (nom, titre) in enumerate((("derniere", "Dernière mise à jour"), ("changement", "Dernier changement"))):
            self.tuiles[nom] = self._tuile(tuiles, i, titre)

        boutons = ttk.Frame(p)
        boutons.grid(row=3, column=0, sticky="w", pady=(16, 0))
        self.btn_lancer = ttk.Button(boutons, style="Accent.TButton", command=lambda: self._lancer(False))
        self.btn_lancer.pack(side="left", padx=(0, 10))
        self.btn_simuler = ttk.Button(boutons, text="Simuler", command=lambda: self._lancer(True))
        self.btn_simuler.pack(side="left")
        self.actions += [self.btn_lancer, self.btn_simuler]

        self.bloc_auto = ttk.Frame(p)
        self.bloc_auto.grid(row=4, column=0, sticky="ew", pady=(20, 0))
        case = ttk.Checkbutton(self.bloc_auto, text="Mise à jour automatique", variable=self.auto_actif, command=self._auto_basculer)
        case.grid(row=0, column=0, sticky="w", padx=(0, 16))
        combo = ttk.Combobox(self.bloc_auto, textvariable=self.freq, values=[nom for _, nom in auto.FREQUENCES], state="readonly", width=22)
        combo.grid(row=0, column=1, sticky="w")
        combo.bind("<<ComboboxSelected>>", lambda e: self.auto_actif.get() and self._auto_basculer())
        ttk.Label(self.bloc_auto, textvariable=self.auto_statut, style="Sous.TLabel").grid(row=0, column=2, sticky="w", padx=(16, 0))
        self.actions += [case, combo]

        p.rowconfigure(6, weight=1)
        ttk.Label(p, text="Changements", style="Section.TLabel").grid(row=5, column=0, sticky="w", pady=(24, 0))
        self.sortie = self._t(tk.Text(p, height=6, wrap="word", state="disabled", font="TkDefaultFont", relief="flat", padx=16, pady=12, highlightthickness=0), bg="tuile", fg="texte", insertbackground="texte")
        self.sortie.grid(row=6, column=0, sticky="nsew", pady=(8, 0))
        return p

    # état et navigation

    def _preremplir(self):
        d = self.app.data
        if not self.app.configuree:
            return
        sortie, dav = d.get("output", {}), d.get("caldav", {})
        self.cible.set(sortie.get("cible") or ("caldav" if sortie.get("mode") == "sync" else "fichier"))
        if sortie.get("file"):
            self.fichier.set(sortie["file"])
        self.serveur.set(dav.get("url", ""))
        self.utilisateur.set(dav.get("username", ""))
        self.agenda.set(dav.get("calendar", ""))

    def _maj_cible(self):
        c = self.cible.get()
        self.aide.configure(text=AIDES[c])
        if c in ("apple", "caldav"):
            self.bloc_fichier.grid_remove()
            self.bloc_sync.grid()
        else:
            self.bloc_sync.grid_remove()
            self.bloc_fichier.grid()
        if c == "caldav":
            self.lib_serveur.grid()
            self.ent_serveur.grid()
        else:
            self.lib_serveur.grid_remove()
            self.ent_serveur.grid_remove()
        self.lib_user.configure(text="Identifiant Apple" if c == "apple" else "Identifiant")
        self.lib_mdp.configure(text="Mot de passe d'application" + (" (déjà enregistré, laissez vide)" if self.app.configuree and c in ("apple", "caldav") else ""))

    def _parcourir(self):
        choix = filedialog.asksaveasfilename(defaultextension=".ics", initialfile="horaire.ics", filetypes=[("Agenda", "*.ics")])
        if choix:
            self.fichier.set(choix)

    def _aller(self, nom):
        self.page = nom
        # Une seule page est affichée : des pages empilées et toutes visibles sont redessinées
        # à chaque pixel de redimensionnement et laissent des traces sous Windows.
        for autre, page in self.pages.items():
            if autre != nom:
                page.grid_remove()
        self.pages[nom].grid()
        self.message.set("")
        configuree = self.app.configuree
        self.btn_lien.configure(text="Enregistrer" if configuree else "Suivant")
        self.btn_cours.configure(text="Enregistrer" if configuree else "Suivant")
        self.btn_agenda.configure(text="Enregistrer" if configuree else "Terminer")
        for b in (self.retour_cours, self.retour_agenda):
            b.pack_forget()
            if not configuree:
                b.pack(side="left", padx=(0, 8), before=self.btn_cours if b is self.retour_cours else self.btn_agenda)
        if nom == "manuel":
            self._maj_table()
        if nom == "alertes":
            self._maj_alertes()
        if nom == "stats":
            self._maj_stats()
        if nom == "mots":
            self._maj_mots()
        if nom == "accueil":
            self._maj_accueil()
        elif nom == "cours" and configuree and not self.cours_ok:
            self._charger_cours()
        self._maj_nav()
        self._etat_boutons()

    def _etat_boutons(self):
        for b in self.actions:
            b.state(["disabled"] if self.occupe else ["!disabled"])
        self.statut.set("En cours..." if self.occupe else "")
        self.racine.configure(cursor="watch" if self.occupe else "")

    def _en_fond(self, travail, suite, sur_erreur=None, bloquer=True):
        """Travail hors du fil de la fenêtre. bloquer=False : lecture rapide qui ne grise pas les boutons."""
        if bloquer:
            self.occupe = True
            self._etat_boutons()
        resultat = queue.Queue()

        def tache():
            try:
                resultat.put(("ok", travail()))
            except HpError as e:
                resultat.put(("erreur", e))
            except Exception as e:
                resultat.put(("erreur", HpError(f"erreur inattendue : {type(e).__name__}")))

        def sonder():
            try:
                etat, valeur = resultat.get_nowait()
            except queue.Empty:
                self.racine.after(100, sonder)
                return
            if bloquer:
                self.occupe = False
                self._etat_boutons()
            if etat == "ok":
                suite(valeur)
            elif not (sur_erreur and sur_erreur(valeur)):
                messagebox.showerror("hpsync", str(valeur))

        threading.Thread(target=tache, daemon=True).start()
        sonder()

    # actions

    def _valider_lien(self):
        if self.occupe:
            return
        url = self.lien.get().strip() or self.lien_stocke
        self._en_fond(lambda: enregistrer_lien(self.app, url), lambda lignes: self._apres_lien(url, lignes))

    def _apres_lien(self, url, lignes):
        self.lien_stocke = url
        self.lien.set("")
        self._maj_info_lien()
        self._remplir_cours(lignes)
        if url.startswith("http://"):
            messagebox.showwarning("hpsync", "Ce lien commence par http:// : hpsync essaie d'abord https://. Si le serveur ne l'accepte pas, le lien secret circule sans chiffrement sur le réseau.")
        if self.app.configuree:
            self.message.set("Lien enregistré.")
        else:
            self._aller("cours")

    def _charger_cours(self):
        self._en_fond(lambda: charger_flux(self.app), self._remplir_cours)

    def _remplir_cours(self, lignes):
        self.cases, self.genres, self.infos = {}, {}, {}
        for c in lignes:
            self.cases[c["key"]] = tk.BooleanVar(value=c["coche"])
            self.genres[c["key"]] = tk.StringVar(value=EVENEMENT if c.get("evenement") else SANS_LABO if c.get("sans_labo") else COURS)
            self.infos[c["key"]] = c
        self.ordre_cours = [c["key"] for c in lignes]
        self.cours_ok = True
        self._dessiner_cours()
        self._maj_alerte()

    def _valeurs_cours(self, cle):
        c = self.infos[cle]
        prochaine = c.get("prochaine")
        return (
            "\u2611" if self.cases[cle].get() else "\u2610",
            c["nom"] + ("   (nouveau)" if c.get("nouveau") else ""),
            c.get("seances", ""),
            *((c.get("labos") or "",) if self.labos else ()),
            f"{prochaine:%d/%m}" if prochaine else "",
            self.genres[cle].get() + "  \u25be",
        )

    def _dessiner_cours(self):
        table = self.table_mes_cours
        table.delete(*table.get_children())
        lignes = [self._valeurs_cours(k) for k in self.ordre_cours]
        for i, cle in enumerate(self.ordre_cours):
            table.insert("", "end", iid=cle, values=lignes[i] + ("",), tags=self._etiquettes_cours(i, cle))
        self._ajuster_colonnes(table, lignes)

    def _etiquettes_cours(self, i, cle):
        marques = []
        if i % 2:
            marques.append("alterne")
        if not self.cases[cle].get():
            marques.append("decoche")
        if cle == self.survol:
            marques.append("survol")
        return tuple(marques)

    def _rafraichir_ligne_cours(self, cle):
        i = self.ordre_cours.index(cle)
        self.table_mes_cours.item(cle, values=self._valeurs_cours(cle) + ("",), tags=self._etiquettes_cours(i, cle))

    def _basculer_cours(self, cle):
        self.cases[cle].set(not self.cases[cle].get())
        self._rafraichir_ligne_cours(cle)
        self._maj_alerte()

    def _choisir_genre(self, cle, genre):
        self.genres[cle].set(genre)
        self._rafraichir_ligne_cours(cle)

    def _clic_cours(self, event):
        table = self.table_mes_cours
        if table.identify_region(event.x, event.y) != "cell":
            return None
        cle, colonne = table.identify_row(event.y), table.identify_column(event.x)
        if cle not in self.cases:
            return None
        if colonne == "#1":
            self._basculer_cours(cle)
            return "break"
        if colonne == self.col_genre:
            menu = tk.Menu(self.racine, tearoff=False)
            for genre in self.genres_possibles:
                menu.add_command(label=genre, command=lambda g=genre: self._choisir_genre(cle, g))
            menu.tk_popup(event.x_root, event.y_root)
            return "break"
        return None

    def _espace_cours(self, _event):
        for cle in self.table_mes_cours.selection():
            self._basculer_cours(cle)
        return "break"

    def _survol_cours(self, event):
        """La ligne sous la souris est surlignée : on suit ainsi sans se perdre de la case au choix à l'autre bout."""
        cle = self.table_mes_cours.identify_row(event.y) if event is not None else None
        cle = cle if cle in self.cases else None
        if cle == self.survol:
            return
        ancien, self.survol = self.survol, cle
        for k in (ancien, cle):
            if k in self.cases:
                self._rafraichir_ligne_cours(k)

    def _valider_cours(self):
        try:
            choisir_cours(self.app, [k for k, v in self.cases.items() if not v.get()], {k: v.get() for k, v in self.genres.items()})
        except HpError as e:
            messagebox.showinfo("hpsync", str(e))
            return
        if self.app.configuree:
            self.message.set("Enregistré.")
        else:
            self._aller("agenda")

    def _valider_agenda(self):
        self.premiere = not self.app.configuree
        cible = self.cible.get()
        corps = {
            "cible": cible,
            "fichier": self.fichier.get().strip(),
            "caldav": {
                "url": self.serveur.get().strip(),
                "username": self.utilisateur.get().strip(),
                "calendar": self.agenda.get().strip(),
                "password": self.mdp.get(),
            },
        }
        self._enregistrer_agenda(corps)

    def _enregistrer_agenda(self, corps):
        self._en_fond(
            lambda: enregistrer_agenda(self.app, corps),
            self._apres_agenda,
            lambda e: self._erreur_agenda(e, corps),
        )

    def _erreur_agenda(self, erreur, corps):
        if isinstance(erreur, TrousseauIndisponible) and messagebox.askyesno(
            "hpsync", "Le trousseau du système est indisponible ou non chiffré.\nEnregistrer le mot de passe dans le fichier de config ?\n\nIl y sera en clair, lisible par vous seul. Si vous refusez, rien n'est enregistré."
        ):
            corps["caldav"]["dans_config"] = True
            self._enregistrer_agenda(corps)
            return True
        return False

    def _apres_agenda(self, _rep):
        self.mdp.set("")
        self._maj_cible()
        if self.premiere:
            self._aller("accueil")
        else:
            self.message.set("Enregistré.")

    def _remplir_tableau(self):
        t = tableau_de_bord()
        self.tuiles["derniere"][0].set(t["derniere"])
        self.tuiles["derniere"][1].set(", ".join(x for x in (t["etat"], t["detail"]) if x))
        self.tuiles["changement"][0].set(t["dernier_changement"])
        self.tuiles["changement"][1].set("")

    def _maj_accueil(self):
        sync = self.app.data.get("output", {}).get("mode") == "sync"
        self._remplir_tableau()
        if not self.sortie_utilisee:
            self._ecrire_sortie(historique_texte() or "Aucun changement.")
        self.btn_lancer.configure(text="Mettre à jour maintenant" if sync else "Créer le fichier")
        if sync:
            self.bloc_auto.grid()
            self._rafraichir_auto()
        else:
            self.bloc_auto.grid_remove()

    def _lancer(self, simulation):
        self.sortie_utilisee = True
        self._en_fond(lambda: lancer(self.app, simulation), lambda texte: self._afficher(texte, simulation))

    def _afficher(self, texte, simulation):
        texte = texte or "(rien à signaler)"
        if self.app.data.get("output", {}).get("cible") == "google" and not simulation:
            texte += "\n\nImportez ce fichier dans Google Agenda."
        self._ecrire_sortie(texte)
        self._remplir_tableau()

    def _ecrire_sortie(self, texte):
        self.sortie.configure(state="normal")
        self.sortie.delete("1.0", "end")
        self.sortie.insert("1.0", texte)
        self.sortie.configure(state="disabled")

    def _rafraichir_auto(self):
        # Interroger le planificateur lance un programme (schtasks sous Windows, jusqu'à une seconde) :
        # on le fait hors du fil de la fenêtre pour qu'elle ne se fige pas.
        self._en_fond(auto.etat, self._appliquer_auto, self._erreur_auto, bloquer=False)

    def _erreur_auto(self, erreur):
        self.auto_actif.set(False)
        self.auto_statut.set(str(erreur))
        return True

    def _appliquer_auto(self, minutes):
        self.auto_actif.set(minutes is not None)
        if minutes:
            for m, nom in auto.FREQUENCES:
                if m == minutes:
                    self.freq.set(nom)
        self.auto_statut.set("Désactivée" if minutes is None else "Activée")  # la fréquence est déjà dans la liste à côté

    def _auto_basculer(self):
        if self.auto_actif.get():
            minutes = {nom: m for m, nom in auto.FREQUENCES}[self.freq.get()]
            travail = lambda: auto.activer(self.app.chemin, minutes)
        else:
            travail = auto.desactiver
        self._en_fond(travail, lambda _: self._rafraichir_auto(), lambda e: self._rafraichir_auto() or False)


def nettete_windows():
    """Sous Windows, sans ceci la fenêtre est floue sur les écrans à forte densité."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def run(args):
    if tk is None:
        raise HpError("tkinter est absent. Debian/Ubuntu : sudo apt install python3-tk. Fedora : sudo dnf install python3-tkinter")
    chemin = Path(args.config) if args.config else config.default_path()
    nettete_windows()
    try:
        fenetre = Fenetre(Appli(chemin))
    except tk.TclError:
        raise HpError("impossible d'ouvrir la fenêtre (pas d'affichage graphique ?)") from None
    fenetre.racine.mainloop()


def main():
    """Point d'entrée `hpsync-gui` : sous Windows c'est un lanceur sans console, les erreurs s'affichent donc dans une boîte."""
    try:
        run(SimpleNamespace(config=None))
    except HpError as e:
        if tk is None:
            print(f"erreur : {e}", file=sys.stderr)
        else:
            racine = tk.Tk()
            racine.withdraw()
            messagebox.showerror("hpsync", str(e))
            racine.destroy()
        return 1
    return 0
